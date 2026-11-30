"""Tra cứu lượt vào, bằng chứng, sửa kết quả khi khiếu nại, điểm danh, thống kê, SSE."""

import asyncio
import uuid
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from checkin.backend.auth import require_admin, require_any, token_claims
from checkin.backend.db import get_db
from checkin.backend.models import (
    Camera,
    DailyAttendance,
    FaceEmbedding,
    GateEvent,
    ManualCorrection,
    Person,
    SchoolClass,
    User,
    Violation,
)
from checkin.backend.routers.manage import _file
from checkin.backend.schemas import (
    AttendanceRow,
    ClusterEnrollIn,
    EventCorrectionIn,
    EventEnrollIn,
    ViolationCorrectionIn,
)
from checkin.backend.services import events as event_svc
from checkin.backend.services import gallery as gallery_svc
from checkin.backend.services import reports as report_svc
from checkin.backend.services import stats as stats_svc
from checkin.backend.services.common import audit, broker
from checkin.backend.services.policy import gallery_version, load_policy, school_tz, today
from checkin.config import get_settings

router = APIRouter(prefix="/api", tags=["events"])


def _parse_date(d: date | None, db: Session) -> date:
    return d or today(load_policy(db))


@router.get("/events")
def list_events(
    day: date | None = None,
    date_to: date | None = None,
    time_from: time | None = None,
    time_to: time | None = None,
    person_id: int | None = None,
    class_id: int | None = None,
    camera_id: str | None = None,
    face_status: str | None = None,
    violation_type: str | None = None,
    violation_result: str | None = None,
    violation_reason: str | None = None,
    q: str | None = None,
    limit: int = Query(200, le=1000),
    offset: int = 0,
    db: Session = Depends(get_db),
    user: User = Depends(require_any),
):
    """Tìm theo học sinh, lớp, ngày, khoảng giờ (giờ trường), cổng/camera và trạng thái."""
    policy = load_policy(db)
    d_from = _parse_date(day, db)
    d_to = date_to or d_from
    stmt = select(GateEvent).where(GateEvent.school_date.between(d_from, d_to))
    if time_from or time_to:
        tz = school_tz(policy)
        start = datetime.combine(d_from, time_from or time.min, tz)
        end = datetime.combine(d_to, time_to or time.max, tz)
        stmt = stmt.where(GateEvent.occurred_at.between(start, end))
    if person_id is not None:
        stmt = stmt.where(GateEvent.person_id == person_id)
    if class_id is not None or q:
        stmt = stmt.join(Person, Person.person_id == GateEvent.person_id)
        if class_id is not None:
            stmt = stmt.where(Person.class_id == class_id)
        if q:
            stmt = stmt.where(or_(Person.full_name.ilike(f"%{q}%"), Person.code.ilike(f"%{q}%")))
    if camera_id:
        stmt = stmt.where(GateEvent.camera_id == camera_id)
    if face_status:
        stmt = stmt.where(GateEvent.face_status == face_status)
    if violation_type or violation_result or violation_reason:
        conds = [Violation.event_id == GateEvent.event_id]
        if violation_type:
            conds.append(Violation.violation_type == violation_type)
        if violation_result:
            conds.append(Violation.result == violation_result)
        if violation_reason:
            conds.append(Violation.detail["reason"].as_string() == violation_reason)
        stmt = stmt.where(select(Violation.violation_id).where(and_(*conds)).exists())
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(GateEvent.occurred_at.desc()).limit(limit).offset(offset)).unique().all()
    audit(db, user.user_id, "search", "event", None, day=str(d_from), person_id=person_id)
    db.commit()
    return {"total": total, "items": [event_svc.event_to_dict(e) for e in rows]}


def _event(db: Session, event_id: uuid.UUID) -> GateEvent:
    ev = db.get(GateEvent, event_id)
    if ev is None:
        raise HTTPException(404, "Không tìm thấy sự kiện")
    return ev


