"""Trạng thái track, xác định hướng vào và liên kết người - phương tiện (mục 4.1, 4.2, 4.5).

Module thuần (numpy), không phụ thuộc model để dễ test.
"""

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import numpy as np

Box = np.ndarray  # x1, y1, x2, y2


def area(b: Box) -> float:
    return float(max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1]))


def intersection(a: Box, b: Box) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    return float(max(0.0, x2 - x1) * max(0.0, y2 - y1))


def iou(a: Box, b: Box) -> float:
    inter = intersection(a, b)
    union = area(a) + area(b) - inter
    return inter / union if union > 0 else 0.0


@dataclass
class FaceSample:
    ts: float
    quality: float
    embedding: np.ndarray
    face_box: Box
    person_box: Box
    frame_index: int
    face_crop: np.ndarray | None = None
    frame: np.ndarray | None = None


@dataclass
class TrackState:
    track_id: int
    first_ts: float
    first_wall: float
    last_ts: float = 0.0
    boxes: list[tuple[float, Box]] = field(default_factory=list)
    face_sizes: list[tuple[float, float]] = field(default_factory=list)
    samples: list[FaceSample] = field(default_factory=list)
    vehicle_votes: list[dict[str, Any]] = field(default_factory=list)
    helmet_votes: list[dict[str, Any]] = field(default_factory=list)
    approach_ts: float | None = None
    decided: bool = False
    label: str = ""

    def add_box(self, ts: float, box: Box) -> None:
        self.last_ts = ts
        self.boxes.append((ts, box))
        if len(self.boxes) > 300:
            del self.boxes[:100]

    def add_sample(self, sample: FaceSample, keep: int = 5) -> None:
        """Giữ `keep` mẫu mặt chất lượng tốt nhất (chỉ mẫu tốt nhất giữ lại ảnh để làm bằng chứng)."""
        self.samples.append(sample)
        self.samples.sort(key=lambda s: s.quality, reverse=True)
        for s in self.samples[1:]:
            s.frame = None
        del self.samples[keep:]


