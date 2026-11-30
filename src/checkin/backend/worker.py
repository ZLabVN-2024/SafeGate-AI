"""Worker nền đọc bảng jobs: TTS, dọn dữ liệu quá hạn (mục 4.4, 2.5)."""

import logging
import shutil
import time
from datetime import date, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from checkin.backend.db import get_sessionmaker
from checkin.backend.models import GateEvent, Job, utcnow
from checkin.backend.services.policy import load_policy, today
from checkin.config import get_settings
from checkin.tts import TTS

log = logging.getLogger("checkin.worker")
MAX_ATTEMPTS = 3


def claim_job(db: Session) -> Job | None:
    stmt = select(Job).where(Job.status == "pending", Job.run_at <= utcnow()).order_by(Job.run_at).limit(1)
    if db.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)
    job = db.scalars(stmt).first()
    if job is None:
        return None
    job.status = "running"
    job.attempts += 1
    db.commit()
    return job


def run_cleanup(db: Session) -> dict:
    """Xóa ảnh/clip bằng chứng quá evidence_retention_days; giữ lại bản ghi sự kiện."""
    policy = load_policy(db)
    days = int(policy.get("evidence_retention_days") or 0)
    if days <= 0:
        return {"skipped": True}
    cutoff: date = today(policy) - timedelta(days=days)
    evidence_dir = get_settings().evidence_dir
    removed_dirs = 0
    if evidence_dir.exists():
        for d in evidence_dir.iterdir():
            try:
                day = date.fromisoformat(d.name)
            except ValueError:
                continue
            if day < cutoff:
                shutil.rmtree(d, ignore_errors=True)
                removed_dirs += 1
    n = db.execute(update(GateEvent).where(GateEvent.school_date < cutoff).values(evidence={"purged": True})).rowcount
    db.execute(delete(Job).where(Job.status == "done", Job.run_at < utcnow() - timedelta(days=7)))
    db.commit()
    return {"cutoff": cutoff.isoformat(), "removed_dirs": removed_dirs, "events_purged": n}


def ensure_daily_cleanup(db: Session) -> None:
    pending = db.scalar(select(Job).where(Job.job_type == "cleanup", Job.status.in_(["pending", "running"])))
    if pending is None:
        now = utcnow()
        # Chạy lúc 2h sáng UTC hôm sau (ngoài giờ cao điểm)
        nxt = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), now.tzinfo) + timedelta(hours=2)
        db.add(Job(job_type="cleanup", payload={}, run_at=nxt))
        db.commit()


def process(db: Session, job: Job, tts: TTS) -> None:
    if job.job_type == "tts":
        policy = load_policy(db)
        tts.say(job.payload["text"], int(policy.get("tts_voice_rate") or 170))
    elif job.job_type == "cleanup":
        log.info("cleanup: %s", run_cleanup(db))
    else:
        raise ValueError(f"job_type không hỗ trợ: {job.job_type}")


def run(poll_seconds: float = 0.5, once: bool = False) -> None:
    sm = get_sessionmaker()
    tts = TTS()
    with sm() as db:
        ensure_daily_cleanup(db)
    log.info("Worker đã chạy")
    while True:
        with sm() as db:
            job = claim_job(db)
            if job is None:
                if once:
                    return
                time.sleep(poll_seconds)
                continue
            try:
                # TTS quá hạn (ví dụ worker vừa khởi động lại) thì bỏ, tránh đọc dồn
                if job.job_type == "tts" and utcnow() - job.run_at > timedelta(seconds=30):
                    job.status, job.last_error = "done", "expired"
                else:
                    process(db, job, tts)
                    job.status = "done"
            except Exception as e:  # noqa: BLE001
                log.exception("Job %s lỗi", job.job_id)
                db.rollback()
                job = db.get(Job, job.job_id)
                job.last_error = str(e)[:2000]
                job.status = "failed" if job.attempts >= MAX_ATTEMPTS else "pending"
                job.run_at = utcnow() + timedelta(seconds=10 * job.attempts)
            db.commit()
            if job.job_type == "cleanup" and job.status == "done":
                ensure_daily_cleanup(db)