@router.get("/events/{event_id}")
def get_event(event_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(require_any)):
    ev = _event(db, event_id)
    out = event_svc.event_to_dict(ev)
    # Bổ sung tên ứng viên để tra cứu nhanh khi khiếu nại
    ids = [c["person_id"] for c in ev.candidates or []]
    names = (
        {
            p.person_id: (p.full_name, p.code, p.school_class.name if p.school_class else None)
            for p in db.scalars(select(Person).where(Person.person_id.in_(ids))).unique()
        }
        if ids
        else {}
    )
    for c in out["candidates"]:
        n = names.get(c["person_id"])
        if n:
            c["full_name"], c["code"], c["class_name"] = n
    out["corrections"] = [
        {
            "correction_id": m.correction_id,
            "target_type": m.target_type,
            "target_id": m.target_id,
            "value_before": m.value_before,
            "value_after": m.value_after,
            "reason": m.reason,
            "corrected_by": m.corrected_by,
            "corrected_at": m.corrected_at.isoformat(),
        }
        for m in db.scalars(
            select(ManualCorrection)
            .where(
                or_(
                    and_(ManualCorrection.target_type == "event", ManualCorrection.target_id == str(event_id)),
                    and_(
                        ManualCorrection.target_type == "violation",
                        ManualCorrection.target_id.in_([str(v.violation_id) for v in ev.violations]),
                    ),
                )
            )
            .order_by(ManualCorrection.corrected_at)
        )
    ]
    audit(db, user.user_id, "view", "event", event_id)
    db.commit()
    return out


@router.get("/events/{event_id}/evidence/{kind}")
def get_evidence(event_id: uuid.UUID, kind: str, db: Session = Depends(get_db), user: User = Depends(require_any)):
    ev = _event(db, event_id)
    if kind not in ("face_crop", "frame", "clip"):
        raise HTTPException(404, "Không có bằng chứng")
    audit(db, user.user_id, "view", "evidence", event_id, kind=kind)
    db.commit()
    return _file((ev.evidence or {}).get(kind))


@router.post("/events/{event_id}/enroll")
async def enroll_from_event(
    event_id: uuid.UUID, body: EventEnrollIn, db: Session = Depends(get_db), admin: User = Depends(require_admin)
):
    """Đăng ký FaceID từ ảnh chụp tại chốt: thêm khuôn mặt của lượt này vào dữ liệu của học sinh, đồng thời gán lượt
    (chưa nhận diện) cho học sinh đó. Ảnh tại chốt đúng điều kiện nhận diện thật (góc nghiêng, mũ, khẩu trang)."""
    from checkin.vision.face import get_face_analyzer

    ev = _event(db, event_id)
    person = db.get(Person, body.person_id)
    if person is None:
        raise HTTPException(404, "Không tìm thấy học sinh")
    data_dir = get_settings().data_dir
    rel_crop, rel_frame = (ev.evidence or {}).get("face_crop"), (ev.evidence or {}).get("frame")
    crop_path = data_dir / rel_crop if rel_crop else None
    if crop_path is None or not crop_path.is_file():
        raise HTTPException(422, "Lượt này không có ảnh khuôn mặt")
    frame_path = data_dir / rel_frame if rel_frame and (data_dir / rel_frame).is_file() else None
    image = await run_in_threadpool(gallery_svc.gate_face_image, frame_path, crop_path)
    if image is None:
        raise HTTPException(422, "Không đọc được ảnh của lượt này")
    analyzer = await run_in_threadpool(get_face_analyzer)
    (res,) = await run_in_threadpool(gallery_svc.enroll_images, db, analyzer, person, [(crop_path.name, image)], "gate")
    if not res.accepted:
        db.rollback()
        raise HTTPException(422, "Ảnh không dùng được: " + "; ".join(res.issues))
    assigned = False
    if ev.person_id != person.person_id:
        old = ev.person_id
        before = {"person_id": ev.person_id, "face_status": ev.face_status}
        ev.person_id, ev.face_status = person.person_id, "pass"
        db.flush()
        db.expire(ev, ["person"])
        event_svc.apply_rules(db, ev)
        event_svc.recompute_attendance(db, old, ev.school_date)
        event_svc.recompute_attendance(db, ev.person_id, ev.school_date)
        db.add(
            ManualCorrection(
                target_type="event",
                target_id=str(event_id),
                value_before=before,
                value_after={"person_id": ev.person_id, "face_status": ev.face_status},
                reason=body.reason,
                corrected_by=admin.user_id,
            )
        )
        assigned = True
    audit(db, admin.user_id, "enroll_face_gate", "person", person.person_id, event_id=str(event_id))
    db.commit()
    db.refresh(ev)
    out = event_svc.event_to_dict(ev)
    if assigned:
        broker.publish("event_updated", out)
    return {
        "event": out,
        "embedding_id": res.embedding_id,
        "quality": res.quality.score if res.quality else None,
        "assigned": assigned,
        "gallery_version": gallery_version(db),
    }


