"""Đánh giá chất lượng ảnh khuôn mặt (dùng cho đăng ký và chọn frame tốt nhất)."""

from dataclasses import dataclass, field

import cv2
import numpy as np

from checkin.vision.face import Face, align_face


@dataclass
class QualityReport:
    score: float  # 0..1
    ok: bool
    issues: list[str] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)


@dataclass
class QualityThresholds:
    min_face_px: float = 80
    min_det_score: float = 0.6
    min_sharpness: float = 40.0
    min_brightness: float = 50.0
    max_brightness: float = 210.0
    max_yaw: float = 0.35
    max_roll_deg: float = 25.0


def pose(face: Face) -> tuple[float, float]:
    """Ước lượng thô yaw (lệch mũi so với trung điểm 2 mắt / khoảng cách mắt) và roll (độ)."""
    le, re, nose = face.kps[0], face.kps[1], face.kps[2]
    eye_dist = float(np.linalg.norm(re - le)) + 1e-6
    mid = (le + re) / 2
    yaw = float((nose[0] - mid[0]) / eye_dist)
    roll = float(np.degrees(np.arctan2(re[1] - le[1], re[0] - le[0])))
    return yaw, roll


def pitch(face: Face) -> float:
    """Ước lượng thô ngẩng/cúi: vị trí mũi giữa đường mắt và đường miệng (~0,5 nhìn thẳng; nhỏ = ngẩng, lớn = cúi)."""
    le, re, nose, lm, rm = face.kps[:5]
    eye_y, mouth_y = (le[1] + re[1]) / 2, (lm[1] + rm[1]) / 2
    return float((nose[1] - eye_y) / (mouth_y - eye_y + 1e-6))


def sharpness(img: np.ndarray, face: Face) -> float:
    gray = cv2.cvtColor(align_face(img, face.kps), cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def brightness(img: np.ndarray, face: Face) -> float:
    gray = cv2.cvtColor(align_face(img, face.kps), cv2.COLOR_BGR2GRAY)
    return float(gray[20:100, 20:92].mean())


def assess(img: np.ndarray, face: Face, t: QualityThresholds | None = None) -> QualityReport:
    t = t or QualityThresholds()
    size = min(face.width, face.height)
    yaw, roll = pose(face)
    sharp = sharpness(img, face)
    bright = brightness(img, face)
    issues = []
    if size < t.min_face_px:
        issues.append(f"Khuôn mặt quá nhỏ ({size:.0f}px < {t.min_face_px:.0f}px)")
    if face.score < t.min_det_score:
        issues.append(f"Độ tin cậy phát hiện thấp ({face.score:.2f}), có thể bị che khuất")
    if sharp < t.min_sharpness:
        issues.append(f"Ảnh bị mờ (độ nét {sharp:.0f})")
    if bright < t.min_brightness:
        issues.append("Ảnh quá tối")
    if bright > t.max_brightness:
        issues.append("Ảnh quá sáng")
    if abs(yaw) > t.max_yaw:
        issues.append("Mặt quay ngang quá nhiều")
    if abs(roll) > t.max_roll_deg:
        issues.append("Đầu nghiêng quá nhiều")

    score = (
        min(size / (t.min_face_px * 2), 1.0) * 0.25
        + min(face.score, 1.0) * 0.25
        + min(sharp / (t.min_sharpness * 4), 1.0) * 0.2
        + max(0.0, 1 - abs(yaw) / (t.max_yaw * 2)) * 0.2
        + (1.0 if t.min_brightness <= bright <= t.max_brightness else 0.3) * 0.1
    )
    return QualityReport(
        score=round(float(score), 4),
        ok=not issues,
        issues=issues,
        metrics={
            "size": size,
            "det_score": face.score,
            "sharpness": sharp,
            "brightness": bright,
            "yaw": yaw,
            "roll": roll,
            "pitch": pitch(face),
        },
    )
