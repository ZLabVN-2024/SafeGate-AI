"""Quản lý danh mục: lớp, người, khuôn mặt, xe, camera, cấu hình luật, đồng bộ gallery."""

import asyncio
import re
import time
import uuid
from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from checkin.backend.auth import require_admin, require_any, require_roles, token_claims
from checkin.backend.db import get_db
from checkin.backend.models import (
    Camera,
    FaceEmbedding,
    Gateway,
    Person,
    SchoolClass,
    StudentVehicle,
    User,
    utcnow,
)
from checkin.backend.schemas import (
    CameraIn,
    CameraOut,
    CameraUpdate,
    ClassIn,
    ClassOut,
    FaceOut,
    PersonIn,
    PersonOut,
    PersonUpdate,
    PolicyUpdate,
    VehicleIn,
    VehicleOut,
    VehicleUpdate,
)
from checkin.backend.services import gallery as gallery_svc
from checkin.backend.services import persons as person_svc
from checkin.backend.services.common import audit, barrier_cmds, broker, previews
from checkin.backend.services.policy import (
    bump_gallery_version,
    gallery_version,
    load_policy,
    rule_version,
    set_policy,
)
from checkin.config import get_settings
from checkin.vision.face import get_face_analyzer

router = APIRouter(prefix="/api", tags=["manage"])

MAX_UPLOAD = 10 * 1024 * 1024


def _get(db: Session, model, key):
    obj = db.get(model, key)
    if obj is None:
        raise HTTPException(404, "Không tìm thấy")
    return obj


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(409, "Dữ liệu bị trùng hoặc tham chiếu không hợp lệ") from e


# ---------- Lớp ----------


@router.get("/classes", response_model=list[ClassOut])
def list_classes(db: Session = Depends(get_db), _: User = Depends(require_any)):
    return db.scalars(select(SchoolClass).order_by(SchoolClass.school_year.desc(), SchoolClass.name)).all()


