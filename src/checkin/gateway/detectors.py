"""Phát hiện người/phương tiện (YOLO COCO + ByteTrack), mũ bảo hiểm, đồng phục (mục 8, 9)."""

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from checkin.vision.uniform import UniformClassifier  # noqa: F401  (giữ đường import cũ)

log = logging.getLogger(__name__)

# Lớp COCO: 0 person, 1 bicycle, 3 motorcycle. Xe điện chưa có lớp riêng (xác định qua đăng ký xe).
COCO_CLASSES = {0: "person", 1: "bicycle", 3: "motorcycle"}


@dataclass
class Detection:
    cls: str
    conf: float
    box: np.ndarray
    track_id: int | None


class ObjectDetector:
    def __init__(self, weights: Path | str, conf: float = 0.3, imgsz: int = 640):
        import torch
        from ultralytics import YOLO

        self.model = YOLO(str(weights))
        self.device = 0 if torch.cuda.is_available() else "cpu"
        self.conf = conf
        self.imgsz = imgsz
        self.version = f"{Path(str(weights)).stem}"

    def track(self, img: np.ndarray) -> list[Detection]:
        res = self.model.track(
            img,
            persist=True,
            tracker="bytetrack.yaml",
            classes=list(COCO_CLASSES),
            conf=self.conf,
            imgsz=self.imgsz,
            device=self.device,
            verbose=False,
        )[0]
        out: list[Detection] = []
        if res.boxes is None or len(res.boxes) == 0:
            return out
        boxes = res.boxes.xyxy.cpu().numpy()
        clss = res.boxes.cls.cpu().numpy().astype(int)
        confs = res.boxes.conf.cpu().numpy()
        ids = res.boxes.id.cpu().numpy().astype(int) if res.boxes.id is not None else [None] * len(boxes)
        for b, c, s, tid in zip(boxes, clss, confs, ids, strict=True):
            out.append(
                Detection(COCO_CLASSES[int(c)], float(s), b.astype(np.float32), None if tid is None else int(tid))
            )
        return out

    def reset(self) -> None:
        """Xóa trạng thái tracker (khi chuyển sang video khác)."""
        predictor = getattr(self.model, "predictor", None)
        if predictor is not None and getattr(predictor, "trackers", None):
            for t in predictor.trackers:
                t.reset()