@router.get("/faceid/clusters")
async def faceid_clusters(
    days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db), _: User = Depends(require_admin)
):
    """Các lượt chưa nhận diện, gom theo người: mỗi nhóm là một người xuất hiện trong video, chỉ cần đặt tên + lớp."""
    from checkin.vision.face import get_face_analyzer

    d_from = today(load_policy(db)) - timedelta(days=days - 1)
    rows = (
        db.scalars(
            select(GateEvent)
            .where(GateEvent.school_date >= d_from, GateEvent.person_id.is_(None))
            .order_by(GateEvent.occurred_at.desc())
        )
        .unique()
        .all()
    )

    def _usable(e: GateEvent) -> bool:
        rel = (e.evidence or {}).get("face_crop")
        f = get_settings().data_dir / rel if rel else None
        return bool(f and f.is_file() and f.stat().st_size > 500)

    evs = {str(e.event_id): e for e in rows if _usable(e)}
    analyzer = await run_in_threadpool(get_face_analyzer)

    def work():
        items, bad = [], 0
        for eid, e in evs.items():
            r = gallery_svc.event_face(analyzer, eid, e.evidence or {})
            if r is None:
                bad += 1
            else:
                items.append((eid, r[0], r[1]))
        return gallery_svc.cluster_faces(items), bad

    groups, unusable = await run_in_threadpool(work)
    out = []
    for i, members in enumerate(groups):
        members = sorted(members, key=lambda t: -t[1])
        first = evs[members[0][0]]
        out.append(
            {
                "id": i + 1,
                "size": len(members),
                "event_ids": [m[0] for m in members],
                "best": [m[0] for m in members[:6]],
                "first_seen": min(evs[m[0]].occurred_at for m in members).isoformat(),
                "last_seen": max(evs[m[0]].occurred_at for m in members).isoformat(),
                "camera_id": first.camera_id,
            }
        )
    return {"clusters": out, "unusable": unusable, "total_events": len(evs)}


@router.post("/faceid/clusters/enroll")
async def faceid_cluster_enroll(
    body: ClusterEnrollIn, db: Session = Depends(get_db), admin: User = Depends(require_admin)
):
    """Đăng ký FaceID cho cả một nhóm: tạo học sinh (hoặc dùng học sinh có sẵn), lưu tối đa 8 ảnh tốt nhất của nhóm,
    và gán mọi lượt trong nhóm cho học sinh đó (tính lại luật nề nếp và điểm danh)."""
    from checkin.vision.face import get_face_analyzer

    if body.person_id is not None:
        person = db.get(Person, body.person_id)
        if person is None:
            raise HTTPException(404, "Không tìm thấy người này")
    else:
        staff = body.person_type == "staff"
        if not body.full_name or (body.class_id is None and not staff):
            raise HTTPException(422, "Cần họ tên và lớp" if not staff else "Cần họ tên")
        year = today(load_policy(db)).year
        prefix = f"{'GV' if staff else 'HS'}{year}"
        codes = db.scalars(select(Person.code).where(Person.code.like(f"{prefix}%"))).all()
        nums = [int(c[len(prefix) :]) for c in codes if c[len(prefix) :].isdigit()]
        person = Person(
            code=f"{prefix}{(max(nums) + 1 if nums else 1):03d}",
            full_name=body.full_name.strip(),
            person_type=body.person_type,
            class_id=None if staff else body.class_id,
            position=(body.position or "").strip() or None if staff else None,
            birth_date=body.birth_date,
        )
        db.add(person)
        db.flush()
    evs = [db.get(GateEvent, uuid.UUID(i)) for i in body.event_ids]
    evs = [e for e in evs if e is not None and (e.evidence or {}).get("face_crop")]
    if not evs:
        raise HTTPException(422, "Không có lượt hợp lệ")
    analyzer = await run_in_threadpool(get_face_analyzer)
    data_dir = get_settings().data_dir

    def pick():
        scored = []
        for e in evs:
            r = gallery_svc.event_face(analyzer, str(e.event_id), e.evidence or {})
            if r is not None:
                scored.append((r[1], e))
        scored.sort(key=lambda t: -t[0])
        files = []
        for _q, e in scored[: body.max_images * 2]:
            frame = data_dir / e.evidence["frame"] if e.evidence.get("frame") else None
            img = gallery_svc.gate_face_image(
                frame if frame and frame.is_file() else None, data_dir / e.evidence["face_crop"]
            )
            if img:
                files.append((f"{e.event_id}.jpg", img))
        return files

    files = await run_in_threadpool(pick)
    results = await run_in_threadpool(gallery_svc.enroll_images, db, analyzer, person, files, "gate")
    accepted = [r for r in results if r.accepted]
    # giữ tối đa max_images ảnh đạt: vô hiệu hóa phần dư (ảnh kém nhất)
    extra = sorted(accepted, key=lambda r: -(r.quality.score if r.quality else 0))[body.max_images :]
    for r in extra:
        fe = db.get(FaceEmbedding, r.embedding_id)
        if fe is not None:
            fe.is_active = False
    if not accepted:
        db.rollback()
        raise HTTPException(
            422, "Không ảnh nào đủ chất lượng để đăng ký: " + "; ".join(sorted({i for r in results for i in r.issues}))
        )
    before_ids = set()
    for e in evs:
        if e.person_id == person.person_id:
            continue
        old = e.person_id
        e.person_id, e.face_status = person.person_id, "pass"
        db.flush()
        db.expire(e, ["person"])
        event_svc.apply_rules(db, e)
        event_svc.recompute_attendance(db, old, e.school_date)
        event_svc.recompute_attendance(db, person.person_id, e.school_date)
        db.add(
            ManualCorrection(
                target_type="event",
                target_id=str(e.event_id),
                value_before={"person_id": old, "face_status": "unknown"},
                value_after={"person_id": person.person_id, "face_status": "pass"},
                reason="Đăng ký FaceID theo nhóm khuôn mặt từ video",
                corrected_by=admin.user_id,
            )
        )
        before_ids.add(e.event_id)
    audit(
        db,
        admin.user_id,
        "enroll_cluster",
        "person",
        person.person_id,
        images=len(accepted) - len(extra),
        events=len(before_ids),
    )
    db.commit()
    for e in evs:
        if e.event_id in before_ids:
            db.refresh(e)
            broker.publish("event_updated", event_svc.event_to_dict(e))
    return {
        "person_id": person.person_id,
        "code": person.code,
        "images": len(accepted) - len(extra),
        "rejected": len(results) - len(accepted),
        "assigned": len(before_ids),
        "gallery_version": gallery_version(db),
    }


