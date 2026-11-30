"""Kiểm tra "áo xanh thường phục" có bị nhận là áo đoàn không: tô 6 tông xanh lên áo thường phục của các người chỉ định
(video không có trong dữ liệu học), chấm như pipeline (4 ảnh + lật, ngưỡng 0,85). usage: eval_blue.py <model> <seg> <vid:visit:rider> ..."""
import glob, sys
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, str(Path(__file__).parent))
from recolor import BLUES, recolor, torso_masks
from ultralytics import YOLO
S = Path(__file__).parent
m, seg = YOLO(sys.argv[1]), YOLO(sys.argv[2])
bad = tot = 0
for spec in sys.argv[3:]:
    vid, k, r = spec.split(":")
    fs = sorted(glob.glob(str(S / f"crops/{vid}/visit{k}/rider{r}/*.jpg")))
    fs = [fs[i] for i in np.linspace(0, len(fs) - 1, min(4, len(fs))).astype(int)]
    ims = [cv2.imread(f) for f in fs]; masks = torso_masks(seg, ims)
    row = []
    for t in range(len(BLUES)):
        x = [recolor(i, t, mm) for i, mm in zip(ims, masks) if mm is not None]; x = [i for i in x if i is not None]
        if not x: continue
        x += [i[:, ::-1].copy() for i in x]
        p = np.mean([q.probs.data.cpu().numpy() for q in m.predict(x, imgsz=224, verbose=False)], axis=0)
        pr = {m.names[i]: float(v) for i, v in enumerate(p)}
        is_doan = pr["ao_doan"] >= max(v for kk, v in pr.items() if kk != "ao_doan") and 1 - pr["khong_dong_phuc"] >= 0.85
        tot += 1; bad += is_doan
        row.append(f"{'ĐOÀN' if is_doan else 'ok'}({pr['ao_doan']:.2f})")
    print(spec, " ".join(row))
print(f"áo xanh thường phục bị nhận là áo đoàn: {bad}/{tot}")
