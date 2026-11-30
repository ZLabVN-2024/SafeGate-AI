"""Đăng ký khuôn mặt (mục 11.4) và xuất gallery cho gateway (mục 4.6)."""

import base64
import uuid
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from checkin.backend.models import FaceEmbedding, Person
from checkin.backend.services.policy import bump_gallery_version, gallery_version
from checkin.config import get_settings
from checkin.vision.face import FaceAnalyzer
from checkin.vision.quality import QualityReport, QualityThresholds, assess

# Ảnh chụp tại chốt: mặt nhỏ hơn và hay nghiêng/đeo khẩu trang hơn ảnh đăng ký chụp thẳng, nhưng lại đúng điều kiện
# lúc nhận diện ở cổng -> ngưỡng riêng (vẫn loại ảnh quá mờ / không thấy mặt)
GATE_THRESHOLDS = QualityThresholds(
    min_face_px=36,
    min_det_score=0.35,
    min_sharpness=12.0,
    min_brightness=35.0,
    max_brightness=230.0,
    max_yaw=0.6,
    max_roll_deg=35.0,
)


@dataclass
class EnrollResult:
    filename: str
    accepted: bool
    issues: list[str] = field(default_factory=list)
    quality: QualityReport | None = None
    embedding_id: int | None = None


def decode_image(data: bytes) -> np.ndarray | None:
    arr = np.frombuffer(data, dtype=np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def check_image(
    analyzer: FaceAnalyzer,
    img: np.ndarray,
    thresholds: QualityThresholds | None = None,
    det_threshold: float = 0.5,
    pick_center: bool = False,
):
    """Trả về (face, report, issues). Ảnh phải có đúng một khuôn mặt đạt chất lượng.

    pick_center=True (ảnh cắt quanh một người tại chốt): có nhiều mặt thì lấy mặt gần tâm ảnh nhất
    (người ngồi cạnh lọt vào mép ảnh không làm hỏng việc đăng ký)."""
    faces = analyzer.detect(img, threshold=det_threshold)
    if not faces:
        return None, None, ["Không phát hiện khuôn mặt"]
    if pick_center:
        h, w = img.shape[:2]
        faces.sort(
            key=lambda f: ((f.bbox[0] + f.bbox[2]) / 2 - w / 2) ** 2 + ((f.bbox[1] + f.bbox[3]) / 2 - h / 2) ** 2
        )
    else:
        faces.sort(key=lambda f: f.width * f.height, reverse=True)
        if len(faces) > 1 and faces[1].width * faces[1].height > 0.25 * faces[0].width * faces[0].height:
            return None, None, ["Ảnh có nhiều khuôn mặt"]
    face = faces[0]
    report = assess(img, face, thresholds) if thresholds else assess(img, face)
    return face, report, report.issues


def enroll_images(
    db: Session,
    analyzer: FaceAnalyzer,
    person: Person,
    files: list[tuple[str, bytes]],
    source: str = "upload",
) -> list[EnrollResult]:
    """Kiểm tra chất lượng, tính embedding, lưu ảnh gốc. Caller commit; gallery_version được tăng.

    source="gate": ảnh chụp tại chốt (ngưỡng chất lượng GATE_THRESHOLDS, file lưu tên gate_*.jpg)."""
    results: list[EnrollResult] = []
    out_dir = get_settings().enrollment_dir / str(person.person_id)
    gate = source == "gate"
    added = 0
    for filename, data in files:
        img = decode_image(data)
        if img is None:
            results.append(EnrollResult(filename, False, ["Không đọc được ảnh"]))
            continue
        if gate and max(img.shape[:2]) < 400:  # ảnh cắt nhỏ quanh mặt: phóng to để bộ phát hiện mặt bắt được
            s = 400 / max(img.shape[:2])
            img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC)
        face, report, issues = (
            check_image(analyzer, img, GATE_THRESHOLDS, det_threshold=0.3, pick_center=True)
            if gate
            else check_image(analyzer, img)
        )
        if issues:
            results.append(EnrollResult(filename, False, issues, report))
            continue
        analyzer.embed_faces(img, [face])
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{'gate_' if gate else ''}{uuid.uuid4().hex}.jpg"
        cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
        row = FaceEmbedding(
            person_id=person.person_id,
            embedding=face.embedding.astype(np.float32).tobytes(),
            model_version=analyzer.model_version,
            quality_score=report.score,
            source_image_path=str(path.relative_to(get_settings().data_dir).as_posix()),
        )
        db.add(row)
        db.flush()
        added += 1
        results.append(EnrollResult(filename, True, [], report, row.embedding_id))
    if added:
        bump_gallery_version(db)
    return results