@router.post("/events/{event_id}/correct")
def correct_event(
    event_id: uuid.UUID,
    body: EventCorrectionIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Gán người cho sự kiện unknown (hoặc gỡ gán). Tính lại vi phạm và điểm danh."""
    ev = _event(db, event_id)
    before = {"person_id": ev.person_id, "face_status": ev.face_status}
    old_person = ev.person_id
    if body.person_id is not None:
        person = db.get(Person, body.person_id)
        if person is None:
            raise HTTPException(404, "Không tìm thấy người")
        ev.person_id, ev.face_status = person.person_id, "pass"
    else:
        ev.person_id, ev.face_status = None, "unknown"
    after = {"person_id": ev.person_id, "face_status": ev.face_status}
    if before == after:
        raise HTTPException(400, "Không có thay đổi")
    db.flush()
    db.expire(ev, ["person"])
    event_svc.apply_rules(db, ev)
    event_svc.recompute_attendance(db, old_person, ev.school_date)
    event_svc.recompute_attendance(db, ev.person_id, ev.school_date)
    db.add(
        ManualCorrection(
            target_type="event",
            target_id=str(event_id),
            value_before=before,
            value_after=after,
            reason=body.reason,
            corrected_by=admin.user_id,
        )
    )
    audit(db, admin.user_id, "correct", "event", event_id, before=before, after=after)
    db.commit()
    db.refresh(ev)
    out = event_svc.event_to_dict(ev)
    broker.publish("event_updated", out)
    return out


@router.post("/violations/{violation_id}/correct")
def correct_violation(
    violation_id: int,
    body: ViolationCorrectionIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    v = db.get(Violation, violation_id)
    if v is None:
        raise HTTPException(404, "Không tìm thấy")
    if v.result == body.result:
        raise HTTPException(400, "Không có thay đổi")
    before = {"result": v.result}
    v.result = body.result
    v.detail = {**(v.detail or {}), "corrected": True}
    db.add(
        ManualCorrection(
            target_type="violation",
            target_id=str(violation_id),
            value_before=before,
            value_after={"result": body.result},
            reason=body.reason,
            corrected_by=admin.user_id,
        )
    )
    audit(db, admin.user_id, "correct", "violation", violation_id, before=before["result"], after=body.result)
    db.commit()
    ev = db.get(GateEvent, v.event_id)
    db.refresh(ev)
    out = event_svc.event_to_dict(ev)
    broker.publish("event_updated", out)
    return out


@router.get("/attendance", response_model=list[AttendanceRow])
def attendance(
    day: date | None = None,
    class_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_any),
):
    d = _parse_date(day, db)
    stmt = (
        select(Person, DailyAttendance)
        .outerjoin(
            DailyAttendance,
            and_(DailyAttendance.person_id == Person.person_id, DailyAttendance.school_date == d),
        )
        .where(Person.person_type == "student", Person.is_active.is_(True))
        .order_by(Person.class_id, Person.full_name)
    )
    if class_id is not None:
        stmt = stmt.where(Person.class_id == class_id)
    audit(db, user.user_id, "view", "attendance", str(d), class_id=class_id)
    db.commit()
    last = dict(
        db.execute(
            select(GateEvent.person_id, func.max(GateEvent.occurred_at))
            .where(GateEvent.school_date == d, GateEvent.face_status == "pass", GateEvent.person_id.is_not(None))
            .group_by(GateEvent.person_id)
        ).all()
    )
    return [
        AttendanceRow(
            person_id=p.person_id,
            code=p.code,
            full_name=p.full_name,
            class_name=p.school_class.name if p.school_class else None,
            present=a is not None,
            first_in_at=a.first_in_at if a else None,
            first_in_event_id=str(a.first_in_event_id) if a else None,
            last_at=last.get(p.person_id) if a else None,
        )
        for p, a in db.execute(stmt).unique()
    ]


@router.get("/stats")
def stats(
    date_from: date | None = None,
    date_to: date | None = None,
    group_by: str = Query("day", pattern="^(day|class|camera)$"),
    db: Session = Depends(get_db),
    _: User = Depends(require_any),
):
    """Tỷ lệ có mặt, đúng đồng phục, đội mũ, vi phạm phương tiện theo ngày/lớp/cổng."""
    d_to = date_to or _parse_date(None, db)
    d_from = date_from or d_to - timedelta(days=6)

    # Có mặt
    total_students = db.scalar(select(func.count()).where(Person.person_type == "student", Person.is_active.is_(True)))
    att_stmt = (
        select(DailyAttendance.school_date, Person.class_id, func.count())
        .join(Person, Person.person_id == DailyAttendance.person_id)
        .where(DailyAttendance.school_date.between(d_from, d_to))
        .group_by(DailyAttendance.school_date, Person.class_id)
    )
    class_size = dict(
        db.execute(
            select(Person.class_id, func.count())
            .where(Person.person_type == "student", Person.is_active.is_(True))
            .group_by(Person.class_id)
        ).all()
    )

    # Vi phạm theo nhóm
    key_col = {
        "day": GateEvent.school_date,
        "class": Person.class_id,
        "camera": GateEvent.camera_id,
    }[group_by]
    vio_stmt = (
        select(
            key_col.label("k"),
            Violation.violation_type,
            func.sum(case((Violation.result == "pass", 1), else_=0)),
            func.sum(case((Violation.result == "fail", 1), else_=0)),
            func.sum(case((Violation.result == "unknown", 1), else_=0)),
        )
        .join(GateEvent, GateEvent.event_id == Violation.event_id)
        .join(Person, Person.person_id == GateEvent.person_id)
        .where(GateEvent.school_date.between(d_from, d_to))
        .group_by(key_col, Violation.violation_type)
    )
    ev_stmt = (
        select(key_col.label("k"), GateEvent.face_status, func.count())
        .outerjoin(Person, Person.person_id == GateEvent.person_id)
        .where(GateEvent.school_date.between(d_from, d_to))
        .group_by(key_col, GateEvent.face_status)
    )

    groups: dict[str, dict] = {}

    def g(k) -> dict:
        key = str(k) if k is not None else "-"
        return groups.setdefault(key, {"key": key, "events": {}, "violations": {}, "present": 0, "expected": 0})

    for k, vt, p, f, u in db.execute(vio_stmt):
        g(k)["violations"][vt] = {"pass": int(p or 0), "fail": int(f or 0), "unknown": int(u or 0)}
    for k, fs, n in db.execute(ev_stmt):
        g(k)["events"][fs] = n
    days = (d_to - d_from).days + 1
    for d, cid, n in db.execute(att_stmt):
        if group_by == "day":
            g(d)["present"] += n
        elif group_by == "class":
            g(cid)["present"] += n
    if group_by == "day":
        for i in range(days):
            g(d_from + timedelta(days=i))["expected"] = total_students
    elif group_by == "class":
        for cid, n in class_size.items():
            g(cid)["expected"] = n * days

    if group_by == "class":
        names = dict(db.execute(select(SchoolClass.class_id, SchoolClass.name)).all())
        for v in groups.values():
            v["label"] = names.get(int(v["key"]), "Chưa xếp lớp") if v["key"] != "-" else "Không xác định"
    elif group_by == "camera":
        names = dict(db.execute(select(Camera.camera_id, Camera.gate_name)).all())
        for v in groups.values():
            v["label"] = names.get(v["key"], v["key"])
    else:
        for v in groups.values():
            v["label"] = v["key"]
    return {
        "date_from": d_from,
        "date_to": d_to,
        "group_by": group_by,
        "total_students": total_students,
        "groups": sorted(groups.values(), key=lambda x: x["key"]),
    }


@router.get("/stats/dashboard")
def stats_dashboard(
    date_from: date | None = None,
    date_to: date | None = None,
    class_id: int | None = None,
    person_id: int | None = None,
    camera_id: str | None = None,
    granularity: str = Query("day", pattern="^(day|week|month)$"),
    db: Session = Depends(get_db),
    user: User = Depends(require_any),
):
    """Dashboard thống kê: chỉ đọc, mọi vai trò đều xem được."""
    d_to = date_to or _parse_date(None, db)
    d_from = date_from or stats_svc.default_range(d_to)[0]
    if d_from > d_to:
        raise HTTPException(400, "Ngày bắt đầu phải trước ngày kết thúc")
    if (d_to - d_from).days > 366:
        raise HTTPException(400, "Khoảng thời gian tối đa 1 năm")
    audit(
        db,
        user.user_id,
        "view",
        "stats",
        None,
        date_from=str(d_from),
        date_to=str(d_to),
        class_id=class_id,
        person_id=person_id,
    )
    db.commit()
    return stats_svc.dashboard(
        db, d_from, d_to, class_id=class_id, person_id=person_id, camera_id=camera_id or None, granularity=granularity
    )


@router.get("/reports/daily")
def daily_report(
    day: date | None = None,
    date_to: date | None = None,
    class_id: int | None = None,
    fmt: str = Query("xlsx", alias="format", pattern="^(xlsx|csv)$"),
    sheet: str = Query("attendance", pattern="^(attendance|violations|events|classes)$"),
    db: Session = Depends(get_db),
    user: User = Depends(require_any),
):
    """Xuất báo cáo nề nếp theo ngày (hoặc từ ngày `day` đến `date_to`): Excel nhiều trang tính hoặc một bảng CSV."""
    d_from = _parse_date(day, db)
    d_to = date_to or d_from
    if d_from > d_to:
        raise HTTPException(400, "Ngày bắt đầu phải trước ngày kết thúc")
    if (d_to - d_from).days > 92:
        raise HTTPException(400, "Báo cáo tối đa 3 tháng mỗi lần xuất")
    data = report_svc.build(db, d_from, d_to, class_id=class_id)
    audit(db, user.user_id, "export", "report", None, date_from=str(d_from), date_to=str(d_to), class_id=class_id, format=fmt)
    db.commit()
    now = datetime.now(school_tz(load_policy(db)))
    if fmt == "xlsx":
        body = report_svc.to_xlsx(data, now)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        name = report_svc.filename(data, "xlsx")
    else:
        body = report_svc.to_csv(data, sheet)
        media = "text/csv; charset=utf-8"
        name = report_svc.filename(data, "csv").replace(".csv", f"_{sheet}.csv")
    from urllib.parse import quote

    ascii_name = name.encode("ascii", "ignore").decode() or "bao_cao.xlsx"
    return Response(
        body,
        media_type=media,
        headers={"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"},
    )


@router.get("/stream")
async def stream(request: Request, _: dict = Depends(token_claims)):
    """SSE: đẩy event mới / event được sửa / trạng thái gateway lên dashboard."""

    async def gen():
        q = broker.subscribe()
        try:
            yield "retry: 3000\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {msg}\n\n"
                except TimeoutError:
                    yield ": ping\n\n"
        finally:
            broker.unsubscribe(q)

    return StreamingResponse(
        gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )
