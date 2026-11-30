"""Pipeline xử lý tại edge (mục 3): detect + tracking -> hướng vào -> chọn frame -> nhận diện/xe/mũ/đồng phục
-> chống trùng -> bằng chứng -> event."""

import logging
import time
import uuid
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from checkin.gateway.client import OutgoingEvent
from checkin.gateway.detectors import Detection, HelmetDetector, ObjectDetector, UniformClassifier
from checkin.gateway.gallery import Gallery
from checkin.gateway.source import Frame
from checkin.gateway.tracks import (
    FaceSample,
    TrackState,
    aggregate_helmet,
    aggregate_vehicle,
    associate_vehicles,
    is_approaching,
)
from checkin.vision.face import Face, FaceAnalyzer
from checkin.vision.quality import QualityThresholds, assess
from checkin.vision.vehicle_type import VehicleTypeClassifier

log = logging.getLogger(__name__)


@dataclass
class PipelineConfig:
    camera_id: str
    # Hướng vào (cấu hình camera)
    approach_ratio: float = 1.3
    approach_min_frames: int = 5
    require_approach: bool = True
    # Gom frame
    min_face_samples: int = 3
    max_wait_s: float = 2.5
    lost_timeout_s: float = 1.0
    min_face_px: float = 40
    min_sample_quality: float = 0.45
    face_det_threshold: float = 0.5
    # Nhận diện + chống trùng (policy)
    match_threshold: float = 0.45
    match_margin: float = 0.05
    top_k: int = 5
    dedup_window_s: float = 10
    unknown_dedup_similarity: float = 0.5
    # Bằng chứng
    clip_enabled: bool = False
    clip_pre_s: float = 1.0
    clip_max_s: float = 8.0
    jpeg_quality: int = 90

    def update(self, policy: dict[str, Any], camera_config: dict[str, Any]) -> None:
        self.match_threshold = float(policy.get("face_match_threshold", self.match_threshold))
        self.match_margin = float(policy.get("face_match_margin", self.match_margin))
        self.top_k = int(policy.get("face_top_k", self.top_k))
        self.dedup_window_s = float(policy.get("dedup_window_seconds", self.dedup_window_s))
        self.unknown_dedup_similarity = float(policy.get("unknown_dedup_similarity", self.unknown_dedup_similarity))
        self.clip_enabled = bool(policy.get("evidence_clip_enabled", self.clip_enabled))
        for key in (
            "approach_ratio",
            "approach_min_frames",
            "require_approach",
            "min_face_samples",
            "max_wait_s",
            "lost_timeout_s",
            "min_face_px",
        ):
            if key in camera_config:
                setattr(self, key, type(getattr(self, key))(camera_config[key]))


@dataclass
class Decision:
    track_id: int
    meta: dict[str, Any]
    face_crop: np.ndarray | None
    frame: np.ndarray | None
    clip_frames: list[tuple[float, bytes]]


def _crop(img: np.ndarray, box: np.ndarray, pad: float = 0.25) -> np.ndarray:
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    x1, y1 = int(max(0, x1 - pad * w)), int(max(0, y1 - pad * h))
    x2, y2 = int(min(img.shape[1], x2 + pad * w)), int(min(img.shape[0], y2 + pad * h))
    return img[y1:y2, x1:x2].copy()