class HelmetDetector:
    """YOLO train trên dataset mũ bảo hiểm công khai (cấu hình CHECKIN_HELMET_MODEL).

    Tên lớp chứa "no"/"without" hoặc là "head" được hiểu là không đội mũ; chứa "helmet" là có đội.
    Không có model thì available=False và kết quả là unknown.
    """

    def __init__(self, weights: str | None, conf: float = 0.3):
        self.available = False
        self.model = None
        if not weights:
            return
        if not Path(weights).exists():
            return
        from ultralytics import YOLO

        self.model = YOLO(weights)
        self.names = {i: n.lower() for i, n in self.model.names.items()}
        self.conf = conf
        self._last_img = None
        self._last_dets: list = []
        self.available = True

    def _status(self, name: str) -> str | None:
        if "no" in name.split("_") or name.startswith(("no", "without")) or name in ("head", "bare_head"):
            return "off"
        if "helmet" in name:
            return "on"
        return None

    def _detect(self, img: np.ndarray) -> list[tuple[np.ndarray, str, float]]:
        """Chạy model trên toàn khung một lần; nhiều người trong cùng khung dùng chung kết quả."""
        if self._last_img is img:
            return self._last_dets
        res = self.model.predict(img, imgsz=640, conf=self.conf, verbose=False)[0]
        dets = []
        if res.boxes is not None:
            for b, c, sc in zip(
                res.boxes.xyxy.cpu().numpy(),
                res.boxes.cls.cpu().numpy().astype(int),
                res.boxes.conf.cpu().numpy(),
                strict=True,
            ):
                status = self._status(self.names.get(int(c), ""))
                if status:
                    dets.append((b, status, float(sc)))
        self._last_img, self._last_dets = img, dets
        return dets

    def check_many(
        self,
        img: np.ndarray,
        boxes: list[np.ndarray],
        head_cut: list[bool],
        on_min: float = 0.5,
        off_cut_min: float = 0.65,
    ) -> list[dict | None]:
        """Mũ của nhiều người cùng khung (xe chở nhiều người), mỗi mũ chỉ gán cho một người.

        - Mũ / đầu trần gán cho người có đỉnh đầu gần tâm khung mũ nhất (tâm phải nằm trong phần trên khung người):
          người ngồi sau không "mượn" mũ của người lái và ngược lại.
        - Người chưa có kết quả: cắt vùng đầu, phóng to rồi chạy lại (mũ nhỏ / bị đầu người phía trước che một phần).
        - Đầu chạm mép trên ảnh (head_cut): chỉ nhận "có mũ" khi >= on_min, "không mũ" khi >= off_cut_min.
        """
        out: list[dict | None] = [None] * len(boxes)
        if not self.available or not boxes:
            return out

        def zone(b):
            x1, y1, x2, y2 = b
            w, h = x2 - x1, y2 - y1
            return x1 - 0.05 * w, y1 - 0.1 * h, x2 + 0.05 * w, y1 + 0.4 * h

        def accept(k: int, status: str, sc: float) -> bool:
            if head_cut[k]:  # chỉ thấy một phần đầu: chỉ nhận khi model rất chắc
                return sc >= (on_min if status == "on" else off_cut_min)
            return True

        for b, status, sc in sorted(self._detect(img), key=lambda d: -d[2]):
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            best_k, best_d = None, None
            for k, pb in enumerate(boxes):
                zx1, zy1, zx2, zy2 = zone(pb)
                if not (zx1 <= cx <= zx2 and zy1 <= cy <= zy2):
                    continue
                d = abs(cx - (pb[0] + pb[2]) / 2) / max(1.0, pb[2] - pb[0]) + abs(cy - pb[1]) / max(1.0, pb[3] - pb[1])
                if best_d is None or d < best_d:
                    best_k, best_d = k, d
            if best_k is not None and out[best_k] is None and accept(best_k, status, sc):
                out[best_k] = {"status": status, "confidence": sc}
        for k, pb in enumerate(boxes):
            if out[k] is None:
                r = self._head_crop(img, pb)
                if r is not None and accept(k, r["status"], r["confidence"]):
                    out[k] = r
        return out

    def _head_crop(self, img: np.ndarray, box: np.ndarray, conf: float = 0.25) -> dict | None:
        """Chạy lại trên vùng đầu phóng to (thêm viền phía trên khi đầu sát mép ảnh)."""
        import cv2

        H, W = img.shape[:2]
        x1, y1, x2, y2 = (float(v) for v in box)
        w, h = x2 - x1, y2 - y1
        side = max(w * 0.9, h * 0.32)
        cx = (x1 + x2) / 2
        top = y1 - 0.12 * side
        bx1, bx2, by1, by2 = int(cx - side / 2), int(cx + side / 2), int(top), int(top + side)
        pad_t, pad_l, pad_r = max(0, -by1), max(0, -bx1), max(0, bx2 - W)
        crop = img[max(0, by1) : min(H, by2), max(0, bx1) : min(W, bx2)]
        if crop.size == 0 or min(crop.shape[:2]) < 24:
            return None
        if pad_t or pad_l or pad_r:
            crop = cv2.copyMakeBorder(crop, pad_t, 0, pad_l, pad_r, cv2.BORDER_REPLICATE)
        res = self.model.predict(crop, imgsz=320, conf=conf, verbose=False)[0]
        best = None
        if res.boxes is not None:
            ch, cw = crop.shape[:2]
            for b, c, sc in zip(
                res.boxes.xyxy.cpu().numpy(),
                res.boxes.cls.cpu().numpy().astype(int),
                res.boxes.conf.cpu().numpy(),
                strict=True,
            ):
                status = self._status(self.names.get(int(c), ""))
                bw = (b[2] - b[0]) / cw
                # mũ phải là vật cỡ cái đầu nằm ở nửa trên vùng cắt (bỏ tay áo, ba lô)
                if status and 0.2 <= bw <= 0.95 and (b[1] + b[3]) / 2 <= 0.6 * ch:
                    if best is None or sc > best["confidence"]:
                        best = {"status": status, "confidence": float(sc), "source": "head_crop"}
        return best

    def check(self, img: np.ndarray, person_box: np.ndarray) -> dict | None:
        """Mũ / đầu trần của đúng người này: tâm khung nằm trong phần trên khung người (mục 4.2).

        Chạy trên toàn khung thay vì cắt vùng đầu: khi đầu sát mép ảnh (học sinh đứng gần camera ở chốt),
        vùng cắt chỉ còn nửa chiếc mũ và model bỏ sót.
        """
        if not self.available:
            return None
        x1, y1, x2, y2 = person_box
        h, w = y2 - y1, x2 - x1
        best = None
        for b, status, sc in self._detect(img):
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            if x1 - 0.05 * w <= cx <= x2 + 0.05 * w and y1 - 0.1 * h <= cy <= y1 + 0.4 * h:
                if best is None or sc > best["confidence"]:
                    best = {"status": status, "confidence": sc}
        return best
