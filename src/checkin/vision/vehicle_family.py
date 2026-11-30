"""Loại phương tiện ở chốt: đi bộ / xe đạp / xe điện / xe máy 50cc / xe máy thường.

Hai tầng:
  1. Nhóm xe (model này, ảnh cắt quanh người + xe): xe_dap / xe_dien / xe_may (xăng).
     Xe điện gộp xe đạp điện và xe máy điện (nhà trường không cần tách).
  2. Với xe máy xăng: dáng Cub = xe 50cc (quy ước nhà trường), còn lại là xe máy thường
     (checkin.vision.vehicle_type, model dáng xe học từ ảnh chụp ngang).
Đi bộ = không có xe nào gắn với học sinh (gateway).

Dữ liệu: thư mục <nhóm>/*.jpg, tạo bằng `checkin build-vehicle-crops` từ tập YOLO (Roboflow "YOLOv11").
"""

import json
import logging
import shutil
import tempfile
import zipfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from checkin.vision.uniform import IMAGE_EXT, imread, imwrite

log = logging.getLogger(__name__)

FAMILIES = ("xe_dap", "xe_dien", "xe_may")
WALKING, BICYCLE, ELECTRIC, MOTO_50, MOTO_STD, MOTO = (
    "di_bo",
    "xe_dap",
    "xe_dien",
    "xe_may_50cc",
    "xe_may_thuong",
    "xe_may",
)
UNKNOWN = "chua_ro"


def parse_mapping(text: str) -> dict[str, str]:
    """'nguoi_di_xe_dien=xe_dien,E-bike=xe_dien' -> dict (tên lớp trong data.yaml -> nhóm xe)."""
    out = {}
    for part in text.split(","):
        k, _, v = part.partition("=")
        if k.strip() and v.strip():
            if v.strip() not in FAMILIES:
                raise ValueError(f"Nhóm xe phải là một trong {FAMILIES}: {v}")
            out[k.strip()] = v.strip()
    return out