def recompute_embeddings(db: Session, analyzer: FaceAnalyzer) -> int:
    """Khi đổi model: tính lại embedding từ ảnh gốc (mục 11.4)."""
    data_dir = get_settings().data_dir
    n = 0
    for row in db.scalars(select(FaceEmbedding).where(FaceEmbedding.model_version != analyzer.model_version)):
        img = cv2.imread(str(data_dir / row.source_image_path))
        if img is None:
            row.is_active = False
            continue
        faces = analyzer.analyze(img)
        if not faces:
            row.is_active = False
            continue
        faces.sort(key=lambda f: f.width * f.height, reverse=True)
        row.embedding = faces[0].embedding.astype(np.float32).tobytes()
        row.model_version = analyzer.model_version
        n += 1
    bump_gallery_version(db)
    return n


def export_gallery(db: Session) -> dict[str, Any]:
    rows = db.execute(
        select(FaceEmbedding, Person)
        .join(Person, Person.person_id == FaceEmbedding.person_id)
        .where(FaceEmbedding.is_active.is_(True), Person.is_active.is_(True))
        .order_by(FaceEmbedding.person_id)
    ).all()
    return {
        "gallery_version": gallery_version(db),
        "items": [
            {
                "embedding_id": fe.embedding_id,
                "person_id": p.person_id,
                "person_type": p.person_type,
                "model_version": fe.model_version,
                "embedding": base64.b64encode(fe.embedding).decode(),
            }
            for fe, p in rows
        ],
    }


def enroll_source(path: str) -> str:
    """Nguồn ảnh đăng ký theo tên file: gate_*.jpg = chụp tại chốt, còn lại = tải lên / webcam."""
    return "gate" if path.rsplit("/", 1)[-1].startswith("gate_") else "upload"


# ---------------------------------------------------------------- nhập dữ liệu hàng loạt

HEADER_ALIASES = {
    "code": ("ma", "mã", "ma hs", "mã hs", "mã học sinh", "ma hoc sinh", "code", "student_id", "mshs"),
    "full_name": ("ho ten", "họ tên", "họ và tên", "ho va ten", "ten", "tên", "full_name", "name"),
    "class_name": ("lop", "lớp", "class", "class_name"),
    "school_year": ("nam hoc", "năm học", "school_year", "year"),
    "person_type": ("loai", "loại", "doi tuong", "đối tượng", "type", "person_type"),
    "position": ("chuc vu", "chức vụ", "bo mon", "bộ môn", "chức vụ / bộ môn", "position"),
}

# Giá trị cột "Loại" được coi là thầy cô / nhân viên (luôn hợp lệ khi qua cổng)
STAFF_TYPE_VALUES = {
    "gv",
    "nv",
    "gv/nv",
    "staff",
    "teacher",
    "giao vien",
    "giáo viên",
    "nhan vien",
    "nhân viên",
    "thay co",
    "thầy cô",
    "thầy",
    "cô",
    "giáo viên/nhân viên",
    "ban giám hiệu",
    "bgh",
}


def _norm(s: str) -> str:
    return " ".join(str(s or "").strip().lower().replace("_", " ").split())