class Pipeline:
    def __init__(
        self,
        cfg: PipelineConfig,
        detector: ObjectDetector,
        faces: FaceAnalyzer,
        gallery: Gallery,
        helmet: HelmetDetector | None = None,
        uniform: UniformClassifier | None = None,
        on_decision: Callable[[Decision], None] | None = None,
        clock: Callable[[Frame], datetime] | None = None,
        vehicle_type: VehicleTypeClassifier | None = None,
    ):
        self.cfg = cfg
        self.detector = detector
        self.faces = faces
        self.gallery = gallery
        self.helmet = helmet or HelmetDetector(None)
        self.vehicle_type = vehicle_type or VehicleTypeClassifier(None)
        self.uniform = uniform or UniformClassifier()
        self.on_decision = on_decision
        self.clock = clock or (lambda f: datetime.fromtimestamp(f.wall).astimezone())
        self.session = uuid.uuid4().hex[:6]
        self.tracks: dict[int, TrackState] = {}
        self.recent_known: dict[int, float] = {}
        self.recent_unknown: deque[tuple[float, np.ndarray]] = deque(maxlen=200)
        self.ring: deque[tuple[float, bytes]] = deque()
        self.stats = {"frames": 0, "events": 0, "dedup_skipped": 0, "no_face_skipped": 0, "infer_ms": 0.0}
        self.model_version = f"{faces.model_version}+{detector.version}"
        self.last_dets: list[Detection] = []
        self._infer_ms: deque[float] = deque(maxlen=100)

    def warmup(self, shape: tuple[int, int] = (720, 1280)) -> None:
        """Chạy thử model một lần (khởi tạo CUDA, cấp phát bộ nhớ) trước khi nhận frame thật."""
        dummy = np.zeros((*shape, 3), dtype=np.uint8)
        self.detector.track(dummy)
        self.detector.reset()
        self.faces.detect(dummy)
        self.faces.recognizer.embed([np.zeros((112, 112, 3), np.uint8)])

    # ------------------------------------------------------------------ frame

    def process(self, frame: Frame) -> list[Decision]:
        t0 = time.perf_counter()
        img, ts = frame.image, frame.ts
        dets = self.detector.track(img)
        self.last_dets = dets
        persons = {d.track_id: d.box for d in dets if d.cls == "person" and d.track_id is not None}
        vehicles = [(d.cls, d.conf, d.box) for d in dets if d.cls != "person"]

        for tid, box in persons.items():
            tr = self.tracks.get(tid)
            if tr is None:
                tr = self.tracks[tid] = TrackState(tid, first_ts=ts, first_wall=frame.wall)
            tr.add_box(ts, box)

        active = {tid: box for tid, box in persons.items() if not self.tracks[tid].decided}
        if active:
            self._collect_faces(frame, active)
            assoc = associate_vehicles(persons, vehicles)
            for tid in active:
                vote = assoc.get(tid, {"association": "none"})
                # Dáng xe máy (Cub 50cc / xe thường) — chỉ chạy khi có model và xe gắn rõ với người này
                if vote["association"] == "ok" and vote.get("class") == "motorcycle" and self.vehicle_type.available:
                    sub = self.vehicle_type.classify_box(img, np.array(vote["box"], dtype=np.float32))
                    if sub:
                        vote = {**vote, "subtype": sub}
                self.tracks[tid].vehicle_votes.append(vote)
                if vote["association"] != "none" and self.helmet.available:
                    h = self.helmet.check(img, persons[tid])
                    if h:
                        self.tracks[tid].helmet_votes.append(h)

        if self.cfg.clip_enabled:
            self._ring_add(ts, img)

        decisions = []
        for tid in list(self.tracks):
            tr = self.tracks[tid]
            if tr.decided:
                if ts - tr.last_ts > max(self.cfg.lost_timeout_s, 5.0):
                    del self.tracks[tid]
                continue
            lost = tid not in persons and ts - tr.last_ts > self.cfg.lost_timeout_s
            approaching = not self.cfg.require_approach or is_approaching(
                tr, self.cfg.approach_ratio, self.cfg.approach_min_frames
            )
            if approaching and tr.approach_ts is None:
                tr.approach_ts = ts
            ready = tr.approach_ts is not None and (
                len(tr.samples) >= self.cfg.min_face_samples or (ts - tr.first_ts >= self.cfg.max_wait_s and tr.samples)
            )
            if ready or (lost and tr.approach_ts is not None):
                d = self._finalize(tr, ts, frame)
                if d is not None:
                    decisions.append(d)
            if lost:
                self.tracks.pop(tid, None)

        self.stats["frames"] += 1
        self._infer_ms.append((time.perf_counter() - t0) * 1000)
        self.stats["infer_ms"] = round(float(np.mean(self._infer_ms)), 2)
        return decisions

    def flush(self, frame: Frame | None) -> list[Decision]:
        """Kết thúc nguồn video: chốt các track đã đi vào nhưng chưa đủ mẫu."""
        out = []
        for tr in list(self.tracks.values()):
            if not tr.decided and tr.approach_ts is not None and frame is not None:
                d = self._finalize(tr, tr.last_ts, frame)
                if d:
                    out.append(d)
        self.tracks.clear()
        return out

    def reset_for_source(self) -> None:
        """Bắt đầu một nguồn video mới mà không làm lẫn tracker/dedup của nguồn trước.

        Video file luôn có mốc thời gian bắt đầu lại từ 0. Nếu giữ ``recent_known`` hoặc
        tracker của file trước, lần phát lại có thể bị coi là lượt trùng. Các chỉ số tổng
        của tiến trình vẫn được giữ để heartbeat báo đúng tình trạng trạm.
        """
        self.session = uuid.uuid4().hex[:6]
        self.tracks.clear()
        self.recent_known.clear()
        self.recent_unknown.clear()
        self.ring.clear()
        self.last_dets = []
        self.detector.reset()

    def _collect_faces(self, frame: Frame, active: dict[int, np.ndarray]) -> None:
        img = frame.image
        faces = self.faces.detect(img, self.cfg.face_det_threshold)
        # Gán mặt cho người: tâm mặt nằm trong nửa trên khung người; nhiều người chồng nhau thì lấy khung nhỏ nhất
        assigned: dict[int, Face] = {}
        for f in faces:
            cx, cy = (f.bbox[0] + f.bbox[2]) / 2, (f.bbox[1] + f.bbox[3]) / 2
            best, best_area = None, None
            for tid, b in active.items():
                if b[0] <= cx <= b[2] and b[1] <= cy <= b[1] + 0.5 * (b[3] - b[1]):
                    a = (b[2] - b[0]) * (b[3] - b[1])
                    if best_area is None or a < best_area:
                        best, best_area = tid, a
            if best is not None and (best not in assigned or f.width > assigned[best].width):
                assigned[best] = f

        to_embed: list[tuple[int, Face, float]] = []
        thresholds = QualityThresholds(min_face_px=self.cfg.min_face_px)
        for tid, f in assigned.items():
            tr = self.tracks[tid]
            tr.face_sizes.append((frame.ts, f.height))
            if min(f.width, f.height) < self.cfg.min_face_px:
                continue
            q = assess(img, f, thresholds)
            if q.score >= self.cfg.min_sample_quality:
                to_embed.append((tid, f, q.score))
        if not to_embed:
            return
        self.faces.embed_faces(img, [f for _, f, _ in to_embed])
        for tid, f, q in to_embed:
            tr = self.tracks[tid]
            keep_frame = not tr.samples or q > tr.samples[0].quality
            tr.add_sample(
                FaceSample(
                    ts=frame.ts,
                    quality=q,
                    embedding=f.embedding,
                    face_box=f.bbox,
                    person_box=active[tid],
                    frame_index=frame.index,
                    face_crop=_crop(img, f.bbox) if keep_frame else None,
                    frame=img.copy() if keep_frame else None,
                )
            )

    # --------------------------------------------------------------- decision

    def _finalize(self, tr: TrackState, ts: float, frame: Frame) -> Decision | None:
        tr.decided = True
        if not tr.samples:
            self.stats["no_face_skipped"] += 1
            tr.label = "no face"
            log.info("Track %s đi vào nhưng không thấy mặt đủ rõ, bỏ qua", tr.track_id)
            return None
        cfg = self.cfg
        top = tr.samples[:3]
        emb = np.mean([s.embedding for s in top], axis=0)
        emb = emb / (np.linalg.norm(emb) + 1e-9)
        m = self.gallery.match(emb, cfg.match_threshold, cfg.match_margin, cfg.top_k)

        # Chống trùng theo người + camera + cửa sổ thời gian (mục 6.4)
        if m.person_id is not None:
            last = self.recent_known.get(m.person_id)
            self.recent_known[m.person_id] = ts
            if last is not None and ts - last < cfg.dedup_window_s:
                self.stats["dedup_skipped"] += 1
                tr.label = f"#{m.person_id} (trùng)"
                return None
        else:
            while self.recent_unknown and ts - self.recent_unknown[0][0] > cfg.dedup_window_s:
                self.recent_unknown.popleft()
            dup = any(float(e @ emb) >= cfg.unknown_dedup_similarity for _, e in self.recent_unknown)
            self.recent_unknown.append((ts, emb))
            if dup:
                self.stats["dedup_skipped"] += 1
                tr.label = "unknown (trùng)"
                return None

        best = tr.samples[0]
        vehicle = aggregate_vehicle(tr.vehicle_votes)
        observations: dict[str, Any] = {
            "vehicle": vehicle,
            "uniform": self.uniform.check(best.frame, best.person_box),
            "face_samples": len(tr.samples),
            "face_quality": round(best.quality, 4),
        }
        if vehicle["association"] != "none":
            observations["helmet"] = aggregate_helmet(tr.helmet_votes, self.helmet.available)

        occurred = self.clock(Frame(best.frame, best.frame_index, best.ts, tr.first_wall + (best.ts - tr.first_ts)))
        meta = {
            "event_id": str(uuid.uuid4()),
            "camera_id": cfg.camera_id,
            "track_id": f"{self.session}-{tr.track_id}",
            "occurred_at": occurred.isoformat(),
            "person_id": m.person_id,
            "face_status": m.status,
            "face_confidence": round(m.score, 4),
            "candidates": m.candidates,
            "observations": observations,
            "model_version": self.model_version,
            "metrics": {
                "track_to_decision_s": round(ts - tr.first_ts, 3),
                "approach_to_decision_s": round(ts - (tr.approach_ts or ts), 3),
                "wall_latency_s": round(time.time() - tr.first_wall, 3),
                "infer_ms_avg": self.stats["infer_ms"],
                "first_ts": round(tr.first_ts, 3),
                "decision_ts": round(ts, 3),
            },
        }
        frame_img = best.frame.copy()
        x1, y1, x2, y2 = best.person_box.astype(int)
        cv2.rectangle(frame_img, (x1, y1), (x2, y2), (0, 200, 0), 2)
        fx1, fy1, fx2, fy2 = best.face_box.astype(int)
        cv2.rectangle(frame_img, (fx1, fy1), (fx2, fy2), (0, 200, 255), 2)
        if vehicle.get("association") == "ok":
            vb = np.array(
                next((v["box"] for v in reversed(tr.vehicle_votes) if v.get("association") == "ok"), [0, 0, 0, 0])
            ).astype(int)
            cv2.rectangle(frame_img, tuple(vb[:2]), tuple(vb[2:]), (255, 120, 0), 2)

        clip = []
        if cfg.clip_enabled:
            start = tr.first_ts - cfg.clip_pre_s
            clip = [(t, b) for t, b in self.ring if start <= t <= ts]
        tr.label = f"#{m.person_id}" if m.person_id is not None else "unknown"
        self.stats["events"] += 1
        d = Decision(tr.track_id, meta, best.face_crop, frame_img, clip)
        if self.on_decision:
            self.on_decision(d)
        return d

    def _ring_add(self, ts: float, img: np.ndarray) -> None:
        h, w = img.shape[:2]
        if w > 1280:
            img = cv2.resize(img, (1280, int(h * 1280 / w)))
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 75])
        if ok:
            self.ring.append((ts, buf.tobytes()))
        while self.ring and ts - self.ring[0][0] > self.cfg.clip_max_s + self.cfg.clip_pre_s + 2:
            self.ring.popleft()


