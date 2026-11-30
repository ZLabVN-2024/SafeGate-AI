"""Phát hiện và nhận diện khuôn mặt bằng model pretrained InsightFace (SCRFD + ArcFace) qua ONNX Runtime.

Không phụ thuộc gói `insightface` (cần build C++ trên Windows); phần tiền/hậu xử lý được port lại.
"""

import logging
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

log = logging.getLogger(__name__)

# Vị trí chuẩn 5 điểm mốc của ArcFace trên ảnh 112x112
ARCFACE_DST = np.array(
    [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]],
    dtype=np.float32,
)


@dataclass
class Face:
    bbox: np.ndarray  # x1, y1, x2, y2
    score: float
    kps: np.ndarray  # 5x2
    embedding: np.ndarray | None = None

    @property
    def width(self) -> float:
        return float(self.bbox[2] - self.bbox[0])

    @property
    def height(self) -> float:
        return float(self.bbox[3] - self.bbox[1])


def make_session(path: Path, providers: list[str]) -> ort.InferenceSession:
    if "CUDAExecutionProvider" in providers:
        _load_cuda_dlls()
    available = ort.get_available_providers()
    use = [p for p in providers if p in available] or ["CPUExecutionProvider"]
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    return ort.InferenceSession(str(path), sess_options=opts, providers=use)


_cuda_loaded = False


def _load_cuda_dlls() -> None:
    """onnxruntime-gpu dùng chung DLL CUDA/cuDNN đi kèm PyTorch (import torch trước là đủ)."""
    global _cuda_loaded
    if _cuda_loaded:
        return
    _cuda_loaded = True
    try:
        import torch  # noqa: F401

        if hasattr(ort, "preload_dlls"):
            ort.preload_dlls()
    except Exception as e:  # pragma: no cover
        log.warning("Không nạp được CUDA cho ONNX Runtime, dùng CPU: %s", e)


