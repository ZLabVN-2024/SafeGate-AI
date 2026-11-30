"""VideoSource: webcam / file video / RTSP dùng chung một giao diện (mục 2.1)."""

import logging
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)


def list_webcams() -> list[dict]:
    """Quét webcam gắn vào máy trạm (USB ngoài / tích hợp): [{"index", "device", "name"}].

    Linux: đọc /sys/class/video4linux. Mỗi webcam UVC tạo 2 node (/dev/videoN quay hình + /dev/videoN+1
    metadata), chỉ node có `index` = 0 mới đọc được hình nên chỉ giữ node đó. Chỉ số trả về là N của
    /dev/videoN, dùng thẳng cho cv2.VideoCapture(N). Hệ khác: thử mở chỉ số 0..4.
    """
    sysfs = Path("/sys/class/video4linux")
    if sys.platform.startswith("linux") and sysfs.is_dir():
        cams = []
        for d in sysfs.iterdir():
            if not d.name.startswith("video") or not d.name[5:].isdigit():
                continue
            try:
                if (d / "index").read_text().strip() not in ("", "0"):
                    continue
                name = (d / "name").read_text().strip()
            except OSError:
                continue
            dev = Path("/dev") / d.name
            if not dev.exists():  # có trong máy nhưng chưa gắn vào container (xem docker-compose.yml)
                continue
            # Tên kiểu "Web Camera: Web Camera" -> "Web Camera"
            head, _, tail = name.partition(": ")
            if tail and tail.startswith(head[: len(tail)]):
                name = head
            cams.append({"index": int(d.name[5:]), "device": str(dev), "name": name})
        return sorted(cams, key=lambda c: c["index"])
    cams = []
    for i in range(5):
        backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
        cap = cv2.VideoCapture(i, backend)
        if cap.isOpened():
            cams.append({"index": i, "device": f"#{i}", "name": f"Camera {i + 1}"})
        cap.release()
    return cams


@dataclass
class Frame:
    image: np.ndarray
    index: int
    ts: float  # giây, thời gian theo nguồn (video: vị trí trong file; live: time.time())
    wall: float  # time.time() lúc đọc được frame


class VideoSource:
    """Đọc frame theo nhịp mục tiêu `target_fps`.

    - Live (webcam/RTSP): luồng nền luôn giữ frame mới nhất, tự kết nối lại khi mất tín hiệu.
    - File: đọc tuần tự, bỏ frame theo bước để đạt target_fps; realtime=True thì chạy đúng tốc độ gốc.
    """

    def __init__(self, uri: str, target_fps: float = 8.0, realtime: bool = True):
        self.uri = uri
        self.target_fps = target_fps
        self.realtime = realtime
        self.is_file = not (uri.isdigit() or uri.lower().startswith(("rtsp://", "rtsps://", "http://", "https://")))
        if self.is_file and not Path(uri).exists():
            raise FileNotFoundError(uri)
        self._cap: cv2.VideoCapture | None = None
        self._latest: Frame | None = None
        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._index = 0
        self._thread: threading.Thread | None = None
        self.src_fps = 0.0
        self._start_wall = 0.0

    def _open(self) -> cv2.VideoCapture:
        if self.uri.isdigit():
            backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
            cap = cv2.VideoCapture(int(self.uri), backend)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        else:
            cap = cv2.VideoCapture(self.uri)
        if not cap.isOpened():
            if self.uri.isdigit():
                raise RuntimeError(
                    f"Không mở được webcam /dev/video{self.uri}: webcam đang bị ứng dụng khác dùng "
                    "(trình duyệt, Zoom/Meet...) hoặc đã rút ra"
                )
            raise RuntimeError(f"Không mở được nguồn video: {self.uri}")
        self.src_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
        return cap

    def start(self) -> "VideoSource":
        self._cap = self._open()
        self._start_wall = time.time()
        if not self.is_file:
            self._thread = threading.Thread(target=self._reader, daemon=True, name="video-reader")
            self._thread.start()
        return self

    def _reader(self) -> None:
        while not self._stop.is_set():
            ok, img = self._cap.read() if self._cap is not None else (False, None)
            if not ok:
                log.warning("Mất tín hiệu %s, thử kết nối lại...", self.uri)
                time.sleep(1.0)
                try:
                    if self._cap is not None:
                        self._cap.release()
                    self._cap = self._open()
                except RuntimeError as e:
                    log.error("%s", e)
                continue
            now = time.time()
            with self._cond:
                self._index += 1
                self._latest = Frame(img, self._index, now, now)
                self._cond.notify_all()

    def frames(self):
        if self.is_file:
            yield from self._file_frames()
        else:
            yield from self._live_frames()

    def _live_frames(self):
        period = 1.0 / self.target_fps
        last_index = -1
        next_t = time.time()
        while not self._stop.is_set():
            with self._cond:
                self._cond.wait_for(lambda li=last_index: self._latest is not None and self._latest.index != li, 2.0)
                frame = self._latest
            if frame is None or frame.index == last_index:
                continue
            last_index = frame.index
            yield frame
            next_t += period
            delay = next_t - time.time()
            if delay > 0:
                time.sleep(delay)
            else:
                next_t = time.time()

    def _file_frames(self):
        step = max(1, round(self.src_fps / self.target_fps))
        idx = -1
        while not self._stop.is_set():
            ok, img = self._cap.read()
            if not ok:
                return
            idx += 1
            if idx % step:
                continue
            ts = idx / self.src_fps
            if self.realtime:
                delay = self._start_wall + ts - time.time()
                if delay > 0:
                    time.sleep(delay)
                elif delay < -1.0:
                    continue  # xử lý chậm hơn thời gian thực: bỏ frame để bắt kịp
            yield Frame(img, idx, ts, time.time())

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        if self._cap is not None:
            self._cap.release()
