"""Giao tiếp với backend: heartbeat, tải gallery, gửi event có retry (ghi idempotent theo event_id), hình xem trước."""

import json
import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

log = logging.getLogger(__name__)


@dataclass
class OutgoingEvent:
    meta: dict[str, Any]
    files: dict[str, tuple[str, bytes, str]] = field(default_factory=dict)
    attempts: int = 0


class BackendClient:
    def __init__(self, api_url: str, api_key: str, timeout: float = 10.0):
        self.http = httpx.Client(base_url=api_url, headers={"X-Gateway-Key": api_key}, timeout=timeout)

    def heartbeat(self, gateway_id: str, gallery_version: int, camera_ids: list[str], stats: dict) -> dict:
        r = self.http.post(
            "/api/gateway/heartbeat",
            json={
                "gateway_id": gateway_id,
                "gallery_version": gallery_version,
                "camera_ids": camera_ids,
                "stats": stats,
            },
        )
        r.raise_for_status()
        return r.json()

    def gallery(self) -> dict:
        r = self.http.get("/api/gateway/gallery", timeout=60)
        r.raise_for_status()
        return r.json()

    def person_names(self) -> dict[int, str]:
        r = self.http.get("/api/gateway/persons")
        r.raise_for_status()
        return {int(k): v for k, v in r.json().items()}

    def send_event(self, ev: OutgoingEvent) -> dict:
        r = self.http.post("/api/gateway/events", data={"meta": json.dumps(ev.meta, default=str)}, files=ev.files)
        if 400 <= r.status_code < 500:
            raise ValueError(f"Backend từ chối event {ev.meta['event_id']}: {r.status_code} {r.text[:200]}")
        r.raise_for_status()
        return r.json()

    def preview(self, camera_id: str, jpeg: bytes, fps: float | None, extra: dict | None = None) -> None:
        params = {k: v for k, v in (extra or {}).items() if v is not None}
        if fps is not None:
            params["fps"] = round(fps, 1)
        r = self.http.post(
            f"/api/gateway/preview/{camera_id}",
            params=params,
            content=jpeg,
            headers={"Content-Type": "image/jpeg"},
            timeout=3.0,
        )
        r.raise_for_status()


class PreviewSender:
    """Gửi hình có khung nhận diện lên trang chủ web (~1 hình/giây).

    Chỉ giữ hình mới nhất: mạng chậm hay backend tắt thì bỏ hình, không làm chậm luồng nhận diện.
    """

    def __init__(self, client: BackendClient, camera_id: str, interval_s: float = 1.0, width: int = 960):
        self.client = client
        self.camera_id = camera_id
        self.interval_s = interval_s
        self.width = width
        self._last = 0.0
        self._slot = None
        self._stop = False
        self._cv = threading.Condition()
        self._thread = threading.Thread(target=self._run, daemon=True, name="preview-sender")
        self._thread.start()

    def due(self) -> bool:
        return time.monotonic() - self._last >= self.interval_s

    def offer(self, image, fps: float | None, extra: dict | None = None) -> None:
        """extra: thông tin kèm ảnh, vd. trạng thái chốt {"state": "capture", "visit": 3}."""
        self._last = time.monotonic()
        with self._cv:
            self._slot = (image, fps, extra)
            self._cv.notify()

    def _run(self) -> None:
        import cv2

        while True:
            with self._cv:
                while self._slot is None and not self._stop:
                    self._cv.wait()
                if self._stop:
                    return
                image, fps, extra = self._slot
                self._slot = None
            h, w = image.shape[:2]
            if w > self.width:
                image = cv2.resize(image, (self.width, round(h * self.width / w)), interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 70])
            if not ok:
                continue
            try:
                self.client.preview(self.camera_id, buf.tobytes(), fps, extra)
            except httpx.HTTPError as e:
                log.debug("Gửi hình xem trước lỗi: %s", e)

    def close(self) -> None:
        with self._cv:
            self._stop = True
            self._cv.notify()
        self._thread.join(timeout=2.0)


class EventSender:
    """Luồng nền gửi event; lỗi mạng thì gửi lại với cùng event_id (backend bỏ qua bản trùng).

    Lưu ý: hàng đợi nằm trong RAM; buffer xuống đĩa khi tách máy là việc để sau (mục 17).
    """

    def __init__(self, client: BackendClient | None, max_attempts: int = 20, on_result=None):
        self.client = client
        self.on_result = on_result  # gọi với (meta, phản hồi backend) sau khi gửi thành công
        self.q: queue.Queue[OutgoingEvent | None] = queue.Queue(maxsize=1000)
        self.max_attempts = max_attempts
        self.sent = 0
        self.failed = 0
        self._thread = threading.Thread(target=self._run, daemon=True, name="event-sender")
        self._thread.start()

    def submit(self, ev: OutgoingEvent) -> None:
        try:
            self.q.put_nowait(ev)
        except queue.Full:
            self.failed += 1
            log.error("Hàng đợi gửi event đầy, bỏ event %s", ev.meta["event_id"])

    def _run(self) -> None:
        while True:
            ev = self.q.get()
            if ev is None:
                return
            if self.client is None:
                self.sent += 1
                continue
            while True:
                try:
                    res = self.client.send_event(ev)
                    self.sent += 1
                    log.info(
                        "Đã gửi event %s (%s)%s",
                        ev.meta["event_id"],
                        ev.meta["face_status"],
                        "" if res.get("created") else " [trùng, bỏ qua]",
                    )
                    if self.on_result is not None:
                        try:
                            self.on_result(ev.meta, res)
                        except Exception:
                            log.exception("Lỗi xử lý kết quả event %s", ev.meta["event_id"])
                    break
                except ValueError as e:
                    self.failed += 1
                    log.error("%s", e)
                    break
                except httpx.HTTPError as e:
                    ev.attempts += 1
                    if ev.attempts >= self.max_attempts:
                        self.failed += 1
                        log.error("Bỏ event %s sau %d lần thử: %s", ev.meta["event_id"], ev.attempts, e)
                        break
                    wait = min(30.0, 0.5 * 2**ev.attempts)
                    log.warning("Gửi event lỗi (%s), thử lại sau %.1fs", e, wait)
                    time.sleep(wait)

    def close(self, timeout: float = 30.0) -> None:
        self.q.put(None)
        self._thread.join(timeout=timeout)