@router.post("/classes", response_model=ClassOut, status_code=201)
def create_class(body: ClassIn, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    c = SchoolClass(**body.model_dump())
    db.add(c)
    _commit(db)
    audit(db, admin.user_id, "create", "class", c.class_id)
    db.commit()
    return c


@router.put("/classes/{class_id}", response_model=ClassOut)
def update_class(class_id: int, body: ClassIn, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    c = _get(db, SchoolClass, class_id)
    c.name, c.school_year = body.name, body.school_year
    audit(db, admin.user_id, "update", "class", class_id)
    _commit(db)
    return c


@router.delete("/classes/{class_id}", status_code=204)
def delete_class(class_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    db.delete(_get(db, SchoolClass, class_id))
    audit(db, admin.user_id, "delete", "class", class_id)
    _commit(db)


# ---------- Người (học sinh, giáo viên/nhân viên) ----------


def _person_out(db: Session, p: Person) -> PersonOut:
    out = PersonOut.model_validate(p)
    out.class_name = p.school_class.name if p.school_class else None
    out.face_count = db.scalar(
        select(func.count()).where(FaceEmbedding.person_id == p.person_id, FaceEmbedding.is_active.is_(True))
    )
    out.vehicle_count = db.scalar(
        select(func.count()).where(StudentVehicle.person_id == p.person_id, StudentVehicle.is_active.is_(True))
    )
    return out


@router.get("/persons", response_model=list[PersonOut])
def list_persons(
    q: str | None = None,
    class_id: int | None = None,
    person_type: str | None = None,
    active: bool | None = None,
    face: str | None = Query(None, pattern="^(yes|no)$"),
    limit: int = Query(200, le=2000),
    db: Session = Depends(get_db),
    _: User = Depends(require_any),
):
    face_count = (
        select(FaceEmbedding.person_id, func.count().label("n"))
        .where(FaceEmbedding.is_active.is_(True))
        .group_by(FaceEmbedding.person_id)
        .subquery()
    )
    veh_count = (
        select(StudentVehicle.person_id, func.count().label("n"))
        .where(StudentVehicle.is_active.is_(True))
        .group_by(StudentVehicle.person_id)
        .subquery()
    )
    stmt = (
        select(Person, face_count.c.n, veh_count.c.n)
        .outerjoin(face_count, face_count.c.person_id == Person.person_id)
        .outerjoin(veh_count, veh_count.c.person_id == Person.person_id)
        .order_by(Person.person_type, Person.full_name)
        .limit(limit)
    )
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Person.full_name.ilike(like), Person.code.ilike(like)))
    if class_id is not None:
        stmt = stmt.where(Person.class_id == class_id)
    if person_type:
        stmt = stmt.where(Person.person_type == person_type)
    if active is not None:
        stmt = stmt.where(Person.is_active.is_(active))
    if face == "yes":
        stmt = stmt.where(face_count.c.n > 0)
    elif face == "no":
        stmt = stmt.where(face_count.c.n.is_(None))
    out = []
    for p, nf, nv in db.execute(stmt).unique():
        o = PersonOut.model_validate(p)
        o.class_name = p.school_class.name if p.school_class else None
        o.face_count, o.vehicle_count = nf or 0, nv or 0
        out.append(o)
    return out


@router.post("/persons", response_model=PersonOut, status_code=201)
def create_person(body: PersonIn, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    data = body.model_dump()
    data["position"] = (data.get("position") or "").strip() or None
    if data["person_type"] == "staff":
        data["class_id"] = None  # thầy cô / nhân viên không thuộc lớp học sinh
    else:
        data["position"] = None
    p = Person(**data)
    db.add(p)
    _commit(db)
    audit(db, admin.user_id, "create", "person", p.person_id)
    db.commit()
    return _person_out(db, p)


@router.get("/persons/{person_id}", response_model=PersonOut)
def get_person(person_id: int, db: Session = Depends(get_db), _: User = Depends(require_any)):
    return _person_out(db, _get(db, Person, person_id))


@router.patch("/persons/{person_id}", response_model=PersonOut)
def update_person(
    person_id: int, body: PersonUpdate, db: Session = Depends(get_db), admin: User = Depends(require_admin)
):
    p = _get(db, Person, person_id)
    changes = body.model_dump(exclude_unset=True)
    if "position" in changes:
        changes["position"] = (changes["position"] or "").strip() or None
    for k, v in changes.items():
        setattr(p, k, v)
    if p.person_type == "staff":
        p.class_id = None
    else:
        p.position = None
    if {"is_active", "person_type"} & changes.keys():
        bump_gallery_version(db)  # gateway cần biết người bị vô hiệu hóa / đổi loại
    audit(db, admin.user_id, "update", "person", person_id, fields=sorted(changes))
    _commit(db)
    db.refresh(p)
    return _person_out(db, p)


@router.delete("/persons/{person_id}")
def delete_person(
    person_id: int,
    delete_events: bool = False,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Xóa hẳn một người khỏi CSDL (khác "Nghỉ / vô hiệu hóa"): xóa FaceID, ảnh khuôn mặt, xe, điểm danh.

    delete_events=false: giữ lượt vào nhưng gỡ tên (thành "không xác định"); true: xóa luôn lượt vào và ảnh bằng chứng.
    """
    p = _get(db, Person, person_id)
    info = {"code": p.code, "full_name": p.full_name, "person_type": p.person_type}
    res = person_svc.delete_person(db, p, delete_events=delete_events)
    audit(db, admin.user_id, "delete", "person", person_id, **info, delete_events=delete_events, **res.summary())
    _commit(db)
    files = person_svc.remove_files(res.files)
    return {**res.summary(), "files_removed": files, "gallery_version": gallery_version(db)}


@router.post("/persons/delete")
def delete_persons(body: dict, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    """Xóa nhiều người một lần (VD: học sinh đã ra trường): {"person_ids": [...], "delete_events": bool}."""
    ids = [int(i) for i in body.get("person_ids") or []]
    if not ids:
        raise HTTPException(422, "Chưa chọn người nào")
    delete_events = bool(body.get("delete_events"))
    total: dict[str, int] = {}
    files: list[str] = []
    people = db.scalars(select(Person).where(Person.person_id.in_(ids))).unique().all()
    for p in people:
        info = {"code": p.code, "full_name": p.full_name, "person_type": p.person_type}
        pid = p.person_id
        res = person_svc.delete_person(db, p, delete_events=delete_events)
        audit(db, admin.user_id, "delete", "person", pid, **info, delete_events=delete_events, **res.summary())
        for k, v in res.summary().items():
            total[k] = total.get(k, 0) + v
        files += res.files
    _commit(db)
    return {
        "deleted": len(people),
        **total,
        "files_removed": person_svc.remove_files(files),
        "gallery_version": gallery_version(db),
    }


# ---------- Khuôn mặt ----------


async def _read_uploads(files: list[UploadFile]) -> list[tuple[str, bytes]]:
    out = []
    for f in files:
        data = await f.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, f"Ảnh {f.filename} quá lớn")
        out.append((f.filename or "image.jpg", data))
    return out


@router.get("/persons/{person_id}/faces", response_model=list[FaceOut])
def list_faces(person_id: int, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    audit(db, user.user_id, "view", "faces", person_id)
    db.commit()
    rows = db.scalars(
        select(FaceEmbedding).where(FaceEmbedding.person_id == person_id).order_by(FaceEmbedding.created_at)
    ).all()
    out = []
    for r in rows:
        o = FaceOut.model_validate(r)
        o.source = gallery_svc.enroll_source(r.source_image_path)
        out.append(o)
    return out


@router.post("/faces/check")
async def check_face(file: UploadFile = File(...), _: User = Depends(require_admin)):
    """Kiểm tra chất lượng ảnh trước khi đăng ký (dùng cho chụp webcam)."""
    ((_, data),) = await _read_uploads([file])
    img = gallery_svc.decode_image(data)
    if img is None:
        raise HTTPException(400, "Không đọc được ảnh")
    analyzer = await run_in_threadpool(get_face_analyzer)
    face, report, issues = await run_in_threadpool(gallery_svc.check_image, analyzer, img)
    return {
        "ok": not issues,
        "issues": issues,
        "score": report.score if report else None,
        "bbox": face.bbox.tolist() if face is not None else None,
        "metrics": report.metrics if report else None,
    }


@router.post("/persons/{person_id}/faces")
async def enroll_faces(
    person_id: int,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    person = _get(db, Person, person_id)
    uploads = await _read_uploads(files)
    analyzer = await run_in_threadpool(get_face_analyzer)
    results = await run_in_threadpool(gallery_svc.enroll_images, db, analyzer, person, uploads)
    accepted = [r.embedding_id for r in results if r.accepted]
    audit(db, admin.user_id, "enroll_face", "person", person_id, accepted=accepted)
    db.commit()
    return {
        "gallery_version": gallery_version(db),
        "results": [
            {
                "filename": r.filename,
                "accepted": r.accepted,
                "issues": r.issues,
                "score": r.quality.score if r.quality else None,
                "embedding_id": r.embedding_id,
            }
            for r in results
        ],
    }


@router.get("/faceid/next-code")
def next_person_code(
    prefix: str = Query("HS", max_length=20), db: Session = Depends(get_db), _: User = Depends(require_any)
):
    """Mã học sinh kế tiếp chưa dùng theo tiền tố (vd. HS2026 -> HS2026001, HS2026002...)."""
    import re as _re

    codes = db.scalars(select(Person.code).where(Person.code.like(f"{prefix}%"))).all()
    nums = [int(m.group(1)) for c in codes if (m := _re.fullmatch(_re.escape(prefix) + r"(\d+)", c))]
    width = max([len(c) - len(prefix) for c in codes if c[len(prefix) :].isdigit()] + [3])
    return {"code": f"{prefix}{(max(nums) + 1 if nums else 1):0{width}d}"}


@router.post("/faces/identify")
async def identify_face(
    file: UploadFile = File(...), db: Session = Depends(get_db), _: User = Depends(require_roles("admin", "gate_staff"))
):
    """Quẹt mặt thử: so khuôn mặt trong ảnh với toàn bộ FaceID đang dùng (cùng ngưỡng với trạm)."""
    ((_n, data),) = await _read_uploads([file])
    img = gallery_svc.decode_image(data)
    if img is None:
        raise HTTPException(400, "Không đọc được ảnh")
    analyzer = await run_in_threadpool(get_face_analyzer)
    faces = await run_in_threadpool(analyzer.analyze, img)
    if not faces:
        return {"status": "no_face"}
    face = max(faces, key=lambda f: f.width * f.height)
    rows = db.execute(
        select(FaceEmbedding.person_id, FaceEmbedding.embedding)
        .join(Person, Person.person_id == FaceEmbedding.person_id)
        .where(
            FaceEmbedding.is_active.is_(True),
            Person.is_active.is_(True),
            FaceEmbedding.model_version == analyzer.model_version,
        )
    ).all()
    policy = load_policy(db)
    thr, margin = float(policy.get("face_match_threshold", 0.45)), float(policy.get("face_match_margin", 0.05))
    if not rows:
        return {"status": "unknown", "score": 0.0, "candidates": [], "bbox": face.bbox.tolist(), "empty": True}
    import numpy as _np

    mat = _np.stack([_np.frombuffer(e, dtype=_np.float32) for _, e in rows])
    mat = mat / _np.linalg.norm(mat, axis=1, keepdims=True)
    emb = face.embedding / (_np.linalg.norm(face.embedding) + 1e-9)
    best: dict[int, float] = {}
    for (pid, _e), sc in zip(rows, (mat @ emb).tolist(), strict=True):
        best[pid] = max(best.get(pid, -1.0), sc)
    ranked = sorted(best.items(), key=lambda kv: -kv[1])[:3]
    people = {p.person_id: p for p in db.scalars(select(Person).where(Person.person_id.in_([k for k, _ in ranked])))}

    def info(pid: int, sc: float) -> dict:
        p = people[pid]
        return {
            "person_id": pid,
            "full_name": p.full_name,
            "code": p.code,
            "score": round(sc, 4),
            "class_name": p.school_class.name if p.school_class else None,
            "person_type": p.person_type,
            "position": p.position,
        }

    top_pid, top = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else -1.0
    ok = top >= thr and top - second >= margin
    return {
        "status": "pass" if ok else "unknown",
        "person": info(top_pid, top) if ok else None,
        "score": round(top, 4),
        "threshold": thr,
        "candidates": [info(k, v) for k, v in ranked],
        "bbox": face.bbox.tolist(),
    }


# ---------- FaceID: thống kê, nhập dữ liệu hàng loạt ----------


@router.get("/faceid/summary")
def faceid_summary(db: Session = Depends(get_db), _: User = Depends(require_any)):
    """Tình trạng dữ liệu FaceID và đồng bộ xuống các trạm."""
    from datetime import timedelta as _td

    active = select(Person).where(Person.is_active.is_(True))
    students = db.scalar(select(func.count()).select_from(active.where(Person.person_type == "student").subquery()))
    staff = db.scalar(select(func.count()).select_from(active.where(Person.person_type == "staff").subquery()))
    with_face = db.scalar(
        select(func.count(func.distinct(FaceEmbedding.person_id)))
        .join(Person, Person.person_id == FaceEmbedding.person_id)
        .where(FaceEmbedding.is_active.is_(True), Person.is_active.is_(True))
    )
    faces = db.scalars(select(FaceEmbedding.source_image_path).where(FaceEmbedding.is_active.is_(True))).all()
    gate_faces = sum(1 for f in faces if gallery_svc.enroll_source(f) == "gate")
    ver = gallery_version(db)
    fresh = utcnow() - _td(seconds=15)
    stations = [
        {
            "gateway_id": g.gateway_id,
            "gallery_version": g.gallery_version,
            "synced": g.gallery_version == ver,
            "online": g.last_seen_at is not None and g.last_seen_at >= fresh,
            "last_seen_at": g.last_seen_at.isoformat() if g.last_seen_at else None,
        }
        for g in db.scalars(select(Gateway).order_by(Gateway.gateway_id))
    ]
    return {
        "students": students or 0,
        "staff": staff or 0,
        "people": (students or 0) + (staff or 0),
        "with_face": with_face or 0,
        "faces": len(faces),
        "gate_faces": gate_faces,
        "gallery_version": ver,
        "stations": stations,
    }


ROSTER_TEMPLATE = (
    "Mã,Họ tên,Loại,Lớp,Năm học,Chức vụ\n"
    "HS2026001,Nguyễn Văn An,Học sinh,10A1,2026-2027,\n"
    "HS2026002,Trần Thị Bình,Học sinh,10A2,2026-2027,\n"
    "GV2026001,Lê Thị Hoa,Giáo viên,,,Giáo viên Toán\n"
)


@router.get("/faceid/roster-template")
def roster_template(_: User = Depends(require_any)):
    return Response(
        ("\ufeff" + ROSTER_TEMPLATE).encode("utf-8"),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="mau_danh_sach_hoc_sinh_giao_vien.csv"'},
    )


@router.post("/persons/import")
async def import_persons(
    file: UploadFile = File(...),
    school_year: str = Query("2026-2027"),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Nhập danh sách học sinh / thầy cô (.xlsx / .csv): thêm mới hoặc cập nhật theo mã, tự tạo lớp còn thiếu."""
    data = await file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "File quá lớn (tối đa 10 MB)")
    try:
        records = gallery_svc.parse_roster(file.filename or "", data)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    except Exception:
        raise HTTPException(422, "Không đọc được file. Dùng .xlsx hoặc .csv theo file mẫu") from None
    if not records:
        raise HTTPException(422, "File không có dòng dữ liệu nào")
    res = gallery_svc.import_roster(db, records, school_year)
    audit(db, admin.user_id, "import", "persons", None, **{k: v for k, v in res.items() if k != "new_classes"})
    db.commit()
    return res


@router.post("/faces/import-zip")
async def import_faces_zip(
    file: UploadFile = File(...), db: Session = Depends(get_db), admin: User = Depends(require_admin)
):
    """Đăng ký FaceID hàng loạt: ZIP ảnh, thư mục hoặc tên file bắt đầu bằng mã học sinh."""
    data = await file.read(500 * 1024 * 1024 + 1)
    if len(data) > 500 * 1024 * 1024:
        raise HTTPException(413, "File ZIP quá lớn (tối đa 500 MB)")
    try:
        groups = gallery_svc.zip_face_files(data)
    except Exception:
        raise HTTPException(422, "Không đọc được file ZIP") from None
    if not groups:
        raise HTTPException(422, "ZIP không có ảnh .jpg / .png nào")
    analyzer = await run_in_threadpool(get_face_analyzer)
    persons = {p.code: p for p in db.scalars(select(Person).where(Person.code.in_(list(groups))))}
    report, accepted, rejected = [], 0, 0
    for code, files in sorted(groups.items()):
        p = persons.get(code)
        if p is None:
            report.append(
                {
                    "code": code,
                    "full_name": None,
                    "accepted": 0,
                    "rejected": len(files),
                    "issues": ["Không có học sinh mang mã này"],
                }
            )
            rejected += len(files)
            continue
        results = await run_in_threadpool(gallery_svc.enroll_images, db, analyzer, p, files)
        ok = sum(r.accepted for r in results)
        accepted += ok
        rejected += len(results) - ok
        issues = sorted({i for r in results for i in r.issues})
        report.append(
            {"code": code, "full_name": p.full_name, "accepted": ok, "rejected": len(results) - ok, "issues": issues}
        )
    audit(db, admin.user_id, "enroll_zip", "faces", None, accepted=accepted, rejected=rejected)
    db.commit()
    return {"accepted": accepted, "rejected": rejected, "people": report, "gallery_version": gallery_version(db)}


@router.patch("/faces/{embedding_id}", response_model=FaceOut)
def set_face_active(
    embedding_id: int, is_active: bool, db: Session = Depends(get_db), admin: User = Depends(require_admin)
):
    fe = _get(db, FaceEmbedding, embedding_id)
    fe.is_active = is_active
    bump_gallery_version(db)
    audit(db, admin.user_id, "update", "face", embedding_id, is_active=is_active)
    db.commit()
    return fe


@router.get("/faces/{embedding_id}/image")
def face_image(embedding_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    fe = _get(db, FaceEmbedding, embedding_id)
    audit(db, admin.user_id, "view", "face_image", embedding_id)
    db.commit()
    return _file(fe.source_image_path)


def _file(rel_path: str | None) -> FileResponse:
    if not rel_path:
        raise HTTPException(404, "Không có file")
    base = get_settings().data_dir.resolve()
    path = (base / rel_path).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        raise HTTPException(404, "Không có file")
    return FileResponse(path)


# ---------- Xe đã đăng ký ----------


@router.get("/persons/{person_id}/vehicles", response_model=list[VehicleOut])
def list_vehicles(person_id: int, db: Session = Depends(get_db), _: User = Depends(require_any)):
    return db.scalars(select(StudentVehicle).where(StudentVehicle.person_id == person_id)).all()


@router.post("/persons/{person_id}/vehicles", response_model=VehicleOut, status_code=201)
def create_vehicle(
    person_id: int, body: VehicleIn, db: Session = Depends(get_db), admin: User = Depends(require_admin)
):
    person = _get(db, Person, person_id)
    if person.person_type != "student":
        raise HTTPException(400, "Chỉ đăng ký xe cho học sinh")
    v = StudentVehicle(person_id=person_id, **body.model_dump())
    db.add(v)
    db.flush()
    audit(db, admin.user_id, "create", "vehicle", v.vehicle_id, person_id=person_id)
    db.commit()
    return v


@router.patch("/vehicles/{vehicle_id}", response_model=VehicleOut)
def update_vehicle(
    vehicle_id: int, body: VehicleUpdate, db: Session = Depends(get_db), admin: User = Depends(require_admin)
):
    v = _get(db, StudentVehicle, vehicle_id)
    changes = body.model_dump(exclude_unset=True)
    for k, val in changes.items():
        setattr(v, k, val)
    if {"vehicle_class", "engine_cc"} & changes.keys():
        v.verified_by, v.verified_at = None, None  # thông tin xe đổi thì phải xác nhận lại
    audit(db, admin.user_id, "update", "vehicle", vehicle_id, fields=sorted(changes))
    db.commit()
    return v


@router.post("/vehicles/{vehicle_id}/verify", response_model=VehicleOut)
def verify_vehicle(vehicle_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    v = _get(db, StudentVehicle, vehicle_id)
    v.verified_by, v.verified_at = admin.user_id, utcnow()
    audit(db, admin.user_id, "verify", "vehicle", vehicle_id)
    db.commit()
    return v


@router.post("/vehicles/{vehicle_id}/image", response_model=VehicleOut)
async def upload_vehicle_image(
    vehicle_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    v = _get(db, StudentVehicle, vehicle_id)
    ((_, data),) = await _read_uploads([file])
    if gallery_svc.decode_image(data) is None:
        raise HTTPException(400, "Không đọc được ảnh")
    s = get_settings()
    s.vehicle_image_dir.mkdir(parents=True, exist_ok=True)
    path = s.vehicle_image_dir / f"{vehicle_id}_{uuid.uuid4().hex[:8]}{Path(file.filename or '').suffix or '.jpg'}"
    path.write_bytes(data)
    v.image_path = path.relative_to(s.data_dir).as_posix()
    audit(db, admin.user_id, "upload_image", "vehicle", vehicle_id)
    db.commit()
    return v


@router.get("/vehicles/{vehicle_id}/image")
def vehicle_image(vehicle_id: int, db: Session = Depends(get_db), _: User = Depends(require_any)):
    return _file(_get(db, StudentVehicle, vehicle_id).image_path)


# ---------- Camera ----------


@router.get("/cameras", response_model=list[CameraOut])
def list_cameras(db: Session = Depends(get_db), _: User = Depends(require_any)):
    return db.scalars(select(Camera).order_by(Camera.camera_id)).all()


@router.get("/cameras/{camera_id}/preview")
def camera_preview(camera_id: str, _: User = Depends(require_any)):
    """Hình trực tiếp mới nhất của camera; 404 khi gateway chưa gửi hoặc đã quá 10 giây không gửi."""
    item = previews.get(camera_id)
    if item is None:
        raise HTTPException(404, "Camera chưa có hình trực tiếp")
    jpeg, age, info = item
    headers = {"Cache-Control": "no-store", "X-Preview-Age": f"{age:.1f}"}
    if info.get("fps") is not None:
        headers["X-Preview-Fps"] = f"{info['fps']:.1f}"
    return Response(jpeg, media_type="image/jpeg", headers=headers)


require_operator = require_roles("admin", "gate_staff")  # được đổi nguồn video, tải video lên
VIDEO_EXT = {".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v"}
MAX_VIDEO_BYTES = 2 * 1024**3


def _station(db: Session, camera_id: str) -> dict:
    """Trạng thái trạm (gateway) phục vụ camera: còn kết nối không, đang phát nguồn nào, có lỗi không."""
    fresh = utcnow() - timedelta(seconds=8)
    for gw in db.scalars(select(Gateway).where(Gateway.last_seen_at >= fresh)):
        info = gw.info or {}
        if camera_id in (info.get("camera_ids") or []):
            st = info.get("station") or {}
            return {
                "online": True,
                "gateway_id": gw.gateway_id,
                "source": st.get("source"),
                "state": st.get("state"),
                "error": st.get("error"),
                "webcams": st.get("webcams"),  # None: trạm bản cũ chưa quét webcam
                "barrier": st.get("barrier"),
            }
    return {"online": False}


@router.get("/cameras/{camera_id}/live")
def camera_live(camera_id: str, db: Session = Depends(get_db), _: User = Depends(require_any)):
    """Trạng thái camera cho trang giám sát: hình trực tiếp, trạm nhận diện và nguồn đang chọn."""
    cam = _get(db, Camera, camera_id)
    out = {
        "online": False,
        "station": _station(db, camera_id),
        "source_uri": cam.source_uri,
        "loop": bool((cam.config or {}).get("loop")),
    }
    item = previews.get(camera_id, max_age_s=3.0)
    if item is not None:
        _, age, info = item
        out.update(online=True, age=round(age, 1), fps=info.get("fps"), state=info.get("state"))
    return out


@router.post("/cameras/{camera_id}/source")
def set_camera_source(
    camera_id: str, body: dict, db: Session = Depends(get_db), user: User = Depends(require_operator)
):
    """Chọn nguồn cho camera: {"source_uri": "0" | "rtsp://..." | "data/videos/x.mp4", "loop": bool}.

    Trạm chạy --serve đổi sang nguồn mới trong vài giây; gửi lại cùng nguồn thì phát lại từ đầu (source_rev tăng).
    """
    uri = str(body.get("source_uri") or "").strip()
    if not uri:
        raise HTTPException(422, "Thiếu nguồn video")
    if not (uri.isdigit() or uri.lower().startswith(("rtsp://", "rtsps://", "http://", "https://"))):
        name = Path(uri).name
        if not (get_settings().data_dir / "videos" / name).is_file():
            raise HTTPException(404, "Không tìm thấy video đã tải lên")
        uri = f"data/videos/{name}"
    cam = _get(db, Camera, camera_id)
    cfg = dict(cam.config or {})
    cfg["source_rev"] = int(cfg.get("source_rev") or 0) + 1
    cfg["loop"] = bool(body.get("loop", cfg.get("loop", False)))
    cfg.setdefault("mode", "lane")
    cam.source_uri = uri
    cam.config = cfg
    audit(db, user.user_id, "update", "camera_source", camera_id, source_uri=uri)
    db.commit()
    broker.publish("camera", {"camera_id": camera_id, "source_uri": uri, "loop": cfg["loop"]})
    return {"camera_id": camera_id, "source_uri": uri, "loop": cfg["loop"], "source_rev": cfg["source_rev"]}


@router.get("/cameras/{camera_id}/barrier")
def get_barrier(camera_id: str, db: Session = Depends(get_db), _: User = Depends(require_any)):
    """Cấu hình barrier (USB serial tới ESP32) của chốt và trạng thái trạm báo lên."""
    from checkin.gateway.barrier import normalize_config

    cam = _get(db, Camera, camera_id)
    return {"config": normalize_config((cam.config or {}).get("barrier")), "status": _station(db, camera_id).get("barrier")}


@router.put("/cameras/{camera_id}/barrier")
def set_barrier(camera_id: str, body: dict, db: Session = Depends(get_db), user: User = Depends(require_operator)):
    """Lưu cấu hình barrier; trạm áp dụng ở heartbeat kế tiếp (không cần khởi động lại)."""
    from checkin.gateway.barrier import normalize_config

    cam = _get(db, Camera, camera_id)
    try:
        barrier = normalize_config(body)
    except (TypeError, ValueError) as e:
        raise HTTPException(422, f"Cấu hình barrier không hợp lệ: {e}") from e
    if not barrier["open_cmd"] or not barrier["close_cmd"]:
        raise HTTPException(422, "Lệnh mở / đóng không được để trống")
    cam.config = {**(cam.config or {}), "barrier": barrier}
    audit(db, user.user_id, "update", "camera_barrier", camera_id, **barrier)
    db.commit()
    return {"config": barrier}


@router.post("/cameras/{camera_id}/barrier/{action}", status_code=202)
def barrier_command(camera_id: str, action: str, db: Session = Depends(get_db), user: User = Depends(require_operator)):
    """Mở / đóng barrier bằng tay (thử kết nối, cho khách qua). Trạm thực hiện trong khoảng 2 giây."""
    if action not in ("open", "close"):
        raise HTTPException(404, "Lệnh không hợp lệ")
    _get(db, Camera, camera_id)
    barrier_cmds.push(camera_id, action)
    audit(db, user.user_id, action, "barrier", camera_id)
    db.commit()
    return {"queued": action}


def _video_dir() -> Path:
    d = get_settings().data_dir / "videos"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _video_info(f: Path) -> dict:
    st = f.stat()
    return {
        "name": f.name,
        "source_uri": f"data/videos/{f.name}",
        "size": st.st_size,
        "uploaded_at": st.st_mtime,
        "title": re.sub(r"^\d{8}-\d{6}_", "", f.name),
    }


@router.get("/videos")
def list_videos(_: User = Depends(require_any)):
    files = [f for f in _video_dir().iterdir() if f.suffix.lower() in VIDEO_EXT and f.is_file()]
    return [_video_info(f) for f in sorted(files, key=lambda f: f.stat().st_mtime, reverse=True)]


@router.post("/videos", status_code=201)
async def upload_video(file: UploadFile = File(...), user: User = Depends(require_operator)):
    """Tải video lên để trạm phân tích (chọn làm nguồn camera trên trang Giám sát)."""
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in VIDEO_EXT:
        raise HTTPException(415, "Chỉ nhận video .mp4, .avi, .mov, .mkv, .webm")
    stem = re.sub(r"[^\w.-]+", "_", Path(file.filename).stem, flags=re.UNICODE).strip("._")[:60] or "video"
    dest = _video_dir() / f"{time.strftime('%Y%m%d-%H%M%S')}_{stem}{suffix}"
    size = 0
    try:
        with dest.open("wb") as out:
            while chunk := await file.read(1 << 20):
                size += len(chunk)
                if size > MAX_VIDEO_BYTES:
                    raise HTTPException(413, "Video quá lớn (tối đa 2 GB)")
                out.write(chunk)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    await run_in_threadpool(_make_thumb, dest)
    return _video_info(dest)


def _make_thumb(video: Path) -> None:
    import cv2

    cap = cv2.VideoCapture(str(video))
    n = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * 0.2))
    ok, img = cap.read()
    cap.release()
    if ok:
        h, w = img.shape[:2]
        img = cv2.resize(img, (320, round(h * 320 / w)))
        cv2.imwrite(str(video.with_suffix(".jpg")), img)


@router.get("/videos/{name}/thumb")
def video_thumb(name: str, _: User = Depends(require_any)):
    f = _video_dir() / Path(name).name
    thumb = f.with_suffix(".jpg")
    if not thumb.is_file() and f.is_file():
        _make_thumb(f)
    if not thumb.is_file():
        raise HTTPException(404, "Chưa có ảnh xem trước")
    return FileResponse(thumb, media_type="image/jpeg")


@router.delete("/videos/{name}", status_code=204)
def delete_video(name: str, user: User = Depends(require_operator)):
    f = _video_dir() / Path(name).name
    if not f.is_file() or f.suffix.lower() not in VIDEO_EXT:
        raise HTTPException(404, "Không tìm thấy video")
    f.unlink()
    f.with_suffix(".jpg").unlink(missing_ok=True)


@router.get("/cameras/{camera_id}/mjpeg")
async def camera_mjpeg(camera_id: str, request: Request, _: dict = Depends(token_claims)):
    """Luồng MJPEG từ các ảnh gateway gửi lên: thẻ <img> hiển thị liên tục, không phải tải lại từng ảnh."""

    async def gen():
        last = None
        while not await request.is_disconnected():
            item = previews.latest(camera_id)
            if item is None or item[0] == last:
                await asyncio.sleep(0.03)
                continue
            last, jpeg = item
            head = b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpeg)).encode() + b"\r\n\r\n"
            yield head + jpeg + b"\r\n"

    return StreamingResponse(
        gen(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/cameras", response_model=CameraOut, status_code=201)
def create_camera(body: CameraIn, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    c = Camera(**body.model_dump())
    db.add(c)
    audit(db, admin.user_id, "create", "camera", body.camera_id)
    _commit(db)
    return c


@router.patch("/cameras/{camera_id}", response_model=CameraOut)
def update_camera(
    camera_id: str, body: CameraUpdate, db: Session = Depends(get_db), admin: User = Depends(require_admin)
):
    c = _get(db, Camera, camera_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(c, k, v)
    audit(db, admin.user_id, "update", "camera", camera_id)
    db.commit()
    return c


# ---------- Cấu hình luật ----------


@router.get("/policy")
def get_policy(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    return {"rule_version": rule_version(db), "values": load_policy(db)}


@router.put("/policy")
def update_policy(body: PolicyUpdate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    try:
        version = set_policy(db, body.values, admin.user_id)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    audit(db, admin.user_id, "update", "policy", version, keys=sorted(body.values))
    db.commit()
    return {"rule_version": version, "values": load_policy(db)}


# ---------- Đồng bộ gallery ----------


@router.get("/gallery/status")
def gallery_status(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    gws = db.scalars(select(Gateway).order_by(Gateway.gateway_id)).all()
    return {
        "gallery_version": gallery_version(db),
        "embeddings": db.scalar(select(func.count()).where(FaceEmbedding.is_active.is_(True))),
        "gateways": [
            {
                "gateway_id": g.gateway_id,
                "gallery_version": g.gallery_version,
                "last_seen_at": g.last_seen_at,
                "sync_requested_at": g.sync_requested_at,
                "info": g.info,
            }
            for g in gws
        ],
    }


@router.post("/gallery/sync")
def request_sync(gateway_id: str | None = None, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    """Nút "Đồng bộ ngay": gateway nhận cờ ở lần heartbeat kế tiếp (vài giây)."""
    stmt = select(Gateway)
    if gateway_id:
        stmt = stmt.where(Gateway.gateway_id == gateway_id)
    now = utcnow()
    n = 0
    for g in db.scalars(stmt):
        g.sync_requested_at = now
        n += 1
    audit(db, admin.user_id, "sync_request", "gallery", gateway_id or "*")
    db.commit()
    return {"requested": n}


@router.post("/gallery/recompute")
async def recompute(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    analyzer = await run_in_threadpool(get_face_analyzer)
    n = await run_in_threadpool(gallery_svc.recompute_embeddings, db, analyzer)
    audit(db, admin.user_id, "recompute", "gallery", None, count=n)
    db.commit()
    return {"recomputed": n, "gallery_version": gallery_version(db)}
