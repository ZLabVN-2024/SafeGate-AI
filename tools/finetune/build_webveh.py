"""Ảnh xe từ web -> ảnh cắt giống lúc chạy ở chốt (khung bao người + xe, YOLO11m).
usage: build_webveh.py <lớp> <out_dir> <thư mục ảnh> [...]
Mỗi ảnh lấy chiếc xe máy lớn nhất; có người ngồi trên xe thì ghép khung người (như vehicle_crop ở chốt)."""
import sys
from pathlib import Path
import cv2, numpy as np
from ultralytics import YOLO
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "src"))
from checkin.vision.vehicle_family import vehicle_crop
lab, out, srcs = sys.argv[1], Path(sys.argv[2]) / sys.argv[1], [Path(s) for s in sys.argv[3:]]
out.mkdir(parents=True, exist_ok=True)
det = YOLO(str(P / "models" / "yolo11m.pt"))
files = [f for s in srcs for f in sorted(s.rglob("*")) if f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")]
VEH = 3 if lab != "xe_dap" else 1  # COCO: 3 motorcycle, 1 bicycle
kept = skipped = 0
for i in range(0, len(files), 16):
    batch = []
    for f in files[i:i + 16]:
        img = cv2.imdecode(np.fromfile(str(f), np.uint8), cv2.IMREAD_COLOR)
        if img is not None: batch.append((f, img))
    if not batch: continue
    for (f, img), r in zip(batch, det.predict([b[1] for b in batch], imgsz=640, conf=0.35, verbose=False)):
        b = r.boxes; cls = b.cls.cpu().numpy().astype(int); xy = b.xyxy.cpu().numpy()
        vs = [x for x, c in zip(xy, cls) if c == VEH]
        if not vs: skipped += 1; continue
        v = max(vs, key=lambda x: (x[2] - x[0]) * (x[3] - x[1]))
        if min(v[2] - v[0], v[3] - v[1]) < 80: skipped += 1; continue
        # người ngồi trên xe: tâm ngang nằm trong xe, chân chạm nửa trên-dưới của xe
        riders = [p for p, c in zip(xy, cls) if c == 0 and v[0] <= (p[0] + p[2]) / 2 <= v[2] and v[1] <= p[3] <= v[3] + 0.1 * (v[3] - v[1])]
        pb = max(riders, key=lambda p: (p[2] - p[0]) * (p[3] - p[1])) if riders else v
        c = vehicle_crop(img, pb, v)
        if c is None: skipped += 1; continue
        s = 384 / max(c.shape[:2])
        if s < 1: c = cv2.resize(c, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        tag = f.parent.name
        cv2.imwrite(str(out / f"{tag}_{f.stem}{'_r' if riders else ''}.jpg"), c); kept += 1
print(lab, "kept", kept, "skipped", skipped)
