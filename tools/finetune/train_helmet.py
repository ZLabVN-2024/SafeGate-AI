"""Tinh chỉnh model mũ bảo hiểm (YOLO detect) bằng ảnh tại chốt + ảnh trường. usage: train_helmet.py <out.pt> [excl ...]"""
import shutil, sys, tempfile
from pathlib import Path
S = Path(__file__).resolve().parent
P = Path(__file__).resolve().parents[2]
out, excl = Path(sys.argv[1]), set(sys.argv[2:])
REPEAT = {"extra": 1}
with tempfile.TemporaryDirectory() as tmp:
    ds = Path(tmp); n = 0
    for d in sorted((S / "helm").iterdir()):
        if d.name in excl or not (d / "images").exists(): continue
        rep = REPEAT.get(d.name, 2)
        for f in sorted((d / "images").glob("*.jpg")):
            for r in range(rep):
                for sub in ("train",):
                    (ds / "images" / sub).mkdir(parents=True, exist_ok=True); (ds / "labels" / sub).mkdir(parents=True, exist_ok=True)
                    shutil.copy(f, ds / "images" / sub / f"{f.stem}_{r}.jpg")
                    shutil.copy(d / "labels" / f"{f.stem}.txt", ds / "labels" / sub / f"{f.stem}_{r}.txt")
            n += 1
    (ds / "images" / "val").mkdir(parents=True); (ds / "labels" / "val").mkdir(parents=True)
    for f in sorted((ds / "images" / "train").glob("*_0.jpg"))[::8]:
        shutil.copy(f, ds / "images" / "val" / f.name); shutil.copy(ds / "labels" / "train" / f"{f.stem}.txt", ds / "labels" / "val" / f"{f.stem}.txt")
    (ds / "data.yaml").write_text(f"path: {ds}\ntrain: images/train\nval: images/val\nnames:\n  0: helmet\n  1: no_helmet\n")
    print("ảnh gốc", n, "excl", excl, flush=True)
    from ultralytics import YOLO
    base = P / "models" / "backup" / "helmet_2026-10-orig.pt"
    m = YOLO(str(base))
    res = m.train(data=str(ds / "data.yaml"), epochs=30, imgsz=640, batch=16, device=0, workers=2, cache="ram",
                  freeze=10, optimizer="AdamW", lr0=0.0005, lrf=0.2, warmup_epochs=1, mosaic=0.5, mixup=0.0,
                  hsv_h=0.01, hsv_s=0.4, hsv_v=0.3, fliplr=0.5, scale=0.3, close_mosaic=5,
                  project=str(S / "runs"), name="helm", exist_ok=True, verbose=False, plots=False, seed=0)
    shutil.copy(Path(res.save_dir) / "weights" / "last.pt", out); print("saved", out)