def parse_roster(filename: str, data: bytes) -> list[dict[str, str]]:
    """Đọc danh sách học sinh / thầy cô từ .csv / .xlsx: dòng đầu là tiêu đề (Mã, Họ tên, Loại, Lớp, Năm học, Chức vụ)."""
    rows: list[list[str]]
    if filename.lower().endswith((".xlsx", ".xlsm")):
        import io

        from openpyxl import load_workbook

        ws = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active
        rows = [["" if c is None else str(c).strip() for c in r] for r in ws.iter_rows(values_only=True)]
    else:
        import csv
        import io

        text = data.decode("utf-8-sig", errors="replace")
        dialect = csv.Sniffer().sniff(text[:2000], delimiters=",;\t") if text.strip() else csv.excel
        rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), dialect)]
    rows = [r for r in rows if any(r)]
    if not rows:
        return []
    head = [_norm(h) for h in rows[0]]
    col = {}
    for key, aliases in HEADER_ALIASES.items():
        for i, h in enumerate(head):
            if h in aliases:
                col[key] = i
                break
    if "code" not in col or "full_name" not in col:
        raise ValueError("File cần có cột 'Mã' và 'Họ tên' ở dòng đầu (thêm 'Lớp', 'Năm học' nếu có)")
    out = []
    for r in rows[1:]:
        rec = {k: (r[i] if i < len(r) else "").strip() for k, i in col.items()}
        if rec.get("code") and rec.get("full_name"):
            out.append(rec)
    return out


def import_roster(db: Session, records: list[dict[str, str]], default_year: str) -> dict[str, Any]:
    """Thêm / cập nhật học sinh, thầy cô theo mã; tạo lớp còn thiếu. Caller commit."""
    from checkin.backend.models import SchoolClass

    created = updated = type_changed = 0
    new_classes: list[str] = []
    class_cache: dict[tuple[str, str], SchoolClass] = {}
    for rec in records:
        cls = None
        if rec.get("class_name"):
            year = rec.get("school_year") or default_year
            key = (rec["class_name"], year)
            cls = class_cache.get(key) or db.scalar(
                select(SchoolClass).where(SchoolClass.name == key[0], SchoolClass.school_year == key[1])
            )
            if cls is None:
                cls = SchoolClass(name=key[0], school_year=key[1])
                db.add(cls)
                db.flush()
                new_classes.append(f"{key[0]} ({key[1]})")
            class_cache[key] = cls
        ptype = "staff" if _norm(rec.get("person_type", "")) in STAFF_TYPE_VALUES else "student"
        position = (rec.get("position") or "").strip() or None
        p = db.scalar(select(Person).where(Person.code == rec["code"]))
        if p is None:
            db.add(
                Person(
                    code=rec["code"],
                    full_name=rec["full_name"],
                    person_type=ptype,
                    class_id=cls.class_id if cls and ptype == "student" else None,
                    position=position if ptype == "staff" else None,
                    is_active=True,
                )
            )
            created += 1
        else:
            p.full_name = rec["full_name"]
            if rec.get("person_type") and p.person_type != ptype:  # có cột Loại: cập nhật loại (HS <-> GV/NV)
                p.person_type = ptype
                type_changed += 1
            if p.person_type == "staff":
                p.class_id = None
                if position:
                    p.position = position
            else:
                p.position = None
                if cls is not None:
                    p.class_id = cls.class_id
            p.is_active = True
            updated += 1
    db.flush()
    if type_changed:
        bump_gallery_version(db)  # trạm cần loại người mới (thầy cô luôn hợp lệ)
    return {"created": created, "updated": updated, "new_classes": new_classes, "total": len(records)}


def zip_face_files(data: bytes) -> dict[str, list[tuple[str, bytes]]]:
    """ZIP ảnh FaceID -> {mã học sinh: [(tên file, bytes)]}.

    Hai cách đặt tên: thư mục theo mã (HS001/anh1.jpg) hoặc tên file bắt đầu bằng mã (HS001_1.jpg, HS001-2.jpg)."""
    import io
    import re
    import zipfile

    out: dict[str, list[tuple[str, bytes]]] = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            if info.is_dir() or not name.lower().endswith((".jpg", ".jpeg", ".png", ".webp")) or "__MACOSX" in name:
                continue
            if info.file_size > 15 * 1024 * 1024:
                continue
            parts = [p for p in name.split("/") if p]
            code = parts[-2] if len(parts) >= 2 else re.split(r"[_\-\s.]", parts[-1], maxsplit=1)[0]
            out.setdefault(code.strip(), []).append((parts[-1], z.read(info)))
    return out


