"""Tinh chỉnh model nhóm xe bằng ảnh cắt tại chốt. usage: train_vf.py <out.pt> [exclude_video ...]"""
import shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from labels import VEH
import cv2, numpy as np
P = Path(__file__).resolve().parents[2]
S = Path(__file__).parent
out, excl = Path(sys.argv[1]), set(sys.argv[2:])
REPEAT = {"xe_dien": 3, "xe_dap": 3, "xe_may": 4}  # cân bằng lớp
import os
FREEZE = os.environ.get("VF_FREEZE", "0") == "1"  # mở khóa toàn bộ để học được dáng xe số/xe ga mới từ ảnh web
LR = float(os.environ.get("VF_LR", "5e-4")); EPOCHS = int(os.environ.get("VF_EPOCHS", "15"))
IMNET_MAX = 0  # ảnh ImageNet "motor scooter": nhiều Vespa cổ -> không dùng
RETRO = ("Vespa", "Piaggio", "Honda_Scoopy", "Yamaha_Fino")
UNDERBONE = ("Honda_Wave", "Honda_Future", "Honda_Dream", "Honda_Super_Cub", "Honda_Cub", "Yamaha_Jupiter", "Honda_Blade",
             "Honda_Supra", "Honda_Revo", "Yamaha_Crypton")
SCHOOL = {"xe_dien": [13, 15, 18, 19, 20, 21, 22, 23], "xe_dap": [14], "xe_may": [3, 5, 6, 7, 11, 12]}
with tempfile.TemporaryDirectory() as tmp:
    ds = Path(tmp)
    n = {}
    for vid, visits in VEH.items():
        if vid in excl: continue
        for k, lab in visits.items():
            for f in sorted((S / "crops" / vid / f"visit{k}" / "vehicle").glob("*.jpg")):
                for r in range(REPEAT[lab]):
                    d = ds / "train" / lab; d.mkdir(parents=True, exist_ok=True)
                    shutil.copy(f, d / f"{vid}_{k}_{f.stem}_{r}.jpg"); n[lab] = n.get(lab, 0) + 1
    school = sorted((P / "data" / "ẢNH XE").iterdir())
    for lab, idx in SCHOOL.items():
        for i in idx:
            img = cv2.imdecode(np.fromfile(str(school[i]), np.uint8), 1)
            s = 384 / max(img.shape[:2]); img = cv2.resize(img, None, fx=s, fy=s)
            d = ds / "train" / lab; d.mkdir(parents=True, exist_ok=True)
            for r in range(2):
                cv2.imwrite(str(d / f"school{i}_{r}.jpg"), img); n[lab] = n.get(lab, 0) + 1
    # Ảnh xe máy xăng từ web (build_webveh.py: ImageNet "motor scooter", Wikimedia theo dòng xe Vision/Lead/SH/Wave/...)
    web = sorted((S / "webveh" / "xe_may").glob("*.jpg")) if os.environ.get("VF_WEB", "1") == "1" else []
    imnet = [f for f in web if f.name.startswith("motor_scooter")]
    wiki = [f for f in web if not f.name.startswith("motor_scooter")]
    # bỏ xe dáng Vespa / xe cổ: ở trường đa số xe dáng này là xe điện -> dạy sai "dáng Vespa = xe xăng"
    wiki = [f for f in wiki if not f.name.startswith(RETRO)]
    picks = (imnet[:: max(1, len(imnet) // IMNET_MAX)] if IMNET_MAX else []) + wiki
    for f in picks:
        rep = 2 if f.name.startswith(UNDERBONE) else 1  # xe số (Wave, Dream, Cub...) ít ảnh hơn xe ga
        for r in range(rep):
            d = ds / "train" / "xe_may"; d.mkdir(parents=True, exist_ok=True)
            shutil.copy(f, d / f"web{r}_{f.name}"); n["xe_may"] = n.get("xe_may", 0) + 1
    for lab in ("xe_dap", "xe_dien", "xe_may"):
        (ds / "val" / lab).mkdir(parents=True, exist_ok=True)
        for f in list((ds / "train" / lab).glob("*.jpg"))[:5]: shutil.copy(f, ds / "val" / lab / f.name)
    print("train counts", n, "excluded", excl)
    from train_gpu import fit_gpu
    r = fit_gpu(ds, P / "models" / "backup" / "vehicle_family_cls_2026-10-23.pt", out, epochs=EPOCHS, lr=LR,
                freeze_backbone=FREEZE)
    print("saved", out, r["names"])
