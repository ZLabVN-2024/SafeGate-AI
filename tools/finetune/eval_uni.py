"""Đánh giá model đồng phục trên các người của một video / một lượt (giống pipeline: 4 ảnh + lật, ngưỡng 0,85)."""
import glob, sys, numpy as np, cv2
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from labels import UNI
from ultralytics import YOLO
S = Path(__file__).parent
def judge(m, vid, k, r):
    fs = sorted(glob.glob(str(S / f"crops/{vid}/visit{k}/rider{r}/*.jpg")))
    fs = [fs[i] for i in np.linspace(0, len(fs) - 1, min(4, len(fs))).astype(int)]
    ims = [cv2.imread(f) for f in fs]; ims += [i[:, ::-1].copy() for i in ims]
    p = np.mean([x.probs.data.cpu().numpy() for x in m.predict(ims, imgsz=224, verbose=False)], axis=0)
    probs = {m.names[i]: float(v) for i, v in enumerate(p)}
    neg = probs["khong_dong_phuc"]; best = max((kk for kk in probs if kk != "khong_dong_phuc"), key=probs.get)
    status, conf = ("pass", 1 - neg) if 1 - neg >= neg else ("fail", neg)
    verdict = status if conf >= 0.85 else "unknown"
    return verdict, (best if status == "pass" else "khong_dong_phuc"), conf
if __name__ == "__main__":
    m = YOLO(sys.argv[1]); sel = sys.argv[2:]
    for (vid, k, r), lab in UNI.items():
        if not any(s == vid or s == f"{vid}:{k}" for s in sel): continue
        v, l, c = judge(m, vid, k, r); truth = "fail" if lab == "khong_dong_phuc" else "pass"
        print(f"{vid} lượt{k} người{r}: thật={lab:18s} → {l:18s} {c:.2f} kết luận={v:7s} {'OK' if v == truth else 'SAI'}")
