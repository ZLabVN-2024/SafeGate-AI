"""Chấm model nhóm xe theo lượt (trung bình xác suất các ảnh cắt của lượt). usage: eval_vf.py <model> <video> ..."""
import sys
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, str(Path(__file__).parent))
from labels import VEH
from ultralytics import YOLO
S = Path(__file__).parent
m = YOLO(sys.argv[1])
for vid in sys.argv[2:]:
    for vd in sorted((S / "crops" / vid).glob("visit*"), key=lambda p: int(p.name[5:])):
        k = int(vd.name[5:]); fs = sorted((vd / "vehicle").glob("*.jpg"))
        if not fs: continue
        p = np.mean([r.probs.data.cpu().numpy() for r in m.predict([cv2.imread(str(f)) for f in fs], imgsz=224, verbose=False)], 0)
        lab = m.names[int(p.argmax())]; truth = VEH.get(vid, {}).get(k)
        pr = " ".join(f"{m.names[i]}={v:.2f}" for i, v in enumerate(p))
        print(f"{vid} lượt{k}: thật={truth} → {lab} ({pr}) {'' if truth is None else 'OK' if lab == truth else 'SAI'}")