class EvidenceEncoder:
    """Mã hóa ảnh/clip bằng chứng ở luồng nền để không chặn pipeline (mục 6.2)."""

    def __init__(self, submit: Callable[[OutgoingEvent], None], local_dir: Path | None = None, jpeg_quality: int = 90):
        self.submit = submit
        self.local_dir = local_dir
        self.jpeg_quality = jpeg_quality
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="evidence")

    def __call__(self, d: Decision) -> None:
        self.pool.submit(self._encode, d)

    def _encode(self, d: Decision) -> None:
        try:
            files: dict[str, tuple[str, bytes, str]] = {}
            for kind, img in (("face_crop", d.face_crop), ("frame", d.frame)):
                if img is not None and img.size:
                    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, self.jpeg_quality])
                    if ok:
                        files[kind] = (f"{kind}.jpg", buf.tobytes(), "image/jpeg")
            if d.clip_frames:
                data = encode_clip(d.clip_frames)
                if data:
                    files["clip"] = ("clip.mp4", data, "video/mp4")
            if self.local_dir is not None:
                out = self.local_dir / d.meta["event_id"]
                out.mkdir(parents=True, exist_ok=True)
                for name, data, _ in files.values():
                    (out / name).write_bytes(data)
            self.submit(OutgoingEvent(d.meta, files))
        except Exception:
            log.exception("Lỗi mã hóa bằng chứng cho event %s", d.meta.get("event_id"))

    def close(self) -> None:
        self.pool.shutdown(wait=True)


def encode_clip(frames: list[tuple[float, bytes]]) -> bytes | None:
    import tempfile

    if len(frames) < 2:
        return None
    imgs = [cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR) for _, b in frames]
    duration = frames[-1][0] - frames[0][0]
    fps = max(1.0, (len(frames) - 1) / duration) if duration > 0 else 8.0
    h, w = imgs[0].shape[:2]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "clip.mp4"
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
        for im in imgs:
            if im is not None and im.shape[:2] == (h, w):
                writer.write(im)
        writer.release()
        return path.read_bytes() if path.exists() else None
