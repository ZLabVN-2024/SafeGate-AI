"""Chế độ chốt (lane): mỗi camera đặt trên chốt bên phải làn, cao 1,5-1,8 m, phục vụ MỘT học sinh mỗi lượt.

Học sinh (đi xe hoặc đi bộ) dừng trước thanh chắn và quay mặt về camera. Luồng xử lý:

    idle -> present (có người trong vùng chốt) -> still (đứng yên đủ lâu) -> capture (chụp loạt, gom mặt/xe/mũ/
    đồng phục qua nhiều khung) -> [nhắc nhìn camera nếu chưa thấy mặt] -> decide (gửi event, thông báo)
    -> leaving (chờ học sinh đi khỏi rồi mới nhận lượt mới)

Camera nhìn ngang nên thấy xe theo phương ngang (hợp với bộ phân loại dáng xe học từ ảnh chụp ngang).
Hệ thống chỉ thông báo, không điều khiển thanh chắn.
"""

import logging
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import cv2
import numpy as np

from checkin.gateway.detectors import Detection, HelmetDetector, ObjectDetector, UniformClassifier
from checkin.gateway.gallery import Gallery
from checkin.gateway.pipeline import Decision, _crop
from checkin.gateway.source import Frame
from checkin.gateway.tracks import aggregate_helmet, aggregate_vehicle, intersection, iou
from checkin.vision.face import Face, FaceAnalyzer
from checkin.vision.quality import QualityThresholds, assess
from checkin.vision.vehicle_family import VehicleFamilyClassifier, resolve_type, vehicle_crop
from checkin.vision.vehicle_type import VehicleTypeClassifier

log = logging.getLogger(__name__)

IDLE, PRESENT, CAPTURE, LEAVING = "idle", "present", "capture", "leaving"


@dataclass
class LaneConfig:
    camera_id: str
    # Vùng chốt trong ảnh (tỉ lệ 0-1: x1, y1, x2, y2): tâm khung người phải nằm trong vùng này
    roi: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)
    min_person_frac: float = 0.3  # chiều cao người / chiều cao ảnh (bỏ người ở xa, ở làn khác)
    still_s: float = 0.4  # đứng yên bao lâu thì bắt đầu chụp
    moving_capture_s: float = 0.5  # có mặt bao lâu thì chụp luôn dù chưa dừng (đi bộ qua chốt không dừng)
    edge_frac: float = 0.01  # người / xe còn chạm mép trái-phải ảnh (đang đi vào khung) thì chưa chụp
    enter_wait_s: float = 2.5  # chờ vào hẳn khung tối đa bao lâu
    still_iou: float = 0.8  # IoU khung người giữa các frame để coi là đứng yên
    capture_s: float = 1.0  # thời gian chụp loạt
    face_wait_s: float = 4.0  # chờ thêm sau khi nhắc nhìn camera
    leave_s: float = 1.0  # vắng bao lâu thì coi là đã đi khỏi
    min_face_samples: int = 3
    min_face_px: float = 60
    min_sample_quality: float = 0.45
    face_det_threshold: float = 0.5
    max_uniform_samples: int = 4
    max_vehicle_samples: int = 4
    head_cut_frac: float = 0.02  # khung người bắt đầu trong 2% mép trên ảnh: coi như đầu bị cắt
    max_riders: int = 3  # xe chở nhiều người: tối đa bao nhiêu người mỗi lượt
    min_rider_frames: int = 3  # người ngồi cùng xe phải thấy ở ít nhất bấy nhiêu khung
    match_threshold: float = 0.45
    match_margin: float = 0.05
    top_k: int = 5
    dedup_window_s: float = 30
    jpeg_quality: int = 90

    def update(self, policy: dict[str, Any], camera_config: dict[str, Any]) -> None:
        self.match_threshold = float(policy.get("face_match_threshold", self.match_threshold))
        self.match_margin = float(policy.get("face_match_margin", self.match_margin))
        self.top_k = int(policy.get("face_top_k", self.top_k))
        self.dedup_window_s = float(policy.get("dedup_window_seconds", self.dedup_window_s))
        for key in (
            "min_person_frac",
            "still_s",
            "moving_capture_s",
            "edge_frac",
            "enter_wait_s",
            "still_iou",
            "capture_s",
            "face_wait_s",
            "leave_s",
            "min_face_samples",
            "min_face_px",
        ):
            if key in camera_config:
                setattr(self, key, type(getattr(self, key))(camera_config[key]))
        if "roi" in camera_config and len(camera_config["roi"]) == 4:
            self.roi = tuple(float(v) for v in camera_config["roi"])