def _yolo_box(parts: list[str]) -> tuple[int, float, float, float, float] | None:
    """Dòng nhãn YOLO: khung (cls cx cy w h) hoặc đa giác (cls x1 y1 x2 y2 ...) -> khung bao."""
    if len(parts) < 5:
        return None
    cls = int(parts[0])
    if len(parts) == 5:
        cx, cy, w, h = (float(v) for v in parts[1:])
        return cls, cx, cy, w, h
    xs, ys = [float(v) for v in parts[1::2]], [float(v) for v in parts[2::2]]
    return cls, (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(xs) - min(xs), max(ys) - min(ys)


def build_crops(src: Path, mapping: dict[str, str], out: Path, min_height: int = 80, max_side: int = 320) -> Counter:
    """Cắt các khung có lớp nằm trong mapping từ một tập YOLO (thư mục hoặc zip; có data.yaml) -> out/<nhóm>/.

    Bỏ khung nhỏ (< min_height px: xe ở xa, ở chốt luôn thấy xe gần) và khung dị dạng.
    """
    import yaml

    counts: Counter = Counter()
    with tempfile.TemporaryDirectory() as tmp:
        root = src
        if src.suffix.lower() == ".zip":
            root = Path(tmp)
            with zipfile.ZipFile(src) as z:
                for name in z.namelist():
                    if not (root / name).resolve().is_relative_to(root.resolve()):
                        raise ValueError(f"Đường dẫn không an toàn trong zip: {name}")
                z.extractall(root)
        yamls = list(root.rglob("data.yaml"))
        if not yamls:
            raise ValueError(f"Không thấy data.yaml trong {src}")
        base = yamls[0].parent
        names = yaml.safe_load(yamls[0].read_text(encoding="utf-8"))["names"]
        names = names if isinstance(names, list) else [names[k] for k in sorted(names)]
        tag = src.stem.split(".")[0][:12]
        for lab in sorted(base.glob("*/labels/*.txt")):
            img_path = next(
                (
                    lab.parent.parent / "images" / (lab.stem + e)
                    for e in IMAGE_EXT
                    if (lab.parent.parent / "images" / (lab.stem + e)).exists()
                ),
                None,
            )
            if img_path is None:
                continue
            img = None
            for k, line in enumerate(lab.read_text().splitlines()):
                box = _yolo_box(line.split())
                if box is None or box[0] >= len(names) or names[box[0]] not in mapping:
                    continue
                if img is None:
                    img = imread(img_path)
                    if img is None:
                        break
                H, W = img.shape[:2]
                _, cx, cy, w, h = box
                x1, y1, x2, y2 = (
                    int((cx - w / 2) * W),
                    int((cy - h / 2) * H),
                    int((cx + w / 2) * W),
                    int((cy + h / 2) * H),
                )
                bw, bh = x2 - x1, y2 - y1
                if bh < min_height or bw < min_height / 2 or not 0.25 <= bw / bh <= 3.0:
                    continue
                crop = img[max(0, y1) : y2, max(0, x1) : x2]
                if crop.size == 0:
                    continue
                s = max_side / max(crop.shape[:2])
                if s < 1:
                    import cv2

                    crop = cv2.resize(
                        crop, (round(crop.shape[1] * s), round(crop.shape[0] * s)), interpolation=cv2.INTER_AREA
                    )
                fam = mapping[names[box[0]]]
                imwrite(out / fam / f"{tag}_{lab.parent.parent.name}_{lab.stem[:60]}_{k}.jpg", crop)
                counts[fam] += 1
    return counts


def train(
    data: Path,
    models_dir: Path,
    epochs: int = 20,
    imgsz: int = 224,
    base: str = "yolo11n-cls.pt",
    extra: Path | None = None,
    extra_repeat: int = 5,
) -> dict:
    """Học trên toàn bộ ảnh trong data/<nhóm>/ (val chỉ là bản sao 10% để YOLO chạy được).

    extra: ảnh chụp tại chốt đã gán nhãn (<nhóm>/*.jpg, ảnh cắt người + xe như lúc chạy), nhân bản extra_repeat lần
    vì ít hơn nhiều so với ảnh công khai."""
    import torch
    from ultralytics import YOLO

    from checkin.vision.uniform import _copy, fit

    counts = {}
    with tempfile.TemporaryDirectory() as tmp:
        ds = Path(tmp) / "ds"
        for fam in FAMILIES:
            files = (
                sorted(p for p in (data / fam).rglob("*") if p.suffix.lower() in IMAGE_EXT)
                if (data / fam).is_dir()
                else []
            )
            if not files:
                raise ValueError(f"Thiếu ảnh nhóm {fam} trong {data}")
            counts[fam] = len(files)
            for f in files:
                _copy(f, ds / "train" / fam)
            for f in files[::10]:
                _copy(f, ds / "val" / fam)
            gate = sorted(p for p in (extra / fam).glob("*") if p.suffix.lower() in IMAGE_EXT) if extra else []
            for rep in range(extra_repeat if gate else 0):
                for f in gate:
                    _copy(f, ds / "train" / fam, name=f"gate{rep}_{f.stem}")
            if gate:
                counts[f"chot_{fam}"] = len(gate)
        res = fit(
            ds,
            models_dir,
            epochs=epochs,
            imgsz=imgsz,
            base=base,
            device=0 if torch.cuda.is_available() else "cpu",
            YOLO=YOLO,
            name="vehicle_family_cls",
        )
        out = models_dir / "vehicle_family_cls.pt"
        shutil.copy(Path(res.save_dir) / "weights" / "last.pt", out)
    meta = {
        "trained_at": datetime.now(UTC).isoformat(),
        "data": str(data),
        "counts": counts,
        "gate_data": str(extra) if extra else None,
        "note": "Học trên toàn bộ ảnh; đo độc lập bằng ảnh chụp tại trường.",
    }
    (models_dir / "vehicle_family_cls.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {"weights": str(out), **meta}


def vehicle_crop(img: np.ndarray, person_box, vehicle_box, pad: float = 0.03) -> np.ndarray | None:
    """Ảnh cắt bao cả người lẫn xe (giống khung "người đi xe" của dữ liệu huấn luyện)."""
    x1, y1 = min(person_box[0], vehicle_box[0]), min(person_box[1], vehicle_box[1])
    x2, y2 = max(person_box[2], vehicle_box[2]), max(person_box[3], vehicle_box[3])
    w, h = x2 - x1, y2 - y1
    x1, x2 = int(max(0, x1 - pad * w)), int(min(img.shape[1], x2 + pad * w))
    y1, y2 = int(max(0, y1 - pad * h)), int(min(img.shape[0], y2 + pad * h))
    if x2 - x1 < 32 or y2 - y1 < 32:
        return None
    return img[y1:y2, x1:x2]


class VehicleFamilyClassifier:
    """Nhóm xe từ ảnh cắt người + xe. available=False khi chưa có weights."""

    def __init__(self, weights: Path | str | None = None):
        self.available = False
        self.model = None
        if not weights or not Path(weights).exists():
            return
        from ultralytics import YOLO

        self.model = YOLO(str(weights))
        self.names = {int(k): v for k, v in self.model.names.items()}
        self.available = True

    def probs(self, crops: list[np.ndarray]) -> dict[str, float]:
        """Trung bình xác suất qua nhiều ảnh (chụp loạt), mỗi ảnh kèm bản lật ngang."""
        batch = [c for crop in crops for c in (crop, crop[:, ::-1].copy())]
        res = self.model.predict(batch, imgsz=224, verbose=False)
        p = np.mean([r.probs.data.cpu().numpy() for r in res], axis=0)
        return {self.names[i]: round(float(v), 4) for i, v in enumerate(p)}


MOTO_MIN_CONFIDENCE = 0.85


def resolve_type(
    vehicle: dict, family_probs: dict[str, float] | None, min_confidence: float = 0.6, bicycle_vote_frac: float = 0.6
) -> dict:
    """Gộp kết quả: không gắn xe -> đi bộ; nhóm xe từ model (hoặc lớp YOLO nếu chưa có model); xe máy xăng ->
    dáng Cub = 50cc / còn lại = xe máy thường."""
    if vehicle.get("association") == "none":
        return {"label": WALKING, "confidence": None, "source": "association"}
    if vehicle.get("association") != "ok":
        return {"label": UNKNOWN, "confidence": None, "reason": "association_ambiguous"}
    # Camera nhìn ngang: YOLO chỉ gọi "bicycle" với xe đạp thật (xe đạp điện, xe máy điện đều ra "motorcycle"), còn
    # model nhóm xe hay kéo xe đạp có người sang "xe điện" -> YOLO gọi xe đạp ở đa số khung thì tin YOLO.
    # (YOLO hay gọi xe Cub chụp CHÍNH DIỆN là bicycle; camera ở chốt đặt ngang nên không có góc đó.)
    frames, votes = vehicle.get("frames") or 0, vehicle.get("votes") or 0
    if vehicle.get("class") == "bicycle" and frames and votes / frames >= bicycle_vote_frac:
        return {
            "label": BICYCLE,
            "confidence": vehicle.get("confidence"),
            "source": "family_model",
            "override": "yolo_bicycle",
            **({"probs": family_probs} if family_probs else {}),
        }
    if family_probs:
        family = max(family_probs, key=family_probs.get)
        conf = family_probs[family]
        source = "family_model"
    else:  # chưa có model nhóm xe: chỉ biết xe đạp / xe máy theo YOLO (xe điện sẽ ra xe máy)
        family = {"bicycle": BICYCLE, "motorcycle": MOTO}.get(vehicle.get("class"), UNKNOWN)
        conf = vehicle.get("confidence")
        source = "yolo"
    out = {"label": family, "confidence": conf, "source": source}
    if family_probs:
        out["probs"] = family_probs
    if conf is not None and conf < min_confidence:
        return {**out, "label": UNKNOWN, "reason": "low_confidence", "best": family}
    # Xe máy xăng = vi phạm: chỉ kết luận khi đủ chắc, chưa đủ thì để "cần xem lại" (tránh bắt lỗi oan xe điện)
    if family == MOTO and conf is not None and conf < MOTO_MIN_CONFIDENCE:
        return {**out, "label": UNKNOWN, "reason": "moto_low_confidence", "best": family}
    if family == MOTO:
        sub = vehicle.get("subtype") or {}
        if sub.get("label") == "cub_50cc":
            out.update(label=MOTO_50, subtype_confidence=sub.get("confidence"))
        elif sub.get("label") == "xe_thuong":
            out.update(label=MOTO_STD, subtype_confidence=sub.get("confidence"))
    return out
