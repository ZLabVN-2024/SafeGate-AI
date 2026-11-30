"""Gallery khuôn mặt trong RAM và đối sánh top-k (mục 4.6, 6.4)."""

import base64
import threading
from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass(frozen=True)
class GallerySnapshot:
    version: int
    matrix: np.ndarray  # N x D, đã chuẩn hóa
    person_ids: np.ndarray  # N
    person_types: dict[int, str]

    @staticmethod
    def empty() -> "GallerySnapshot":
        return GallerySnapshot(-1, np.zeros((0, 512), np.float32), np.zeros(0, np.int64), {})

    @staticmethod
    def from_payload(payload: dict[str, Any], model_version: str | None = None) -> "GallerySnapshot":
        items = [it for it in payload["items"] if model_version is None or it["model_version"] == model_version]
        if not items:
            snap = GallerySnapshot.empty()
            return GallerySnapshot(payload["gallery_version"], snap.matrix, snap.person_ids, {})
        mat = np.stack([np.frombuffer(base64.b64decode(it["embedding"]), dtype=np.float32) for it in items])
        mat = mat / np.linalg.norm(mat, axis=1, keepdims=True)
        return GallerySnapshot(
            payload["gallery_version"],
            mat.astype(np.float32),
            np.array([it["person_id"] for it in items], dtype=np.int64),
            {it["person_id"]: it["person_type"] for it in items},
        )


@dataclass
class MatchResult:
    person_id: int | None
    score: float
    candidates: list[dict[str, float]]  # top-k theo người
    status: str  # pass | unknown


class Gallery:
    """Thay thế snapshot nguyên tử: luồng nhận diện luôn đọc một snapshot nhất quán."""

    def __init__(self) -> None:
        self._snap = GallerySnapshot.empty()
        self._lock = threading.Lock()

    @property
    def snapshot(self) -> GallerySnapshot:
        return self._snap

    @property
    def version(self) -> int:
        return self._snap.version

    def replace(self, snap: GallerySnapshot) -> None:
        with self._lock:
            self._snap = snap

    def match(self, emb: np.ndarray, threshold: float, margin: float, top_k: int = 5) -> MatchResult:
        snap = self._snap
        if snap.matrix.shape[0] == 0:
            return MatchResult(None, 0.0, [], "unknown")
        emb = emb / (np.linalg.norm(emb) + 1e-9)
        sims = snap.matrix @ emb.astype(np.float32)
        # Điểm của mỗi người = điểm cao nhất trong các ảnh đăng ký của người đó
        best: dict[int, float] = {}
        for pid, s in zip(snap.person_ids.tolist(), sims.tolist(), strict=True):
            if s > best.get(pid, -1.0):
                best[pid] = s
        ranked = sorted(best.items(), key=lambda kv: kv[1], reverse=True)
        cands = [{"person_id": int(pid), "score": round(float(s), 4)} for pid, s in ranked[:top_k]]
        top_pid, top_score = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else -1.0
        # Không tự gán vào người gần nhất khi không đủ tin cậy hoặc nhiều ứng viên gần nhau (mục 13)
        if top_score >= threshold and top_score - second >= margin:
            return MatchResult(int(top_pid), float(top_score), cands, "pass")
        return MatchResult(None, float(top_score), cands, "unknown")
