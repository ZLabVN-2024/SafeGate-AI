"""Sinh mẫu "áo xanh na ná áo đoàn" bằng cách đổi màu phần áo (mặt nạ người YOLO-seg) -> ublue/<lớp>/.
- Thường phục (áo phông, áo kẻ, áo thể dục, COCO, Penn-Fudan) tô xanh -> khong_dong_phuc
- Áo đoàn thật tô lại các tông xanh -> ao_doan (để model không học mẹo "ảnh bị tô = không phải áo đoàn")
Ảnh từ video chốt đặt tên <video>_... để loại khi đánh giá bỏ-một-video. usage: build_blue.py <yolo-seg.pt>"""
import random, shutil, sys
from pathlib import Path
import cv2
sys.path.insert(0, str(Path(__file__).parent))
from labels import UNI
from recolor import BLUES, recolor, torso_masks
from ultralytics import YOLO
S = Path(__file__).parent; OUT = S / "ublue"; TOP = 0.6
seg = YOLO(sys.argv[1]); random.seed(0)
shutil.rmtree(OUT, ignore_errors=True)
jobs = []  # (ảnh, nhãn đích, tên, số tông)
for (vid, k, r), lab in UNI.items():
    fs = sorted((S / "crops" / vid / f"visit{k}" / f"rider{r}").glob("*.jpg"))[::3]
    tgt = {"khong_dong_phuc": "khong_dong_phuc", "ao_the_duc": "khong_dong_phuc", "ao_doan": "ao_doan"}.get(lab)
    if tgt:
        jobs += [(f, tgt, f"{vid}_{k}_{r}_{f.stem}", 3, False) for f in fs]
for folder, tgt, n_tone in (("khong_dong_phuc", "khong_dong_phuc", 2), ("coco_neg", "khong_dong_phuc", 1), ("ao_doan", "ao_doan", 1)):
    jobs += [(f, tgt, f"web_{folder}_{f.stem}", n_tone, True) for f in sorted((S / "ucrops" / folder).glob("*.jpg"))]
n = {}
for i in range(0, len(jobs), 32):
    chunk = jobs[i:i + 32]
    imgs = []
    for f, *_ , top in chunk:
        im = cv2.imread(str(f))
        imgs.append(im[: max(1, int(im.shape[0] * TOP))] if top else im)
    for (f, tgt, name, n_tone, _), im, m in zip(chunk, imgs, torso_masks(seg, imgs)):
        if m is None or m.mean() < 255 * 0.12:  # áo quá nhỏ trong ảnh -> bỏ
            continue
        tones = [0, 1, 2, 4] if tgt == "ao_doan" else list(range(len(BLUES)))  # áo đoàn thật chỉ các tông xanh dương
        if tgt == "khong_dong_phuc" and random.random() < 0.6:  # luôn có cả tông xanh than tối
            n_tone_ = max(1, n_tone - 1); picks = random.sample(tones[:6], n_tone_) + [random.choice(tones[6:])]
        else:
            picks = random.sample(tones, n_tone)
        for k in picks:
            r = recolor(im, k, m)
            if r is None: continue
            d = OUT / tgt; d.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(d / f"{name}_b{k}.jpg"), r); n[tgt] = n.get(tgt, 0) + 1
print(n)
