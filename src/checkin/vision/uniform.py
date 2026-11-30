"""Phân loại đồng phục trên ảnh cắt người (mục 9).

Lớp: mỗi mẫu đồng phục của trường là một lớp (tên thư mục), cộng lớp khong_dong_phuc (ảnh người mặc thường phục).
Kết quả chỉ được kết luận khi đủ độ tin cậy (luật trong checkin.rules); ảnh ở cổng khác ảnh huấn luyện nên
mặc định luật đồng phục tắt cho tới khi kiểm tra trên camera thật.

Dữ liệu:
  --data       thư mục <mẫu đồng phục>/*.jpg, ảnh đã cắt quanh một người (vd. data/uniform_labels/crops)
  --negatives  thư mục ảnh cắt người mặc thường phục (tạo bằng `checkin crop-persons`)
"""

import json
import logging
import random
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

NEGATIVE = "khong_dong_phuc"
# Chỉ xét phần thân trên (đầu + áo): học sinh đứng ở hành lang hay ngồi trên xe ở chốt đều cho ảnh giống nhau.
# Model học trên ảnh cắt cả người thì nhận sai học sinh đang ngồi xe (nửa dưới là chân và yên xe).
TORSO_FRAC = 0.6
# Khung người chạm mép dưới ảnh (trong 3% chiều cao): người đứng sát camera, khung không còn tới chân
BOTTOM_EDGE_FRAC = 0.03
# Khung nửa người (đầu + vai + ngực) thấp hơn 2,4 lần bề ngang; người đứng cả người thường cao gấp 2,5-4 lần
UPPER_BODY_MAX_ASPECT = 2.4
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")


def imread(path: Path) -> np.ndarray | None:
    import cv2

    data = np.fromfile(str(path), np.uint8)  # đọc được đường dẫn tiếng Việt trên Windows
    return cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None


def imwrite(path: Path, img: np.ndarray, quality: int = 92) -> None:
    import cv2

    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])[1].tofile(str(path))


def crop_person(img: np.ndarray, box: np.ndarray, pad_x: float = 0.05, pad_y: float = 0.03) -> np.ndarray | None:
    """Cắt quanh khung người, nới lề giống lúc tạo dữ liệu huấn luyện."""
    x1, y1, x2, y2 = (float(v) for v in box[:4])
    w, h = x2 - x1, y2 - y1
    x1, x2 = int(max(0, x1 - pad_x * w)), int(min(img.shape[1], x2 + pad_x * w))
    y1, y2 = int(max(0, y1 - pad_y * h)), int(min(img.shape[0], y2 + pad_y * h))
    if x2 - x1 < 24 or y2 - y1 < 48:
        return None
    return img[y1:y2, x1:x2]


def _merge_parts(boxes: np.ndarray, confs: np.ndarray, contain: float = 0.6) -> np.ndarray:
    """YOLO có lúc trả nhiều box cho một người (cả người + nửa thân): box nằm phần lớn trong box khác thì gộp."""
    out: list[np.ndarray] = []
    for i in np.argsort(-confs):
        b = boxes[i].copy()
        for k, ob in enumerate(out):
            inter = max(0, min(b[2], ob[2]) - max(b[0], ob[0])) * max(0, min(b[3], ob[3]) - max(b[1], ob[1]))
            small = min((b[2] - b[0]) * (b[3] - b[1]), (ob[2] - ob[0]) * (ob[3] - ob[1]))
            if small > 0 and inter / small >= contain:
                out[k] = np.array([min(b[0], ob[0]), min(b[1], ob[1]), max(b[2], ob[2]), max(b[3], ob[3])])
                break
        else:
            out.append(b)
    return np.array(out)


def crop_persons(
    src: Path, out: Path, weights: Path | str, min_height: int = 160, min_frac: float = 0.25, max_per_image: int = 3
) -> int:
    """Cắt người đủ lớn, không bị che bởi người khác, từ mọi ảnh trong src (đệ quy) -> out/*.jpg."""
    from ultralytics import YOLO

    model = YOLO(str(weights))
    n = 0
    for f in sorted(p for p in src.rglob("*") if p.suffix.lower() in IMAGE_EXT):
        img = imread(f)
        if img is None:
            continue
        r = model.predict(img, imgsz=640, classes=[0], conf=0.5, verbose=False)[0]
        if r.boxes is None or len(r.boxes) == 0:
            continue
        boxes = sorted(_merge_parts(r.boxes.xyxy.cpu().numpy(), r.boxes.conf.cpu().numpy()), key=lambda b: b[1] - b[3])
        H = img.shape[0]
        kept = 0
        for i, b in enumerate(boxes):
            h = b[3] - b[1]
            if h < min_height or h < min_frac * H or kept >= max_per_image:
                continue
            # bỏ người bị người khác chồng lên: ảnh cắt sẽ lẫn quần áo của hai người
            area = (b[2] - b[0]) * h
            if any(
                max(0, min(b[2], o[2]) - max(b[0], o[0])) * max(0, min(b[3], o[3]) - max(b[1], o[1])) > 0.15 * area
                for j, o in enumerate(boxes)
                if j != i
            ):
                continue
            c = crop_person(img, b)
            if c is not None:
                imwrite(out / f"{f.stem}_{kept}.jpg", c)
                kept += 1
                n += 1
    return n


