"""API cho edge gateway (xác thực bằng header X-Gateway-Key)."""

import json
import logging

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from checkin.backend.auth import require_gateway
from checkin.backend.db import get_db
from checkin.backend.models import Camera, Gateway, Person, utcnow
from checkin.backend.schemas import EventIn, HeartbeatIn
from checkin.backend.services import events as event_svc
from checkin.backend.services.common import barrier_cmds, broker, previews
from checkin.backend.services.gallery import export_gallery
from checkin.backend.services.policy import gallery_version, load_policy, school_date_of
from checkin.config import get_settings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/gateway", tags=["gateway"], dependencies=[Depends(require_gateway)])

EVIDENCE_KINDS = {"face_crop": ".jpg", "frame": ".jpg", "clip": ".mp4"}
MAX_EVIDENCE = 50 * 1024 * 1024
MAX_PREVIEW = 2 * 1024 * 1024


@router.post("/events")
def post_event(
    meta: str = Form(...),
    face_crop: UploadFile | None = None,
    frame: UploadFile | None = None,
    clip: UploadFile | None = None,
    db: Session = Depends(get_db),
):
    """Nhận một lượt vào. Gửi lại cùng event_id không tạo bản ghi mới (idempotent)."""
    try:
        data = EventIn.model_validate(json.loads(meta))
    except (ValueError, ValidationError) as e:
        raise HTTPException(422, f"meta không hợp lệ: {e}") from e
    if db.get(Camera, data.camera_id) is None:
        raise HTTPException(400, f"Camera {data.camera_id} chưa được khai báo")

    # Lưu bằng chứng trước khi ghi DB; đường dẫn xác định theo event_id nên gửi lại chỉ ghi đè cùng file
    s = get_settings()
    day = school_date_of(data.occurred_at, load_policy(db)).isoformat()
    out_dir = s.evidence_dir / day
    evidence: dict[str, str] = {}
    for kind, up in (("face_crop", face_crop), ("frame", frame), ("clip", clip)):
        if up is None:
            continue
        content = up.file.read(MAX_EVIDENCE + 1)
        if len(content) > MAX_EVIDENCE:
            raise HTTPException(413, f"{kind} quá lớn")
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{data.event_id}_{kind}{EVIDENCE_KINDS[kind]}"
        path.write_bytes(content)
        evidence[kind] = path.relative_to(s.data_dir).as_posix()

    payload = data.model_dump()
    payload["candidates"] = [c.model_dump() for c in data.candidates]
    result = event_svc.ingest_event(db, payload, evidence)
    out = event_svc.event_to_dict(result.event)
    if result.created:
        broker.publish("event", out)
    return {"created": result.created, "event": out}


@router.post("/heartbeat")
def heartbeat(body: HeartbeatIn, db: Session = Depends(get_db)):
    gw = db.get(Gateway, body.gateway_id)
    if gw is None:
        gw = Gateway(gateway_id=body.gateway_id, info={})
        db.add(gw)
    gw.gallery_version = body.gallery_version
    gw.last_seen_at = utcnow()
    gw.info = {"camera_ids": body.camera_ids, **body.stats}
    force_sync = gw.sync_requested_at is not None
    gw.sync_requested_at = None
    db.commit()
    broker.publish(
        "gateway",
        {
            "gateway_id": gw.gateway_id,
            "gallery_version": gw.gallery_version,
            "camera_ids": body.camera_ids,
            "station": body.stats.get("station") or {},
        },
    )

    policy = load_policy(db)
    cams = db.scalars(select(Camera).where(Camera.camera_id.in_(body.camera_ids))).all() if body.camera_ids else []
    return {
        "gallery_version": gallery_version(db),
        "force_sync": force_sync,
        "policy": policy,
        "cameras": {
            c.camera_id: {"config": c.config, "is_active": c.is_active, "source_uri": c.source_uri} for c in cams
        },
        "barrier_cmds": barrier_cmds.pop(body.camera_ids),
    }


@router.post("/preview/{camera_id}", status_code=204)
async def post_preview(
    camera_id: str, request: Request, fps: float | None = None, state: str | None = None, visit: int | None = None
):
    """Ảnh JPEG đã vẽ khung nhận diện cho camera trực tiếp trên web (chỉ giữ ảnh mới nhất).

    state/visit: trạng thái chốt (idle/present/capture/leaving) và số lượt, để trang giám sát hiện "Đang kiểm tra".
    """
    body = await request.body()
    if not body:
        raise HTTPException(422, "Thiếu ảnh")
    if len(body) > MAX_PREVIEW:
        raise HTTPException(413, "Ảnh xem trước quá lớn")
    prev = previews.put(camera_id, body, {"fps": fps, "state": state, "visit": visit})
    if state is not None and (state, visit) != (prev.get("state"), prev.get("visit")):
        broker.publish("lane_state", {"camera_id": camera_id, "state": state, "visit": visit})


@router.get("/gallery")
def get_gallery(db: Session = Depends(get_db)):
    return export_gallery(db)


@router.get("/persons")
def person_names(db: Session = Depends(get_db)):
    """Tên rút gọn để hiển thị overlay debug tại gateway."""
    return {p.person_id: p.full_name for p in db.scalars(select(Person).where(Person.is_active.is_(True)))}
