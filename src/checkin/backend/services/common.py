"""Tiện ích dùng chung: insert theo dialect, audit log, pub/sub cho SSE, ảnh xem trước camera."""

import asyncio
import json
import logging
import threading
import time
from typing import Any

from sqlalchemy.orm import Session

from checkin.backend.models import AuditLog

log = logging.getLogger(__name__)


def dialect_insert(db: Session, table):
    """Trả về insert() hỗ trợ on_conflict_* theo dialect đang dùng (PostgreSQL hoặc SQLite)."""
    name = db.get_bind().dialect.name
    if name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    elif name == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:  # pragma: no cover
        raise RuntimeError(f"Dialect không hỗ trợ: {name}")
    return insert(table)


def audit(db: Session, user_id: int | None, action: str, object_type: str, object_id: Any = None, **detail):
    db.add(
        AuditLog(
            user_id=user_id,
            action=action,
            object_type=object_type,
            object_id=None if object_id is None else str(object_id),
            detail=detail,
        )
    )


class Broker:
    """Pub/sub trong tiến trình cho SSE dashboard (POC chạy một tiến trình API)."""

    def __init__(self) -> None:
        self._subs: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = set()
        self._lock = threading.Lock()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        with self._lock:
            self._subs.add((asyncio.get_running_loop(), q))
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        with self._lock:
            self._subs = {s for s in self._subs if s[1] is not q}

    def publish(self, kind: str, data: dict[str, Any]) -> None:
        msg = json.dumps({"type": kind, "data": data}, default=str, ensure_ascii=False)
        with self._lock:
            subs = list(self._subs)
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(_put, q, msg)
            except RuntimeError:  # loop đã đóng
                self.unsubscribe(q)


def _put(q: asyncio.Queue, msg: str) -> None:
    try:
        q.put_nowait(msg)
    except asyncio.QueueFull:
        log.warning("SSE client chậm, bỏ qua message")


broker = Broker()


class PreviewStore:
    """Ảnh xem trước mới nhất của mỗi camera (gateway gửi ~1 hình/giây) cho trang chủ; chỉ giữ trong RAM."""

    def __init__(self) -> None:
        self._items: dict[str, tuple[bytes, float, dict[str, Any], int]] = {}
        self._lock = threading.Lock()
        self._seq = 0

    def put(self, camera_id: str, jpeg: bytes, info: dict[str, Any]) -> dict[str, Any]:
        """Lưu ảnh mới nhất; trả về info của ảnh trước đó (để phát hiện trạm đổi trạng thái)."""
        with self._lock:
            self._seq += 1
            prev = self._items.get(camera_id)
            self._items[camera_id] = (jpeg, time.time(), info, self._seq)
        return prev[2] if prev else {}

    def get(self, camera_id: str, max_age_s: float = 10.0) -> tuple[bytes, float, dict[str, Any]] | None:
        """Trả về (jpeg, tuổi ảnh tính bằng giây, info); ảnh cũ hơn max_age_s coi như camera mất tín hiệu."""
        with self._lock:
            item = self._items.get(camera_id)
        if item is None or time.time() - item[1] > max_age_s:
            return None
        return item[0], time.time() - item[1], item[2]

    def latest(self, camera_id: str, max_age_s: float = 10.0) -> tuple[int, bytes] | None:
        """(số thứ tự, jpeg) của ảnh mới nhất cho luồng MJPEG; số thứ tự đổi khi có ảnh mới."""
        with self._lock:
            item = self._items.get(camera_id)
        if item is None or time.time() - item[1] > max_age_s:
            return None
        return item[3], item[0]


previews = PreviewStore()


class BarrierCommands:
    """Lệnh mở / đóng barrier bằng tay từ web, chờ trạm lấy ở heartbeat kế tiếp (~2 giây). Chỉ giữ trong RAM;
    lệnh quá 10 giây chưa ai lấy (trạm không chạy) thì bỏ, để trạm bật lại không tự mở barrier."""

    TTL_S = 10.0

    def __init__(self) -> None:
        self._items: dict[str, list[tuple[float, str]]] = {}
        self._lock = threading.Lock()

    def push(self, camera_id: str, action: str) -> None:
        with self._lock:
            self._items.setdefault(camera_id, []).append((time.monotonic(), action))

    def pop(self, camera_ids: list[str]) -> dict[str, list[str]]:
        now = time.monotonic()
        out: dict[str, list[str]] = {}
        with self._lock:
            for cid in camera_ids:
                cmds = [a for t, a in self._items.pop(cid, []) if now - t <= self.TTL_S]
                if cmds:
                    out[cid] = cmds
        return out


barrier_cmds = BarrierCommands()