def _list_images(d: Path, recursive: bool = False) -> list[Path]:
    it = d.rglob("*") if recursive else d.iterdir()
    return sorted(p for p in it if p.is_file() and p.suffix.lower() in IMAGE_EXT)


def build_dataset(
    data: Path,
    negatives: Path,
    out: Path,
    val_frac: float = 0.0,
    seed: int = 0,
    top_frac: float = 1.0,
    extra: Path | None = None,
    extra_repeat: int = 1,
) -> dict:
    """Gom ảnh về out/{train,val}/<lớp>/ cho YOLO-cls. val_frac=0: toàn bộ vào train, val chỉ là bản sao nhỏ."""
    shutil.rmtree(out, ignore_errors=True)
    classes = {d.name: _list_images(d) for d in sorted(data.iterdir()) if d.is_dir() and d.name != NEGATIVE}
    classes = {k: v for k, v in classes.items() if v}
    if not classes:
        raise ValueError(f"Không có thư mục mẫu đồng phục nào trong {data}")
    classes[NEGATIVE] = _list_images(negatives, recursive=True)  # có thể chia thư mục con theo nguồn ảnh
    if not classes[NEGATIVE]:
        raise ValueError(f"Không có ảnh thường phục trong {negatives}")
    rng = random.Random(seed)
    counts = {}
    for label, files in classes.items():
        files = files[:]
        rng.shuffle(files)
        n_val = int(len(files) * val_frac) if val_frac else max(1, len(files) // 10)
        for f in files[n_val:] if val_frac else files:
            _copy(f, out / "train" / label, top_frac=top_frac)
        for f in files[:n_val]:
            _copy(f, out / "val" / label, top_frac=top_frac)
        counts[label] = len(files)
    # Ảnh chụp tại chốt (đã cắt sẵn như lúc chạy: không cắt lại), nhân bản vì ít hơn nhiều so với ảnh hành lang
    if extra is not None:
        for d in sorted(p for p in extra.iterdir() if p.is_dir()):
            files = _list_images(d)
            for rep in range(extra_repeat):
                for f in files:
                    _copy(f, out / "train" / d.name, name=f"gate{rep}_{f.stem}")
            counts[f"chot_{d.name}"] = len(files)
    return counts


def _copy(f: Path, dst: Path, max_side: int = 384, top_frac: float = 1.0, name: str | None = None) -> None:
    """Chép kèm thu nhỏ: model học ở 224 px, ảnh cắt gốc (~2000 px) làm chậm khâu đọc ảnh mỗi epoch.

    top_frac < 1: chỉ giữ phần trên của ảnh cắt người (thân trên)."""
    import cv2

    img = imread(f)
    if img is None:
        return
    if top_frac < 1:
        img = img[: max(1, int(img.shape[0] * top_frac))]
    s = max_side / max(img.shape[:2])
    if s < 1:
        img = cv2.resize(img, (round(img.shape[1] * s), round(img.shape[0] * s)), interpolation=cv2.INTER_AREA)
    imwrite(dst / ((name or f.stem) + ".jpg"), img)


def train(
    data: Path,
    negatives: Path,
    models_dir: Path,
    epochs: int = 30,
    imgsz: int = 224,
    base: str = "yolo11n-cls.pt",
    top_frac: float = TORSO_FRAC,
    extra: Path | None = None,
    extra_repeat: int = 5,
) -> dict:
    """Huấn luyện trên toàn bộ ảnh (val chỉ là bản sao để YOLO chạy được). Đánh giá độc lập phải chia theo học sinh."""
    import torch
    from ultralytics import YOLO

    models_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        ds = Path(tmp) / "ds"
        counts = build_dataset(data, negatives, ds, top_frac=top_frac, extra=extra, extra_repeat=extra_repeat)
        res = fit(
            ds,
            models_dir,
            epochs=epochs,
            imgsz=imgsz,
            base=base,
            device=0 if torch.cuda.is_available() else "cpu",
            YOLO=YOLO,
        )
        out = models_dir / "uniform_cls.pt"
        shutil.copy(Path(res.save_dir) / "weights" / "last.pt", out)
    meta = {
        "trained_at": datetime.now(UTC).isoformat(),
        "data": str(data),
        "negatives": str(negatives),
        "counts": counts,
        "uniform_labels": [k for k in counts if k != NEGATIVE],
        "negative_label": NEGATIVE,
        "top_frac": top_frac,
        "gate_data": str(extra) if extra else None,
        "gate_repeat": extra_repeat if extra else None,
        "note": "Học trên toàn bộ ảnh; độ chính xác phải đo riêng bằng cách chia theo học sinh.",
    }
    (models_dir / "uniform_cls.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"weights": str(out), **meta}


def fit(ds: Path, models_dir: Path, epochs: int, imgsz: int, base: str, device, YOLO, name: str = "uniform_cls"):
    base_path = models_dir / base
    return YOLO(str(base_path) if base_path.exists() else base).train(
        data=str(ds),
        epochs=epochs,
        imgsz=imgsz,
        batch=32,
        device=device,
        project=str((models_dir / "runs").resolve()),
        name=name,
        exist_ok=True,
        verbose=False,
        plots=False,
        workers=0,
        seed=0,
        degrees=5,
        scale=0.3,
        fliplr=0.5,
        hsv_h=0.01,  # giữ màu áo: chỉnh hue mạnh sẽ biến áo xanh Đoàn thành màu khác
        erasing=0.2,
    )


class UniformClassifier:
    """Bộ phân loại đồng phục. available=False khi chưa có weights: luôn trả unknown."""

    def __init__(self, weights: Path | str | None = None):
        self.available = False
        self.model = None
        if not weights or not Path(weights).exists():
            return
        from ultralytics import YOLO

        self.model = YOLO(str(weights))
        self.names = {int(k): v for k, v in self.model.names.items()}
        meta = Path(weights).with_suffix(".json")
        # model cũ (học trên cả người) không có top_frac -> 1.0
        self.top_frac = (
            float(json.loads(meta.read_text(encoding="utf-8")).get("top_frac", 1.0)) if meta.exists() else 1.0
        )
        self.available = True

    def crop(self, img: np.ndarray, person_box: np.ndarray) -> np.ndarray | None:
        """Ảnh cắt đưa vào model: phần thân trên của khung người (theo top_frac lúc huấn luyện).

        top_frac tính cho khung CẢ NGƯỜI (đầu tới chân). Người đứng sát camera thì khung đã bị mép dưới ảnh cắt,
        chỉ còn đầu + thân trên: cắt tiếp top_frac sẽ chỉ còn khuôn mặt, model không thấy áo và kết luận
        "không đồng phục". Khi đó dùng cả khung nhìn thấy (bản thân nó đã là phần thân trên).
        """
        b = np.asarray(person_box, dtype=np.float32).copy()
        h, w = b[3] - b[1], b[2] - b[0]
        # Chạm mép dưới VÀ có dáng nửa người (thấp, bè); người đứng cả người chạm mép dưới vẫn cao, hẹp (h/w >= 2,5)
        upper_body_only = b[3] >= img.shape[0] * (1.0 - BOTTOM_EDGE_FRAC) and w > 0 and h / w < UPPER_BODY_MAX_ASPECT
        if not upper_body_only:
            b[3] = b[1] + getattr(self, "top_frac", 1.0) * (b[3] - b[1])
        return crop_person(img, b)

    def probs(self, crop: np.ndarray) -> dict[str, float]:
        """Trung bình xác suất ảnh gốc và ảnh lật ngang."""
        res = self.model.predict([crop, crop[:, ::-1].copy()], imgsz=224, verbose=False)
        p = np.mean([r.probs.data.cpu().numpy() for r in res], axis=0)
        return {self.names[i]: float(v) for i, v in enumerate(p)}

    def check(self, img: np.ndarray | None, person_box: np.ndarray | None) -> dict:
        if not self.available:
            return {"status": "unknown", "reason": "model_not_available"}
        if img is None or person_box is None:
            return {"status": "unknown", "reason": "no_frame"}
        crop = self.crop(img, person_box)
        if crop is None:
            return {"status": "unknown", "reason": "person_too_small"}
        return self.check_crops([crop])

    def check_crops(self, crops: list[np.ndarray]) -> dict:
        """Gộp nhiều ảnh cắt của cùng một người (chụp loạt ở chốt): trung bình xác suất."""
        if not self.available:
            return {"status": "unknown", "reason": "model_not_available"}
        crops = [c for c in crops if c is not None and c.size]
        if not crops:
            return {"status": "unknown", "reason": "person_too_small"}
        ps = [self.probs(c) for c in crops]
        p = {k: float(np.mean([x[k] for x in ps])) for k in ps[0]}
        neg = p.get(NEGATIVE, 0.0)
        uniform_label, _ = max(((k, v) for k, v in p.items() if k != NEGATIVE), key=lambda kv: kv[1])
        # Mặc một trong các mẫu đồng phục: cộng dồn xác suất các mẫu (mẫu nào cũng hợp lệ)
        total_uniform = 1.0 - neg
        out = {"samples": len(crops)}
        if total_uniform >= neg:
            return {"status": "pass", "label": uniform_label, "confidence": round(total_uniform, 4), **out}
        return {"status": "fail", "label": NEGATIVE, "confidence": round(neg, 4), "best_uniform": uniform_label, **out}