@dataclass
class _Sample:
    ts: float
    quality: float
    embedding: np.ndarray
    face_box: np.ndarray
    person_box: np.ndarray
    index: int
    face_crop: np.ndarray | None = None
    frame: np.ndarray | None = None


@dataclass(eq=False)  # so sánh theo đối tượng (trường numpy không so được bằng ==)
class _Rider:
    """Một người trong lượt: học sinh chính (người lớn nhất ở chốt) hoặc người ngồi cùng xe."""

    box: np.ndarray
    samples: list[_Sample] = field(default_factory=list)
    helmet_votes: list[dict[str, Any]] = field(default_factory=list)
    uniform_crops: list[np.ndarray] = field(default_factory=list)
    frames: int = 0
    track_id: int | None = None  # mã ByteTrack


@dataclass
class _Visit:
    """Một lượt check-in tại chốt (một xe, có thể chở nhiều người, hoặc một người đi bộ)."""

    first_ts: float
    first_wall: float
    box: np.ndarray
    history: deque = field(default_factory=lambda: deque(maxlen=60))  # (ts, box) của học sinh chính
    capture_ts: float | None = None
    prompted_ts: float | None = None
    riders: list[_Rider] = field(default_factory=list)
    vehicle_votes: list[dict[str, Any]] = field(default_factory=list)
    vehicle_crops: list[np.ndarray] = field(default_factory=list)
    cub_crops: list[np.ndarray] = field(default_factory=list)
    stopped: bool = True  # False: bắt đầu chụp khi học sinh vẫn đang di chuyển (không dừng ở chốt)
    last_frame: np.ndarray | None = None
    last_index: int = 0
    vehicle_box: np.ndarray | None = None


def associate_lane_vehicle(
    subject: np.ndarray, vehicles: list[tuple[str, float, np.ndarray]], min_overlap: float = 0.25
) -> dict[str, Any]:
    """Xe của học sinh đang đứng ở chốt (camera nhìn ngang).

    Nhìn ngang thì xe rộng hơn người nhiều, tâm xe có thể nằm ngoài khung người, nên đo theo phần thân dưới của
    người: xe nào phủ phần thân dưới nhiều nhất (>= min_overlap) là xe của người đó. Chỉ có một học sinh mỗi lượt
    nên không cần xét "mơ hồ" như chế độ quét dòng người; xe dựng xa (không chạm người) bị bỏ qua.
    """
    x1, y1, x2, y2 = subject
    h = y2 - y1
    lower = np.array([x1, y1 + 0.45 * h, x2, y2 + 0.15 * h], dtype=np.float32)
    la = float((lower[2] - lower[0]) * (lower[3] - lower[1]))
    best, best_ov = None, 0.0
    for cls, conf, vbox in vehicles:
        ov = intersection(lower, vbox) / la if la > 0 else 0.0
        if ov >= min_overlap and ov > best_ov:
            best, best_ov = (cls, conf, vbox), ov
    if best is None:
        return {"association": "none"}
    cls, conf, vbox = best
    return {"association": "ok", "class": cls, "confidence": conf, "box": vbox.tolist(), "overlap": round(best_ov, 3)}