def gate_face_image(frame_path, crop_path) -> bytes | None:
    """Ảnh để đăng ký từ một lượt tại chốt: tìm vị trí ảnh mặt (face_crop) trong ảnh toàn cảnh rồi cắt rộng ra
    (thêm ngữ cảnh quanh mặt: bộ phát hiện mặt làm việc tốt hơn hẳn so với ảnh cắt sát). Thiếu ảnh toàn cảnh thì
    dùng ảnh mặt."""
    crop = cv2.imread(str(crop_path)) if crop_path else None
    frame = cv2.imread(str(frame_path)) if frame_path else None
    if crop is None:
        return None
    if frame is not None and frame.shape[0] >= crop.shape[0] and frame.shape[1] >= crop.shape[1]:
        res = cv2.matchTemplate(
            cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), cv2.TM_CCOEFF_NORMED
        )
        _, score, _, (x, y) = cv2.minMaxLoc(res)
        if score >= 0.9:
            h, w = crop.shape[:2]
            cx, cy, side = x + w / 2, y + h / 2, max(w, h) * 2.2
            H, W = frame.shape[:2]
            x1, y1 = int(max(0, cx - side / 2)), int(max(0, cy - side / 2))
            x2, y2 = int(min(W, cx + side / 2)), int(min(H, cy + side / 2))
            crop = frame[y1:y2, x1:x2]
    ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return buf.tobytes() if ok else None


# ---------------------------------------------------------------- gom khuôn mặt theo người (từ các lượt chưa nhận diện)

_FACE_CACHE: dict[str, tuple[np.ndarray, float] | None] = {}  # event_id -> (embedding đã chuẩn hóa, điểm chất lượng)
CLUSTER_SIM = 0.5  # cosine tối thiểu để coi hai ảnh là cùng một người


def event_face(analyzer: FaceAnalyzer, event_id: str, evidence: dict) -> tuple[np.ndarray, float] | None:
    """Embedding khuôn mặt của một lượt (từ ảnh chụp tại chốt); None nếu ảnh không dùng được. Có nhớ kết quả."""
    if event_id in _FACE_CACHE:
        return _FACE_CACHE[event_id]
    data_dir = get_settings().data_dir
    crop = data_dir / evidence["face_crop"] if evidence.get("face_crop") else None
    frame = data_dir / evidence["frame"] if evidence.get("frame") else None
    result = None
    data = gate_face_image(frame if frame and frame.is_file() else None, crop) if crop and crop.is_file() else None
    img = decode_image(data) if data else None
    if img is not None:
        if max(img.shape[:2]) < 400:
            k = 400 / max(img.shape[:2])
            img = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
        face, report, issues = check_image(analyzer, img, GATE_THRESHOLDS, det_threshold=0.3, pick_center=True)
        if face is not None and not issues:
            analyzer.embed_faces(img, [face])
            emb = face.embedding.astype(np.float32)
            result = (emb / (np.linalg.norm(emb) + 1e-9), float(report.score))
    _FACE_CACHE[event_id] = result
    return result


def cluster_faces(items: list[tuple[str, np.ndarray, float]]) -> list[list[tuple[str, float]]]:
    """Nhóm (event_id, embedding, chất lượng) theo người: ảnh chất lượng cao xếp trước làm hạt giống, ảnh sau vào nhóm
    có tâm gần nhất nếu độ giống >= CLUSTER_SIM. Trả về danh sách nhóm [(event_id, chất lượng)] lớn nhất trước."""
    groups: list[dict] = []
    for eid, emb, q in sorted(items, key=lambda t: -t[2]):
        best, best_sim = None, CLUSTER_SIM
        for g in groups:
            sim = float(g["centroid"] @ emb)
            if sim >= best_sim:
                best, best_sim = g, sim
        if best is None:
            groups.append({"centroid": emb.copy(), "members": [(eid, q)], "sum": emb.copy()})
        else:
            best["members"].append((eid, q))
            best["sum"] += emb
            c = best["sum"]
            best["centroid"] = c / (np.linalg.norm(c) + 1e-9)
    groups.sort(key=lambda g: -len(g["members"]))
    return [g["members"] for g in groups]
