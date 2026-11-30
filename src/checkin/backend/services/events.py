"""Ghi nhận lượt vào: ghi event idempotent, áp luật, cập nhật daily_attendance, tạo job TTS."""

import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from checkin import rules
from checkin.backend.models import (
    Camera,
    DailyAttendance,
    GateEvent,
    Job,
    Person,
    StudentVehicle,
    Violation,
)
from checkin.backend.services.common import dialect_insert
from checkin.backend.services.policy import load_policy, rule_version, school_date_of

log = logging.getLogger(__name__)


@dataclass
class IngestResult:
    event: GateEvent
    created: bool


def ingest_event(db: Session, data: dict[str, Any], evidence: dict[str, str]) -> IngestResult:
    """data: các trường của EventIn (đã validate). Ghi idempotent theo event_id."""
    policy = load_policy(db)
    event_id: uuid.UUID = data["event_id"]
    occurred_at: datetime = data["occurred_at"]

    person = db.get(Person, data["person_id"]) if data.get("person_id") is not None else None
    if person is not None and not person.is_active:
        person = None
    face_status = "pass" if person is not None and data.get("face_status", "pass") == "pass" else "unknown"

    values = dict(
        event_id=event_id,
        person_id=person.person_id if face_status == "pass" else None,
        occurred_at=occurred_at,
        school_date=school_date_of(occurred_at, policy),
        direction="in",
        camera_id=data["camera_id"],
        track_id=str(data["track_id"]),
        face_status=face_status,
        face_confidence=data.get("face_confidence"),
        candidates=data.get("candidates") or [],
        evidence=evidence,
        observations=data.get("observations") or {},
        metrics=data.get("metrics") or {},
        model_version=data.get("model_version") or "unknown",
        rule_version=rule_version(db),
    )
    stmt = (
        dialect_insert(db, GateEvent.__table__)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["event_id"])
        .returning(GateEvent.__table__.c.event_id)
    )
    inserted = db.execute(stmt).scalar() is not None
    if not inserted:
        db.rollback()
        return IngestResult(db.get(GateEvent, event_id), False)

    ev = db.get(GateEvent, event_id)
    if ev.person is not None and rules.is_exempt(ev.person.person_type):
        # Thầy cô / nhân viên: luôn hợp lệ — không áp luật, không tạo vi phạm, không tính điểm danh học sinh
        _enqueue_tts(db, ev, policy)
    elif ev.person is not None and ev.person.person_type == "student":
        apply_rules(db, ev, policy)
        recompute_attendance(db, ev.person_id, ev.school_date)
        _enqueue_tts(db, ev, policy)
    db.commit()
    db.refresh(ev)
    return IngestResult(ev, True)


def apply_rules(db: Session, ev: GateEvent, policy: dict[str, Any] | None = None) -> None:
    """(Tính lại) violations của một event từ observations. Chỉ áp cho học sinh."""
    policy = policy or load_policy(db)
    db.execute(delete(Violation).where(Violation.event_id == ev.event_id))
    if ev.person is None or ev.person.person_type != "student":
        db.flush()
        db.expire(ev, ["violations"])
        return
    vehicles = [
        rules.RegisteredVehicle(v.vehicle_id, v.vehicle_class, v.engine_cc, v.plate_number)
        for v in db.scalars(
            select(StudentVehicle).where(StudentVehicle.person_id == ev.person_id, StudentVehicle.is_active.is_(True))
        )
    ]
    for r in rules.evaluate(ev.observations or {}, vehicles, policy):
        db.add(
            Violation(
                event_id=ev.event_id,
                violation_type=r.violation_type,
                result=r.result,
                confidence=r.confidence,
                detail=r.detail,
                evidence_path=(ev.evidence or {}).get("frame"),
            )
        )
    db.flush()
    db.expire(ev, ["violations"])


def recompute_attendance(db: Session, person_id: int | None, school_date: date) -> None:
    """first_in = lượt vào đã xác định sớm nhất trong ngày của học sinh; không còn lượt nào thì xóa."""
    if person_id is None:
        return
    person = db.get(Person, person_id)
    first = None
    if person is not None and person.person_type == "student":
        first = db.scalars(
            select(GateEvent)
            .where(
                GateEvent.person_id == person_id,
                GateEvent.school_date == school_date,
                GateEvent.face_status == "pass",
            )
            .order_by(GateEvent.occurred_at)
            .limit(1)
        ).first()
    row = db.get(DailyAttendance, (person_id, school_date))
    if first is None:
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(
            DailyAttendance(
                person_id=person_id,
                school_date=school_date,
                first_in_event_id=first.event_id,
                first_in_at=first.occurred_at,
            )
        )
    else:
        row.first_in_event_id = first.event_id
        row.first_in_at = first.occurred_at
    db.flush()


def _enqueue_tts(db: Session, ev: GateEvent, policy: dict[str, Any]) -> None:
    if not policy.get("tts_enabled"):
        return
    cam = db.get(Camera, ev.camera_id)
    if cam is not None and (cam.config or {}).get("mode") == "lane":
        return  # chốt có loa riêng, gateway tự đọc kết quả
    msgs = {**rules.DEFAULT_POLICY["tts_messages"], **(policy.get("tts_messages") or {})}
    short_name = ev.person.full_name.split()[-1] if ev.person else ""
    # Không đọc tên đầy đủ hay nội dung vi phạm công khai (mục 14)
    if ev.person is not None and rules.is_exempt(ev.person.person_type):
        text = msgs.get("staff_welcome", "").format(short_name=short_name)
    elif any(v.result == "fail" for v in ev.violations):
        text = msgs.get("violation", "")
    else:
        text = msgs.get("welcome", "").format(short_name=short_name)
    if text:
        db.add(Job(job_type="tts", payload={"text": text, "event_id": str(ev.event_id)}))


def event_to_dict(ev: GateEvent) -> dict[str, Any]:
    p = ev.person
    return {
        "event_id": str(ev.event_id),
        "occurred_at": ev.occurred_at.isoformat(),
        "school_date": ev.school_date.isoformat(),
        "camera_id": ev.camera_id,
        "track_id": ev.track_id,
        "direction": ev.direction,
        "face_status": ev.face_status,
        "face_confidence": ev.face_confidence,
        "candidates": ev.candidates,
        "person": None
        if p is None
        else {
            "person_id": p.person_id,
            "code": p.code,
            "full_name": p.full_name,
            "person_type": p.person_type,
            "position": p.position,
            "class_name": p.school_class.name if p.school_class else None,
        },
        # Thầy cô / nhân viên đã nhận diện: luôn đi luồng hợp lệ (giao diện, loa, bảng tại chốt dùng cờ này)
        "exempt": p is not None and ev.face_status == "pass" and rules.is_exempt(p.person_type),
        "violations": [
            {
                "violation_id": v.violation_id,
                "violation_type": v.violation_type,
                "result": v.result,
                "confidence": v.confidence,
                "detail": v.detail,
            }
            for v in ev.violations
        ],
        "evidence": ev.evidence,
        "observations": ev.observations,
        "metrics": ev.metrics,
        "model_version": ev.model_version,
        "rule_version": ev.rule_version,
    }
