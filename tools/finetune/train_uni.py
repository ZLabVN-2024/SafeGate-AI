"""Tinh chỉnh model đồng phục (thêm lớp ao_the_duc). usage: train_uni.py <out.pt> [excl ...]
excl: 'video' (bỏ cả video) hoặc 'video:visit' (bỏ một lượt)."""
import os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from labels import UNI
import cv2
P = Path(__file__).resolve().parents[2]
S = Path(__file__).parent
out = Path(sys.argv[1]); excl = set(sys.argv[2:])
TOP = 0.6
REPEAT = {"ao_the_duc": 8, "khong_dong_phuc": 4, "ao_doan": 2, "dong_phuc_mua_dong": 2}
def put(img, d, name):
    d.mkdir(parents=True, exist_ok=True)
    s = 320 / max(img.shape[:2])
    if s < 1: img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(d / name), img)
with tempfile.TemporaryDirectory() as tmp:
    ds = Path(tmp); n = {}
    srcs = [("ao_doan", "ao_doan"), ("dong_phuc_mua_dong", "dong_phuc_mua_dong"), ("khong_dong_phuc", "khong_dong_phuc"),
            ("khong_dong_phuc", "coco_neg")]
    for lab, folder in srcs:   # ảnh hành lang / Penn-Fudan / COCO: cắt thân trên
        for f in sorted((S / "ucrops" / folder).glob("*.jpg")):
            img = cv2.imread(str(f)); img = img[: max(1, int(img.shape[0] * TOP))]
            put(img, ds / "train" / lab, f.name); n[lab] = n.get(lab, 0) + 1
    for (vid, k, r), lab in UNI.items():   # ảnh chốt: đã cắt sẵn như lúc chạy
        if vid in excl or f"{vid}:{k}" in excl: continue
        for f in sorted((S / "crops" / vid / f"visit{k}" / f"rider{r}").glob("*.jpg")):
            img = cv2.imread(str(f))
            for rep in range(REPEAT[lab]):
                put(img, ds / "train" / lab, f"{vid}_{k}_{r}_{f.stem}_{rep}.jpg"); n[lab] = n.get(lab, 0) + 1
    # Áo xanh na ná áo đoàn (build_blue.py): thường phục tô xanh -> khong_dong_phuc, áo đoàn tô lại -> ao_doan
    for lab in (() if os.environ.get("NO_BLUE") else ("khong_dong_phuc", "ao_doan")):  # NO_BLUE=1: công thức cũ để so sánh
        for f in sorted((S / "ublue" / lab).glob("*.jpg")):
            vid, k = f.name.split("_")[0], f.name.split("_")[1]
            if vid in excl or f"{vid}:{k}" in excl: continue
            put(cv2.imread(str(f)), ds / "train" / lab, "blue_" + f.name); n[lab] = n.get(lab, 0) + 1
    for lab in n:
        (ds / "val" / lab).mkdir(parents=True, exist_ok=True)
        for f in list((ds / "train" / lab).glob("*.jpg"))[:5]: shutil.copy(f, ds / "val" / lab / f.name)
    print("counts", n, "excl", excl)
    from train_gpu import fit_gpu
    base = P / "models" / "backup" / "uniform_cls_2026-10-25.pt"
    r = fit_gpu(ds, base, out, epochs=20, lr=1e-3)
    # Đào ảnh khó: ảnh thường phục mà model vừa học vẫn cho là đồng phục (>= 0,2) -> học lặp lại 4 lần, học lại từ đầu
    from ultralytics import YOLO
    import numpy as np
    m = YOLO(str(out)); neg_i = [k for k, v in m.names.items() if v == "khong_dong_phuc"][0]
    negs = sorted((ds / "train" / "khong_dong_phuc").glob("*.jpg"))
    hard = []
    for b in range(0, len(negs), 64):
        batch = [cv2.imread(str(f)) for f in negs[b:b + 64]]
        for f, res in zip(negs[b:b + 64], m.predict(batch, imgsz=224, verbose=False)):
            if 1 - float(res.probs.data[neg_i]) >= 0.2:
                hard.append(f)
    del m
    for f in hard:
        for rep in range(4):
            shutil.copy(f, ds / "train" / "khong_dong_phuc" / f"hard{rep}_{f.name}")
    print("ảnh khó", len(hard))
    r = fit_gpu(ds, base, out, epochs=20, lr=1e-3)
    print("saved", out, r["names"])
