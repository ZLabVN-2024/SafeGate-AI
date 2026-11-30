"""Tạo dữ liệu YOLO mũ bảo hiểm từ video tại chốt: mỗi khung chụp loạt -> ảnh cắt vùng đầu các người trên xe,
nhãn từng đầu theo HELM (labels.py). usage: build_helmet.py <project> <video_key> <video> <out_dir>"""
import os, sys
from pathlib import Path
P, key, video, out = Path(sys.argv[1]), sys.argv[2], sys.argv[3], Path(sys.argv[4])
sys.path.insert(0, str(P / "src")); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["NO_RECORD"] = "1"
import cv2
from labels import HELM
from checkin.gateway import detectors, lane
cur = {"visit": 0, "n": 0}
_collect = lane.LanePipeline._collect
def collect(self, frame, dets, sd):
    cur["visit"] = self.visits + 1
    return _collect(self, frame, dets, sd)
lane.LanePipeline._collect = collect
orig = detectors.HelmetDetector.check_many
def spy(self, img, boxes, head_cut, on_min=0.5):
    res = orig(self, img, boxes, head_cut, on_min)
    lab = HELM.get(key, {}).get(cur["visit"])
    if lab is None or not boxes:
        return res
    H, W = img.shape[:2]
    r = self.model.predict(img, imgsz=640, conf=0.05, verbose=False)[0]
    cand = [b for b in r.boxes.xyxy.cpu().numpy()]
    heads = []
    if any(pb[1] <= 0.02 * H for pb in boxes):   # đầu có người bị cắt ở mép trên: bỏ cả khung (nhãn dễ sai)
        return res
    for pb in boxes:
        x1, y1, x2, y2 = pb; w, h = x2 - x1, y2 - y1
        best = None
        for b in cand:
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            bw = b[2] - b[0]
            bh = b[3] - b[1]
            if (x1 - 0.05 * w <= cx <= x2 + 0.05 * w and y1 - 0.1 * h <= cy <= y1 + 0.3 * h and 0.15 * w <= bw <= 0.9 * w
                    and b[1] <= y1 + 0.08 * h and bh <= 1.5 * bw):
                d = abs(cx - (x1 + x2) / 2) / w + abs(cy - y1) / h
                if best is None or d < best[0]:
                    best = (d, b)
        if best is not None and not any((abs(best[1] - hb) < 5).all() for hb in heads):
            heads.append(best[1])
    if not heads:
        return res
    xs1 = min(b[0] for b in boxes); xs2 = max(b[2] for b in boxes)
    ys2 = max(b[1] + 0.55 * (b[3] - b[1]) for b in boxes)
    pad = 0.08 * (xs2 - xs1)
    cx1, cy1, cx2, cy2 = int(max(0, xs1 - pad)), 0, int(min(W, xs2 + pad)), int(min(H, ys2))
    crop = img[cy1:cy2, cx1:cx2]
    ch, cw = crop.shape[:2]
    cls = 0 if lab == "on" else 1
    name = f"{key}_v{cur['visit']}_{cur['n']:04d}"; cur["n"] += 1
    (out / "images").mkdir(parents=True, exist_ok=True); (out / "labels").mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out / "images" / f"{name}.jpg"), crop)
    with open(out / "labels" / f"{name}.txt", "w") as f:
        for b in heads:
            bx1, by1, bx2, by2 = max(b[0], cx1) - cx1, max(b[1], cy1) - cy1, min(b[2], cx2) - cx1, min(b[3], cy2) - cy1
            f.write(f"{cls} {(bx1 + bx2) / 2 / cw:.5f} {(by1 + by2) / 2 / ch:.5f} {(bx2 - bx1) / cw:.5f} {(by2 - by1) / ch:.5f}\n")
    return res
detectors.HelmetDetector.check_many = spy
lane.LaneConfig_update = lane.LaneConfig.update
def upd(self, *a):
    lane.LaneConfig_update(self, *a); self.capture_s = 2.5   # chụp lâu hơn để có nhiều khung hơn
lane.LaneConfig.update = upd
sys.argv = [sys.argv[0], str(P), video, str(out / "_run")]
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "run_lane_test.py")).read())
