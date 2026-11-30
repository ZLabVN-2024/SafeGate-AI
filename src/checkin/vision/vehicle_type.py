"""Phân loại dáng xe máy: kiểu Cub 50cc hay xe máy thường (Wave, xe ga...).

Kết quả chỉ để ĐỐI CHIẾU với xe đã đăng ký (luật trong checkin.rules), không dùng một mình để kết luận vi phạm:
xe 50cc và bản 110cc cùng dòng trông gần như giống hệt nhau từ phía trước.

Dữ liệu huấn luyện: thư mục hoặc file zip dạng Roboflow "Folder Structure" (<split>/<lớp>/*.jpg).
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

log = logging.getLogger(__name__)

CUB = "cub_50cc"
STANDARD = "xe_thuong"
# Quy ước gán nhãn của nhà trường: Dream / Super Cub = xe 50cc; Wave, PCX = xe máy thường
DEFAULT_MAPPING = {
    "dream super cub": CUB,
    "super cub": CUB,
    "cub": CUB,
    "wave 110i": STANDARD,
    "wave 125i": STANDARD,
    "wave": STANDARD,
    "pcx": STANDARD,
}


def parse_mapping(text: str | None) -> dict[str, str]:
    """'dream super cub=cub_50cc,wave 110i=xe_thuong' -> dict (tên thư mục viết thường)."""
    if not text:
        return dict(DEFAULT_MAPPING)
    out = {}
    for part in text.split(","):
        k, _, v = part.partition("=")
        if k.strip() and v.strip():
            out[k.strip().lower()] = v.strip()
    return out


def _safe_extract(zip_path: Path, dest: Path) -> None:
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            target = (dest / info.filename).resolve()
            if not target.is_relative_to(dest.resolve()):
                raise ValueError(f"Đường dẫn không an toàn trong zip: {info.filename}")
        z.extractall(dest)


def prepare_dataset(src: Path, mapping: dict[str, str], out: Path) -> dict[str, Counter]:
    """Gom ảnh về out/{train,val}/<nhãn>/; valid + test của Roboflow gộp thành val.

    Thư mục mang nhiều nhãn (vd. 'dream super cub pcx') hoặc không có trong mapping bị bỏ qua.
    """
    shutil.rmtree(out, ignore_errors=True)
    counts: dict[str, Counter] = {"train": Counter(), "val": Counter(), "skipped": Counter()}
    for split_dir in sorted(p for p in src.iterdir() if p.is_dir()):
        split = "train" if split_dir.name.lower() == "train" else "val"
        for cls_dir in sorted(p for p in split_dir.iterdir() if p.is_dir()):
            label = mapping.get(cls_dir.name.lower())
            files = [f for f in cls_dir.iterdir() if f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")]
            if label is None:
                counts["skipped"][cls_dir.name] += len(files)
                continue
            dst = out / split / label
            dst.mkdir(parents=True, exist_ok=True)
            for f in files:
                shutil.copy(f, dst / f"{cls_dir.name.replace(' ', '_')}__{f.name}")
            counts[split][label] += len(files)
    if not counts["train"] or not counts["val"]:
        raise ValueError("Không tìm thấy ảnh train/valid theo mapping; kiểm tra cấu trúc <split>/<lớp>/*.jpg")
    return counts


def train(
    data: Path,
    models_dir: Path,
    mapping: dict[str, str] | None = None,
    epochs: int = 40,
    imgsz: int = 224,
    base: str = "yolo11n-cls.pt",
    use_all: bool = True,
) -> dict:
    """Huấn luyện YOLO-cls. use_all=True: model cuối học trên toàn bộ ảnh (train + valid + test);
    độ chính xác in ra khi đó chỉ là kiểm tra trên dữ liệu đã học, không phải đánh giá độc lập."""
    import torch
    from ultralytics import YOLO

    mapping = mapping or dict(DEFAULT_MAPPING)
    models_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        src = data
        if data.suffix.lower() == ".zip":
            src = tmp / "raw"
            src.mkdir()
            _safe_extract(data, src)
        ds = tmp / "ds"
        counts = prepare_dataset(src, mapping, ds)
        if use_all:
            for label_dir in (ds / "val").iterdir():
                dst = ds / "train" / label_dir.name
                dst.mkdir(parents=True, exist_ok=True)
                for f in label_dir.iterdir():
                    shutil.copy(f, dst / f"val__{f.name}")
        base_path = models_dir / base
        res = YOLO(str(base_path) if base_path.exists() else base).train(
            data=str(ds),
            epochs=epochs,
            imgsz=imgsz,
            batch=32,
            device=0 if torch.cuda.is_available() else "cpu",
            project=str((models_dir / "runs").resolve()),
            name="vehicle_cls",
            exist_ok=True,
            verbose=False,
            plots=False,
            workers=0,
            seed=0,
            degrees=10,
            scale=0.4,
        )
        weights = Path(res.save_dir) / "weights" / "last.pt"
        out = models_dir / "vehicle_cls.pt"
        shutil.copy(weights, out)
        clf = VehicleTypeClassifier(out)
        per_class = {}
        for label_dir in sorted((ds / "val").iterdir()):
            files = list(label_dir.iterdir())
            ok = sum(1 for f in files if clf.classify_path(f)[0] == label_dir.name)
            per_class[label_dir.name] = {"correct": ok, "total": len(files)}
    meta = {
        "trained_at": datetime.now(UTC).isoformat(),
        "data": str(data),
        "mapping": mapping,
        "counts": {k: dict(v) for k, v in counts.items()},
        "use_all": use_all,
        "check_on_val": per_class,
        "note": "use_all=True: val cũng nằm trong dữ liệu học, con số chỉ để kiểm tra model chạy được."
        if use_all
        else "val tách riêng (theo cách chia của Roboflow).",
    }
    (models_dir / "vehicle_cls.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"weights": str(out), **meta}


class VehicleTypeClassifier:
    """Bộ phân loại dáng xe máy. available=False khi chưa có weights (khi đó luật dáng xe không áp dụng)."""

    def __init__(self, weights: Path | str | None):
        self.available = False
        self.model = None
        if not weights or not Path(weights).exists():
            return
        from ultralytics import YOLO

        self.model = YOLO(str(weights))
        self.names = {int(k): v for k, v in self.model.names.items()}
        self.available = True

    def classify(self, img: np.ndarray) -> tuple[str, float]:
        r = self.model.predict(img, imgsz=224, verbose=False)[0]
        i = int(r.probs.top1)
        return self.names[i], float(r.probs.top1conf)

    def classify_path(self, path: Path) -> tuple[str, float]:
        import cv2

        return self.classify(cv2.imread(str(path)))

    @staticmethod
    def crop_box(frame: np.ndarray, box: np.ndarray, pad: float = 0.08) -> np.ndarray | None:
        x1, y1, x2, y2 = box
        w, h = x2 - x1, y2 - y1
        x1, y1 = int(max(0, x1 - pad * w)), int(max(0, y1 - pad * h))
        x2, y2 = int(min(frame.shape[1], x2 + pad * w)), int(min(frame.shape[0], y2 + pad * h))
        if x2 - x1 < 32 or y2 - y1 < 32:
            return None
        return frame[y1:y2, x1:x2]

    def classify_box(self, frame: np.ndarray, box: np.ndarray, pad: float = 0.08) -> dict | None:
        crop = self.crop_box(frame, box, pad)
        if crop is None:
            return None
        label, conf = self.classify(crop)
        return {"label": label, "confidence": round(conf, 4)}

    def classify_crops(self, crops: list[np.ndarray]) -> dict | None:
        """Một lần cho cả lượt ở chốt: trung bình xác suất các ảnh chụp loạt (kèm lật ngang)."""
        crops = [c for c in crops if c is not None and c.size]
        if not crops:
            return None
        batch = [x for c in crops for x in (c, c[:, ::-1].copy())]
        p = np.mean([r.probs.data.cpu().numpy() for r in self.model.predict(batch, imgsz=224, verbose=False)], axis=0)
        i = int(np.argmax(p))
        return {"label": self.names[i], "confidence": round(float(p[i]), 4), "votes": len(crops)}