class LanePipeline:
    """Cùng giao diện với Pipeline (process / flush / stats / gallery) để dùng chung gateway."""

    def __init__(
        self,
        cfg: LaneConfig,
        detector: ObjectDetector,
        faces: FaceAnalyzer,
        gallery: Gallery,
        helmet: HelmetDetector | None = None,
        uniform: UniformClassifier | None = None,
        on_decision: Callable[[Decision], None] | None = None,
        clock: Callable[[Frame], datetime] | None = None,
        vehicle_type: VehicleTypeClassifier | None = None,
        on_prompt: Callable[[str], None] | None = None,
        vehicle_family: VehicleFamilyClassifier | None = None,
    ):
        self.cfg = cfg
        self.detector = detector
        self.faces = faces
        self.gallery = gallery
        self.helmet = helmet or HelmetDetector(None)
        self.uniform = uniform or UniformClassifier()
        self.vehicle_type = vehicle_type or VehicleTypeClassifier(None)
        self.vehicle_family = vehicle_family or VehicleFamilyClassifier(None)
        self.on_decision = on_decision
        self.on_prompt = on_prompt
        self.clock = clock or (lambda f: datetime.fromtimestamp(f.wall).astimezone())
        self.session = uuid.uuid4().hex[:6]
        self.state = IDLE
        self.visit: _Visit | None = None
        self.leave_boxes: list[np.ndarray] = []
        self.leave_ids: set[int] = set()
        self.absent_since: float | None = None
        self.visits = 0
        self.label = ""  # kết quả lượt gần nhất (hiển thị)
        self.recent_known: dict[int, float] = {}
        self.tracks: dict = {}  # tương thích _draw của chế độ cũ
        self.last_dets: list[Detection] = []
        self.stats = {"frames": 0, "events": 0, "dedup_skipped": 0, "no_face_events": 0, "infer_ms": 0.0}
        self.model_version = f"{faces.model_version}+{detector.version}"
        self._infer_ms: deque[float] = deque(maxlen=100)

    def warmup(self, shape: tuple[int, int] = (720, 1280)) -> None:
        dummy = np.zeros((*shape, 3), dtype=np.uint8)
        self.detector.track(dummy)
        self.detector.reset()
        self.faces.detect(dummy)
        self.faces.recognizer.embed([np.zeros((112, 112, 3), np.uint8)])

    # ------------------------------------------------------------------ frame

    def _subject(self, dets: list[Detection], shape: tuple[int, ...]) -> Detection | None:
        """Người lớn nhất trong vùng chốt, đủ gần camera."""
        H, W = shape[:2]
        rx1, ry1, rx2, ry2 = self.cfg.roi
        best, best_area = None, 0.0
        for d in dets:
            if d.cls != "person":
                continue
            x1, y1, x2, y2 = d.box
            cx, cy = (x1 + x2) / 2 / W, (y1 + y2) / 2 / H
            if not (rx1 <= cx <= rx2 and ry1 <= cy <= ry2) or (y2 - y1) < self.cfg.min_person_frac * H:
                continue
            a = float((x2 - x1) * (y2 - y1))
            if a > best_area:
                best, best_area = d, a
        return best

    def _still_here(self, dets: list[Detection], subject: Detection | None) -> bool:
        """Người của lượt vừa xong còn ở chốt không. Có mã theo dõi (ByteTrack) thì dựa vào mã: học sinh kế tiếp
        dừng đúng chỗ đó có mã mới; không có mã thì so vị trí."""
        if self.leave_ids:
            return any(d.cls == "person" and d.track_id in self.leave_ids for d in dets)
        return subject is not None and max((iou(subject.box, b) for b in self.leave_boxes), default=0.0) >= 0.3

    def process(self, frame: Frame) -> list[Decision]:
        t0 = time.perf_counter()
        img, ts = frame.image, frame.ts
        dets = self.detector.track(img)
        self.last_dets = dets
        sd = self._subject(dets, img.shape)
        subject = sd.box if sd is not None else None
        out: list[Decision] = []

        if self.state == LEAVING:
            if self._still_here(dets, sd):
                self.absent_since = None
            else:
                self.absent_since = self.absent_since if self.absent_since is not None else ts
                if ts - self.absent_since >= self.cfg.leave_s:
                    self.state, self.leave_ids, self.leave_boxes, self.absent_since = IDLE, set(), [], None

        if self.state in (IDLE, PRESENT):
            if sd is None:
                self.state, self.visit = IDLE, None
            elif self.visit is None or not self._belongs(sd, self.visit):
                self.visit = _Visit(first_ts=ts, first_wall=frame.wall, box=subject)
                self.visit.history.append((ts, subject))
                self._track_people(self.visit, dets, sd, img.shape)
                self.state = PRESENT
            else:
                v = self.visit
                v.box = subject
                v.history.append((ts, subject))
                self._track_people(v, dets, sd, img.shape)  # biết ai ngồi cùng xe ngay từ trước khi chụp
                still = self._is_still(v, ts)
                waited = ts - v.first_ts
                ready = (still or waited >= self.cfg.moving_capture_s) and not self._entering(v, img.shape)
                if ready or waited >= self.cfg.enter_wait_s:
                    v.capture_ts, v.stopped = ts, still
                    self.state = CAPTURE

        if self.state == CAPTURE:
            v = self.visit
            if sd is not None and self._belongs(sd, v):
                v.box = subject
                self._collect(frame, dets, sd)
                out.extend(self._maybe_decide(v, ts))
            else:
                # Đi khỏi giữa chừng: đã chụp được gì (hoặc đã nhắc nhìn camera) thì vẫn ghi lượt, không thì bỏ
                if self._has_data(v):
                    out.extend(self._finalize(v, ts))
                self.state, self.visit = IDLE, None

        self.stats["frames"] += 1
        self._infer_ms.append((time.perf_counter() - t0) * 1000)
        self.stats["infer_ms"] = round(float(np.mean(self._infer_ms)), 2)
        return out

    def _entering(self, v: _Visit, shape) -> bool:
        """Học sinh / xe còn chạm mép trái hoặc phải ảnh: đang đi vào khung, ảnh chụp lúc này thiếu mất một phần."""
        W = shape[1]
        m = self.cfg.edge_frac * W
        boxes = [v.box, *(r.box for r in v.riders)] + ([v.vehicle_box] if v.vehicle_box is not None else [])
        return any(b[0] <= m or b[2] >= W - m for b in boxes)

    def flush(self, frame: Frame | None) -> list[Decision]:
        if self.state == CAPTURE and self.visit is not None and self._has_data(self.visit):
            out = self._finalize(self.visit, self.visit.history[-1][0] if self.visit.history else 0.0)
            self.state, self.visit = IDLE, None
            return out
        return []

    def reset_for_source(self) -> None:
        """Đặt lại trạng thái chỉ thuộc về nguồn video khi đổi/phát lại nguồn.

        Mốc thời gian của video file bắt đầu lại từ 0, vì vậy không thể dùng cache chống
        trùng hoặc mã theo dõi ByteTrack của lần phát trước. Không xóa ``stats`` để trạm
        vẫn báo thống kê lũy kế trong cùng tiến trình gateway.
        """
        self.session = uuid.uuid4().hex[:6]
        self.state = IDLE
        self.visit = None
        self.leave_boxes = []
        self.leave_ids = set()
        self.absent_since = None
        self.visits = 0
        self.label = ""
        self.recent_known.clear()
        self.tracks = {}
        self.last_dets = []
        self.detector.reset()

    @staticmethod
    def _belongs(d: Detection, v: _Visit) -> bool:
        """Người này thuộc lượt đang xét: cùng mã theo dõi với một người trên xe, hoặc trùng vị trí (khi mất mã /
        đổi mã giữa chừng)."""
        if d.track_id is not None and any(r.track_id == d.track_id for r in v.riders):
            return True
        return max(iou(d.box, b) for b in [v.box, *(r.box for r in v.riders)]) >= 0.3

    @staticmethod
    def _has_data(v: _Visit) -> bool:
        return bool(any(r.samples or r.uniform_crops for r in v.riders) or v.prompted_ts is not None)

    def _is_still(self, v: _Visit, ts: float) -> bool:
        if ts - v.first_ts < self.cfg.still_s:
            return False
        recent = [b for t, b in v.history if ts - t <= self.cfg.still_s]
        return len(recent) >= 2 and all(iou(b, v.box) >= self.cfg.still_iou for b in recent)

    def _active_riders(self, v: _Visit) -> list[_Rider]:
        """Người thấy nhiều khung nhất luôn được tính; người khác phải xuất hiện đủ số khung (bỏ người lướt qua)."""
        if not v.riders:
            return []
        top = max(v.riders, key=lambda r: r.frames)
        return [r for r in v.riders if r is top or r.frames >= self.cfg.min_rider_frames]

    def _track_people(self, v: _Visit, dets: list[Detection], sd: Detection, shape) -> tuple[dict, list[_Rider]]:
        """Ghép xe với học sinh lớn nhất, rồi cập nhật những người trên xe ở khung này."""
        vehicles = [(d.cls, d.conf, d.box) for d in dets if d.cls != "person"]
        vote = associate_lane_vehicle(sd.box, vehicles)
        if vote["association"] == "ok":
            v.vehicle_box = np.array(vote["box"], dtype=np.float32)
        return vote, self._update_riders(v, dets, sd, shape)

    def _update_riders(self, v: _Visit, dets: list[Detection], sd: Detection, shape) -> list[_Rider]:
        """Những người trên xe ở khung này: học sinh lớn nhất + người có thân dưới chồng lên cùng chiếc xe.

        Ghép với người đã có trong lượt theo mã theo dõi, không có thì theo IoU (không cố định ai là "người chính":
        khi xe đang chạy, người lớn nhất có thể đổi giữa người lái và người ngồi sau)."""
        cands = [sd]
        if v.vehicle_box is not None:
            min_h = self.cfg.min_person_frac * shape[0] * 0.6  # người ngồi sau có thể bị che một phần
            min_h = max(min_h, 0.55 * (sd.box[3] - sd.box[1]))
            vb = v.vehicle_box
            feet_min = vb[1] + 0.4 * (vb[3] - vb[1])
            for d in dets:
                if d.cls != "person" or d is sd or (d.box[3] - d.box[1]) < min_h:
                    continue
                # người đi đường phía sau (ở xa) có chân cao hơn hẳn; người ngồi cùng xe thì chân ở nửa dưới thân xe
                if d.box[3] < feet_min:
                    continue
                if any(iou(d.box, c.box) >= 0.5 for c in cands):  # trùng người đã có (khung chồng nhau)
                    continue
                if associate_lane_vehicle(d.box, [("v", 1.0, v.vehicle_box)])["association"] == "ok":
                    cands.append(d)
        seen: list[_Rider] = []
        for c in cands:
            free = [r for r in v.riders if all(r is not x for x in seen)]
            match = next((r for r in free if c.track_id is not None and r.track_id == c.track_id), None)
            if match is None:
                best = max(free, key=lambda r: iou(r.box, c.box), default=None)
                match = best if best is not None and iou(best.box, c.box) >= 0.3 else None
            if match is not None:
                match.box = c.box
                match.track_id = c.track_id if c.track_id is not None else match.track_id
                seen.append(match)
            elif len(v.riders) < self.cfg.max_riders:
                r = _Rider(c.box, track_id=c.track_id)
                v.riders.append(r)
                seen.append(r)
        return seen

    def _collect(self, frame: Frame, dets: list[Detection], sd: Detection) -> None:
        v, img = self.visit, frame.image
        subject = sd.box
        v.last_frame, v.last_index = img, frame.index
        # Xe: chỉ ghép với học sinh của lượt này (người ở làn khác không làm "mơ hồ" kết quả)
        vote, riders = self._track_people(v, dets, sd, img.shape)
        if vote["association"] == "ok":
            if self.vehicle_family.available and len(v.vehicle_crops) < self.cfg.max_vehicle_samples:
                c = vehicle_crop(img, subject, v.vehicle_box)
                if c is not None:
                    v.vehicle_crops.append(c.copy())
            # Dáng Cub: chỉ gom ảnh, phân loại một lần lúc kết luận (không phụ thuộc YOLO gọi là bicycle hay
            # motorcycle — YOLO hay gọi xe Cub chụp chính diện là bicycle)
            if self.vehicle_type.available and len(v.cub_crops) < self.cfg.max_vehicle_samples:
                c = self.vehicle_type.crop_box(img, v.vehicle_box)
                if c is not None:
                    v.cub_crops.append(c.copy())
        v.vehicle_votes.append(vote)
        if vote["association"] != "none" and self.helmet.available and riders:
            # Đầu chạm mép trên ảnh: vẫn nhận "có mũ" khi model chắc chắn, không nhận "không mũ" (thấy một phần đầu)
            cut = [r.box[1] <= self.cfg.head_cut_frac * img.shape[0] for r in riders]
            for r, h in zip(riders, self.helmet.check_many(img, [r.box for r in riders], cut), strict=True):
                if h:
                    r.helmet_votes.append(h)
        for r in riders:
            r.frames += 1
            if self.uniform.available and len(r.uniform_crops) < self.cfg.max_uniform_samples:
                c = self.uniform.crop(img, r.box)
                if c is not None:
                    r.uniform_crops.append(c.copy())
        self._collect_faces(frame, riders)

    def _collect_faces(self, frame: Frame, riders: list[_Rider]) -> None:
        img = frame.image
        # Gán mặt cho người: tâm mặt nằm trong 60% phía trên khung người; chồng nhau thì lấy khung nhỏ hơn
        assigned: dict[int, Face] = {}
        for f in self.faces.detect(img, self.cfg.face_det_threshold):
            cx, cy = (f.bbox[0] + f.bbox[2]) / 2, (f.bbox[1] + f.bbox[3]) / 2
            owner, owner_area = None, None
            for k, r in enumerate(riders):
                b = r.box
                if b[0] <= cx <= b[2] and b[1] <= cy <= b[1] + 0.6 * (b[3] - b[1]):
                    a = float((b[2] - b[0]) * (b[3] - b[1]))
                    if owner_area is None or a < owner_area:
                        owner, owner_area = k, a
            if owner is not None and (owner not in assigned or f.width > assigned[owner].width):
                assigned[owner] = f
        good: list[tuple[_Rider, Face, float]] = []
        for k, f in assigned.items():
            if min(f.width, f.height) < self.cfg.min_face_px:
                continue
            q = assess(img, f, QualityThresholds(min_face_px=self.cfg.min_face_px))
            if q.score >= self.cfg.min_sample_quality:
                good.append((riders[k], f, q.score))
        if not good:
            return
        self.faces.embed_faces(img, [f for _, f, _ in good])
        for r, f, q in good:
            keep = not r.samples or q > r.samples[0].quality
            r.samples.append(
                _Sample(
                    frame.ts,
                    q,
                    f.embedding,
                    f.bbox,
                    r.box.copy(),
                    frame.index,
                    _crop(img, f.bbox) if keep else None,
                    img.copy() if keep else None,
                )
            )
            r.samples.sort(key=lambda s: s.quality, reverse=True)
            for s in r.samples[1:]:
                s.frame = s.face_crop = None
            del r.samples[self.cfg.min_face_samples * 2 :]

    def _maybe_decide(self, v: _Visit, ts: float) -> list[Decision]:
        if ts - v.capture_ts < self.cfg.capture_s:
            return []
        if all(r.samples for r in self._active_riders(v)):
            return self._finalize(v, ts)
        if v.prompted_ts is None:
            v.prompted_ts = ts
            log.info("Chốt %s: chưa thấy rõ mặt, nhắc nhìn vào camera", self.cfg.camera_id)
            if self.on_prompt:
                self.on_prompt("look_at_camera")
            return []
        if ts - v.prompted_ts >= self.cfg.face_wait_s:
            return self._finalize(v, ts)
        return []

    # --------------------------------------------------------------- decision

    def _vehicle_observation(self, v: _Visit) -> dict[str, Any]:
        """Phương tiện của lượt (dùng chung cho mọi người trên xe)."""
        vehicle = aggregate_vehicle(v.vehicle_votes)
        family = self.vehicle_family.probs(v.vehicle_crops) if v.vehicle_crops else None
        is_moto = max(family, key=family.get) == "xe_may" if family else vehicle.get("class") == "motorcycle"
        if is_moto and vehicle.get("association") == "ok" and v.cub_crops:
            sub = self.vehicle_type.classify_crops(v.cub_crops)
            if sub:
                vehicle["subtype"] = sub
        vehicle["vehicle_type"] = resolve_type(vehicle, family)
        return vehicle

    def _finalize(self, v: _Visit, ts: float) -> list[Decision]:
        self.state, self.absent_since = LEAVING, None
        self.leave_boxes = [v.box.copy(), *(r.box.copy() for r in v.riders)]
        self.leave_ids = {r.track_id for r in v.riders if r.track_id is not None}
        self.visits += 1
        vehicle = self._vehicle_observation(v)
        riders = self._active_riders(v)
        out = []
        for k, r in enumerate(riders):
            d = self._finalize_rider(v, r, k, len(riders), vehicle, ts)
            if d is not None:
                out.append(d)
        return out

    def _finalize_rider(
        self, v: _Visit, r: _Rider, k: int, n: int, vehicle: dict[str, Any], ts: float
    ) -> Decision | None:
        cfg = self.cfg
        if r.samples:
            emb = np.mean([s.embedding for s in r.samples[:3]], axis=0)
            emb = emb / (np.linalg.norm(emb) + 1e-9)
            m = self.gallery.match(emb, cfg.match_threshold, cfg.match_margin, cfg.top_k)
            person_id, status, score, candidates = m.person_id, m.status, m.score, m.candidates
        else:
            person_id, status, score, candidates = None, "unknown", 0.0, []
            self.stats["no_face_events"] += 1

        if person_id is not None:
            last = self.recent_known.get(person_id)
            self.recent_known[person_id] = ts
            if last is not None and ts - last < cfg.dedup_window_s:
                self.stats["dedup_skipped"] += 1
                self.label = f"#{person_id} (trùng)"
                return None

        best = r.samples[0] if r.samples else None
        frame_img = best.frame if best is not None else v.last_frame
        observations: dict[str, Any] = {
            "vehicle": dict(vehicle),
            "uniform": self.uniform.check_crops(r.uniform_crops)
            if self.uniform.available
            else {"status": "unknown", "reason": "model_not_available"},
            "face_samples": len(r.samples),
            "face_quality": round(best.quality, 4) if best else None,
            "lane": {
                "prompted": v.prompted_ts is not None,
                "stopped": v.stopped,
                "visit": self.visits,
                "rider": k,
                "riders": n,
                "box": [round(float(x), 1) for x in r.box],
            },
        }
        if not r.samples:
            observations["face_reason"] = "face_not_visible"
        if vehicle["association"] != "none":
            observations["helmet"] = aggregate_helmet(r.helmet_votes, self.helmet.available)

        when = best.ts if best else ts
        occurred = self.clock(
            Frame(frame_img, best.index if best else v.last_index, when, v.first_wall + (when - v.first_ts))
        )
        meta = {
            "event_id": str(uuid.uuid4()),
            "camera_id": cfg.camera_id,
            "track_id": f"{self.session}-lane{self.visits}" + (f"-{k + 1}" if n > 1 else ""),
            "occurred_at": occurred.isoformat(),
            "person_id": person_id,
            "face_status": status,
            "face_confidence": round(score, 4),
            "candidates": candidates,
            "observations": observations,
            "model_version": self.model_version,
            "metrics": {
                "present_to_decision_s": round(ts - v.first_ts, 3),
                "capture_to_decision_s": round(ts - (v.capture_ts or ts), 3),
                "wall_latency_s": round(time.time() - v.first_wall, 3),
                "infer_ms_avg": self.stats["infer_ms"],
                "first_ts": round(v.first_ts, 3),
                "decision_ts": round(ts, 3),
            },
        }
        vis = frame_img.copy()
        x1, y1, x2, y2 = (best.person_box if best else r.box).astype(int)
        cv2.rectangle(vis, (x1, y1), (x2, y2), (0, 200, 0), 2)
        if best is not None:
            fx1, fy1, fx2, fy2 = best.face_box.astype(int)
            cv2.rectangle(vis, (fx1, fy1), (fx2, fy2), (0, 200, 255), 2)
        if v.vehicle_box is not None and vehicle.get("association") == "ok":
            bx = v.vehicle_box.astype(int)
            cv2.rectangle(vis, tuple(bx[:2]), tuple(bx[2:]), (255, 120, 0), 2)
        self.stats["events"] += 1
        self.label = f"#{person_id}" if person_id is not None else "unknown"
        d = Decision(self.visits * 10 + k, meta, best.face_crop if best else None, vis, [])
        if self.on_decision:
            self.on_decision(d)
        return d