def size_ratio(values: list[float], k: int = 3) -> float:
    """Tỷ lệ (trung vị k giá trị cuối) / (trung vị k giá trị đầu)."""
    if len(values) < 2:
        return 1.0
    k = max(1, min(k, len(values) // 2))
    first = float(np.median(values[:k]))
    last = float(np.median(values[-k:]))
    return last / first if first > 0 else 1.0


def is_approaching(track: TrackState, approach_ratio: float, min_frames: int) -> bool:
    """Track tiến về camera khi kích thước khung người hoặc khuôn mặt tăng đủ ngưỡng."""
    if len(track.boxes) < min_frames:
        return False
    heights = [float(b[3] - b[1]) for _, b in track.boxes]
    ratio = size_ratio(heights)
    if len(track.face_sizes) >= max(3, min_frames // 2):
        ratio = max(ratio, size_ratio([s for _, s in track.face_sizes]))
    return ratio >= approach_ratio


def associate_vehicles(
    persons: dict[int, Box], vehicles: list[tuple[str, float, Box]], min_overlap: float = 0.3
) -> dict[int, dict[str, Any]]:
    """Ghép người với phương tiện trong một frame.

    Phương tiện thuộc về người khi phần thân dưới của người phủ đủ lớn lên phương tiện. Một xe khớp nhiều
    người (chở nhau, đi sát) hoặc một người khớp nhiều xe -> ambiguous.
    """
    links: dict[int, list[int]] = {pid: [] for pid in persons}
    owners: dict[int, list[int]] = {}
    for vi, (_, _, vbox) in enumerate(vehicles):
        va = area(vbox)
        if va <= 0:
            continue
        for pid, pbox in persons.items():
            h = pbox[3] - pbox[1]
            # Nửa dưới thân người, mở rộng xuống dưới vì xe thường nhô ra dưới khung người
            lower = np.array([pbox[0], pbox[1] + 0.4 * h, pbox[2], pbox[3] + 0.3 * h], dtype=np.float32)
            overlap = intersection(lower, vbox) / va
            cx = (vbox[0] + vbox[2]) / 2
            if overlap >= min_overlap and pbox[0] - 0.1 * h <= cx <= pbox[2] + 0.1 * h:
                links[pid].append(vi)
                owners.setdefault(vi, []).append(pid)
    out: dict[int, dict[str, Any]] = {}
    for pid, vis in links.items():
        if not vis:
            out[pid] = {"association": "none"}
            continue
        if len(vis) > 1 or any(len(owners[vi]) > 1 for vi in vis):
            cls, conf, _ = vehicles[vis[0]]
            out[pid] = {"association": "ambiguous", "class": cls, "confidence": conf}
            continue
        cls, conf, vbox = vehicles[vis[0]]
        out[pid] = {"association": "ok", "class": cls, "confidence": conf, "box": vbox.tolist()}
    return out


def aggregate_vehicle(votes: list[dict[str, Any]], min_votes: int = 2) -> dict[str, Any]:
    """Bỏ phiếu qua nhiều frame (mục 4.1)."""
    if not votes:
        return {"association": "none", "frames": 0}
    assoc = Counter(v["association"] for v in votes)
    n = len(votes)
    with_vehicle = assoc["ok"] + assoc["ambiguous"]
    if with_vehicle < min_votes or with_vehicle < 0.3 * n:
        return {"association": "none", "frames": n}
    if assoc["ambiguous"] > assoc["ok"]:
        cls = Counter(v.get("class") for v in votes if v["association"] == "ambiguous").most_common(1)[0][0]
        return {"association": "ambiguous", "class": cls, "frames": n}
    ok = [v for v in votes if v["association"] == "ok"]
    cls, cnt = Counter(v["class"] for v in ok).most_common(1)[0]
    conf = float(np.mean([v["confidence"] for v in ok if v["class"] == cls])) * (cnt / len(ok))
    out = {"association": "ok", "class": cls, "confidence": round(conf, 4), "frames": n, "votes": cnt}
    subtype = aggregate_subtype([v["subtype"] for v in ok if v["class"] == cls and v.get("subtype")])
    if subtype:
        out["subtype"] = subtype
    return out


def aggregate_subtype(votes: list[dict[str, Any]], min_votes: int = 2) -> dict[str, Any] | None:
    """Dáng xe (Cub 50cc / xe máy thường) qua nhiều frame: điểm mỗi nhãn = tổng độ tin cậy / số phiếu."""
    if len(votes) < min_votes:
        return None
    score: Counter = Counter()
    for v in votes:
        score[v["label"]] += v["confidence"]
    label, total = score.most_common(1)[0]
    return {"label": label, "confidence": round(total / len(votes), 4), "votes": len(votes)}


def aggregate_helmet(votes: list[dict[str, Any]], available: bool) -> dict[str, Any]:
    if not available:
        return {"status": "unknown", "reason": "model_not_available"}
    if not votes:
        return {"status": "unknown", "reason": "head_not_visible"}
    on = [v["confidence"] for v in votes if v["status"] == "on"]
    off = [v["confidence"] for v in votes if v["status"] == "off"]
    # Có mũ: đa số khung thấy mũ là đủ, khung lệch chỉ trừ nhẹ (mũ tối màu + khẩu trang hay bị nhận lệch vài khung).
    # Không mũ là kết luận vi phạm: giữ chặt, khung lệch trừ đầy đủ.
    if len(on) >= len(off) and on:
        frac = len(on) / len(votes)
        return {"status": "on", "confidence": round(float(np.mean(on)) * (0.5 + 0.5 * frac), 4), "votes": len(votes)}
    if off:
        return {
            "status": "off",
            "confidence": round(float(np.mean(off)) * len(off) / len(votes), 4),
            "votes": len(votes),
        }
    return {"status": "unknown", "reason": "low_confidence"}