class SCRFD:
    def __init__(self, model_path: Path, providers: list[str], input_size: int = 640):
        self.session = make_session(model_path, providers)
        self.input_name = self.session.get_inputs()[0].name
        self.output_names = [o.name for o in self.session.get_outputs()]
        self.input_size = input_size
        n_out = len(self.output_names)
        if n_out == 9:
            self.fmc, self.strides, self.use_kps = 3, [8, 16, 32], True
        elif n_out == 15:
            self.fmc, self.strides, self.use_kps = 5, [8, 16, 32, 64, 128], True
        else:
            raise ValueError(f"SCRFD output không hỗ trợ: {n_out}")
        self.num_anchors = 2
        self._anchor_cache: dict[tuple[int, int, int], np.ndarray] = {}

    def _anchors(self, h: int, w: int, stride: int) -> np.ndarray:
        key = (h, w, stride)
        if key not in self._anchor_cache:
            centers = np.stack(np.mgrid[:h, :w][::-1], axis=-1).astype(np.float32)
            centers = (centers * stride).reshape(-1, 2)
            centers = np.stack([centers] * self.num_anchors, axis=1).reshape(-1, 2)
            self._anchor_cache[key] = centers
        return self._anchor_cache[key]

    def detect(self, img: np.ndarray, threshold: float = 0.5, nms_thresh: float = 0.4) -> list[Face]:
        size = self.input_size
        h0, w0 = img.shape[:2]
        scale = min(size / h0, size / w0)
        nh, nw = int(round(h0 * scale)), int(round(w0 * scale))
        canvas = np.zeros((size, size, 3), dtype=np.uint8)
        canvas[:nh, :nw] = cv2.resize(img, (nw, nh))
        blob = cv2.dnn.blobFromImage(canvas, 1.0 / 128, (size, size), (127.5, 127.5, 127.5), swapRB=True)
        outs = self.session.run(self.output_names, {self.input_name: blob})

        scores_l, boxes_l, kps_l = [], [], []
        for i, stride in enumerate(self.strides):
            scores = outs[i].reshape(-1)
            boxes = outs[i + self.fmc].reshape(-1, 4) * stride
            kps = outs[i + self.fmc * 2].reshape(-1, 10) * stride
            anchors = self._anchors(size // stride, size // stride, stride)
            keep = np.where(scores >= threshold)[0]
            if keep.size == 0:
                continue
            a = anchors[keep]
            b = boxes[keep]
            scores_l.append(scores[keep])
            boxes_l.append(np.stack([a[:, 0] - b[:, 0], a[:, 1] - b[:, 1], a[:, 0] + b[:, 2], a[:, 1] + b[:, 3]], -1))
            k = kps[keep].reshape(-1, 5, 2)
            kps_l.append(a[:, None, :] + k)
        if not scores_l:
            return []
        scores = np.concatenate(scores_l)
        boxes = np.concatenate(boxes_l) / scale
        kps = np.concatenate(kps_l) / scale
        order = _nms(boxes, scores, nms_thresh)
        return [Face(boxes[i].astype(np.float32), float(scores[i]), kps[i].astype(np.float32)) for i in order]


def _nms(boxes: np.ndarray, scores: np.ndarray, thresh: float) -> list[int]:
    x1, y1, x2, y2 = boxes.T
    areas = (x2 - x1 + 1) * (y2 - y1 + 1)
    order = scores.argsort()[::-1]
    keep = []
    while order.size > 0:
        i = order[0]
        keep.append(int(i))
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = np.maximum(0.0, xx2 - xx1 + 1) * np.maximum(0.0, yy2 - yy1 + 1)
        ovr = inter / (areas[i] + areas[order[1:]] - inter)
        order = order[np.where(ovr <= thresh)[0] + 1]
    return keep


def align_face(img: np.ndarray, kps: np.ndarray, size: int = 112) -> np.ndarray:
    m, _ = cv2.estimateAffinePartial2D(kps, ARCFACE_DST * (size / 112.0), method=cv2.LMEDS)
    return cv2.warpAffine(img, m, (size, size), borderValue=0.0)


class ArcFace:
    def __init__(self, model_path: Path, providers: list[str]):
        self.session = make_session(model_path, providers)
        self.input_name = self.session.get_inputs()[0].name

    def embed(self, aligned: list[np.ndarray]) -> np.ndarray:
        blob = cv2.dnn.blobFromImages(aligned, 1.0 / 127.5, (112, 112), (127.5, 127.5, 127.5), swapRB=True)
        feats = self.session.run(None, {self.input_name: blob})[0]
        return feats / np.linalg.norm(feats, axis=1, keepdims=True)


class FaceAnalyzer:
    """Kết hợp detector + recognizer. model_version dùng để lưu kèm embedding."""

    def __init__(self, pack_dir: Path, providers: list[str], det_size: int = 640):
        det = pack_dir / "det_10g.onnx"
        rec = pack_dir / "w600k_r50.onnx"
        if not det.exists():  # buffalo_s / buffalo_sc
            det = pack_dir / "det_500m.onnx"
            rec = pack_dir / "w600k_mbf.onnx"
        if not det.exists() or not rec.exists():
            raise FileNotFoundError(
                f"Không thấy model khuôn mặt trong {pack_dir}. Chạy: uv run checkin models download"
            )
        self.detector = SCRFD(det, providers, det_size)
        self.recognizer = ArcFace(rec, providers)
        self.model_version = f"{pack_dir.name}/{rec.stem}"

    def detect(self, img: np.ndarray, threshold: float = 0.5) -> list[Face]:
        return self.detector.detect(img, threshold)

    def embed_faces(self, img: np.ndarray, faces: list[Face]) -> None:
        if not faces:
            return
        feats = self.recognizer.embed([align_face(img, f.kps) for f in faces])
        for f, e in zip(faces, feats, strict=True):
            f.embedding = e.astype(np.float32)

    def analyze(self, img: np.ndarray, threshold: float = 0.5) -> list[Face]:
        faces = self.detect(img, threshold)
        self.embed_faces(img, faces)
        return faces


_analyzer: FaceAnalyzer | None = None


def get_face_analyzer() -> FaceAnalyzer:
    """Singleton theo cấu hình (backend dùng khi đăng ký khuôn mặt)."""
    global _analyzer
    if _analyzer is None:
        from checkin.config import get_settings

        s = get_settings()
        _analyzer = FaceAnalyzer(s.models_dir / s.face_model_pack, s.onnx_providers.split(","))
    return _analyzer
