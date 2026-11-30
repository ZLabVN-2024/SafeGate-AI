"""Chạy pipeline chốt trên video, lưu ảnh cắt xe / áo của từng lượt (dùng để gán nhãn và tinh chỉnh model).
usage: dump_crops.py <project> <video> <out_dir>"""
import os, sys
from pathlib import Path
project, video, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
os.environ["NO_RECORD"] = "1"
sys.argv = [sys.argv[0], str(project), str(video), str(out / "_run")]
sys.path.insert(0, str(project / "src"))
import cv2
from checkin.gateway import lane
_upd = lane.LaneConfig.update
def _update(self, *a):
    _upd(self, *a)
    self.max_vehicle_samples = self.max_uniform_samples = 60
lane.LaneConfig.update = _update
orig = lane.LanePipeline._finalize
def patched(self, v, ts):
    k = self.visits + 1
    d = out / f"visit{k}"
    for i, c in enumerate(v.vehicle_crops):
        (d / "vehicle").mkdir(parents=True, exist_ok=True); cv2.imwrite(str(d / "vehicle" / f"{i:02d}.jpg"), c)
    for j, r in enumerate(self._active_riders(v)):
        for i, c in enumerate(r.uniform_crops):
            (d / f"rider{j}").mkdir(parents=True, exist_ok=True); cv2.imwrite(str(d / f"rider{j}" / f"{i:02d}.jpg"), c)
    return orig(self, v, ts)
lane.LanePipeline._finalize = patched
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "run_lane_test.py")).read())