class LaneAnnouncer:
    """Loa riêng của từng chốt: đọc kết quả do backend trả về (luật xe/mũ/đồng phục nằm ở backend).

    Không đọc tên đầy đủ hay nội dung vi phạm (mục 14): vi phạm chỉ đọc câu chung, chi tiết xem trên màn hình.
    """

    def __init__(
        self,
        say: Callable[[str], None] | None,
        policy: dict[str, Any],
        play: Callable[[list[str]], None] | None = None,
    ):
        self.say = say
        self.policy = policy
        self.play = play  # phát file âm thanh thu sẵn (checkin.audio.CuePlayer)
        # Gộp kết quả các người cùng một lượt xe: visit -> các event; visit -> chuỗi đã phát
        self._visit_events: dict[Any, list[dict[str, Any]]] = {}
        self._visit_played: dict[Any, list[str]] = {}
        self._visit_pending: set[Any] = set()
        self._visit_seen: dict[Any, float] = {}  # số lượt xe đếm lại từ 1 khi đổi nguồn video: quá 15 giây là lượt mới
        self._lock = threading.Lock()

    def _audio(self) -> bool:
        return self.play is not None and bool(self.policy.get("audio_enabled"))

    def message(self, key: str, **kw) -> str:
        from checkin.rules import DEFAULT_POLICY

        msgs = {**DEFAULT_POLICY["tts_messages"], **(self.policy.get("tts_messages") or {})}
        text = msgs.get(key, "")
        try:
            return text.format(**kw)
        except (KeyError, IndexError):
            return text

    def prompt(self, key: str) -> None:
        from checkin.audio import AUDIO_DIR

        if self._audio() and (AUDIO_DIR / f"{key}.wav").is_file():
            self.play([key])
            return
        self._say(self.message(key))

    def _audio_result(self, event: dict[str, Any], visit: Any) -> str:
        """Xe chở nhiều người: gom kết quả cả lượt xe trong MERGE_WINDOW_S rồi phát một lần (không đọc chồng).

        Người đến muộn sau khi đã phát: gom lại cả lượt, chỉ phát thêm khi kết luận thay đổi (VD: thêm lỗi).
        """
        from checkin.audio import MERGE_WINDOW_S

        if visit is None:
            visit = ((event.get("observations") or {}).get("lane") or {}).get("visit")
        if visit is None:
            self._play_names([event])
            return "âm thanh: phát ngay"
        with self._lock:
            now = time.monotonic()
            if now - self._visit_seen.get(visit, -1e9) > 15:
                self._visit_events.pop(visit, None)
                self._visit_played.pop(visit, None)
            self._visit_seen[visit] = now
            self._visit_events.setdefault(visit, []).append(event)
            if visit in self._visit_pending:
                return f"âm thanh: gộp vào lượt xe {visit}"
            self._visit_pending.add(visit)
            for old in list(self._visit_events)[:-20]:  # chỉ nhớ 20 lượt xe gần nhất
                self._visit_events.pop(old, None)
                self._visit_played.pop(old, None)
                self._visit_seen.pop(old, None)
        t = threading.Timer(MERGE_WINDOW_S, self._flush_visit, (visit,))
        t.daemon = True
        t.start()
        return f"âm thanh: chờ gộp lượt xe {visit}"

    def _flush_visit(self, visit: Any) -> None:
        from checkin.audio import cues_many

        with self._lock:
            self._visit_pending.discard(visit)
            evs = list(self._visit_events.get(visit) or [])
            names = cues_many(evs, detail=bool(self.policy.get("audio_violation_detail", True)))
            if self._visit_played.get(visit) == names:
                return
            self._visit_played[visit] = names
        log.info("Loa lượt xe %s (%d người): %s", visit, len(evs), ", ".join(names))
        self._safe_play(names)

    def _play_names(self, events: list[dict[str, Any]]) -> None:
        from checkin.audio import cues_many

        self._safe_play(cues_many(events, detail=bool(self.policy.get("audio_violation_detail", True))))

    def _safe_play(self, names: list[str]) -> None:
        try:
            self.play(names)
        except Exception:
            log.exception("Lỗi phát âm thanh")

    def result(self, event: dict[str, Any], visit: Any = None) -> str:
        from checkin.rules import is_exempt

        if self._audio():
            return self._audio_result(event, visit)
        person = event.get("person")
        if person is None:
            text = self.message("unknown")
        elif event.get("exempt") or is_exempt(person.get("person_type")):
            # Thầy cô / nhân viên: luôn hợp lệ, chỉ chào
            text = self.message("staff_welcome", short_name=person["full_name"].split()[-1])
        elif any(v.get("result") == "fail" for v in event.get("violations") or []):
            text = self.message("violation")
        else:
            text = self.message("welcome", short_name=person["full_name"].split()[-1])
        self._say(text)
        return text

    def _say(self, text: str) -> None:
        if text and self.say and self.policy.get("tts_enabled"):
            try:
                self.say(text)
            except Exception:
                log.exception("Lỗi phát loa")
