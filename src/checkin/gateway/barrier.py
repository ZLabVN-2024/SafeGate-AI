"""Điều khiển barrier qua cổng USB serial (ESP32).

Trạm gửi một dòng lệnh xuống ESP32: mặc định "/o" để mở, "/close" để đóng.

Chu trình một lượt (chế độ chốt):
  nhận diện hợp lệ -> gửi lệnh mở -> người đi khỏi chốt (hết trạng thái "leaving") -> chờ close_delay_s -> gửi lệnh đóng.
  Không hợp lệ (vi phạm mũ / phương tiện, chưa nhận diện) -> gửi lệnh đóng ngay. Vi phạm đồng phục vẫn mở.
Kết luận lấy từ backend (có xét xe đã đăng ký); backend chậm quá fallback_s thì dùng kết quả tự tính tại trạm.

Cấu hình nằm trong camera.config["barrier"], đổi trên trang Giám sát và tới trạm qua heartbeat.
"""

import logging
import os
import queue
import sys
import threading
import time
from typing import Any

from checkin.rules import barrier_allows

log = logging.getLogger(__name__)

BARRIER_DEFAULTS: dict[str, Any] = {
    "enabled": False,
    "port": "auto",  # "auto": cổng USB serial đầu tiên tìm thấy; hoặc /dev/ttyUSB0, /dev/ttyACM0, COM3...
    "baud": 115200,
    "open_cmd": "/o",
    "close_cmd": "/close",
    "eol": "lf",  # ký tự kết thúc dòng: lf (\n) | crlf (\r\n) | none
    "close_delay_s": 3.0,  # người đi khỏi chốt bao lâu thì đóng
    "max_open_s": 60.0,  # mở lâu nhất (an toàn khi người đứng lại trong chốt)
    "manual_open_s": 10.0,  # mở tay trên web: tự đóng sau bao lâu
    "block_unknown": False,  # mũ / phương tiện "chưa rõ" cũng không mở
    "boot_wait_s": 2.0,  # ESP32 thường khởi động lại khi mở cổng serial: chờ trước lệnh đầu tiên
    "fallback_s": 2.5,  # chờ kết luận backend tối đa bao lâu rồi dùng kết quả tại trạm
}
EOL = {"lf": "\n", "crlf": "\r\n", "none": ""}
RECONNECT_S = 3.0


def list_serial_ports() -> list[dict]:
    """Cổng serial USB đang cắm vào trạm: [{"device", "description"}]."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    out = []
    for p in list_ports.comports():
        usb = "USB" in (p.hwid or "") or p.device.startswith(("/dev/ttyUSB", "/dev/ttyACM"))
        if sys.platform.startswith("linux") and not usb:
            continue  # bỏ /dev/ttyS* của mainboard
        desc = p.description if p.description and p.description != "n/a" else (p.product or "")
        out.append({"device": p.device, "description": desc, "usb": usb})
    return sorted(out, key=lambda p: (not p["usb"], p["device"]))


def normalize_config(cfg: dict | None) -> dict:
    """Ghép cấu hình người dùng với mặc định, ép kiểu (dùng chung cho backend và trạm)."""
    c = {**BARRIER_DEFAULTS, **{k: v for k, v in (cfg or {}).items() if k in BARRIER_DEFAULTS}}
    c["enabled"] = bool(c["enabled"])
    c["block_unknown"] = bool(c["block_unknown"])
    c["port"] = str(c["port"] or "auto").strip() or "auto"
    c["baud"] = int(c["baud"])
    c["open_cmd"] = str(c["open_cmd"])
    c["close_cmd"] = str(c["close_cmd"])
    c["eol"] = c["eol"] if c["eol"] in EOL else "lf"
    for k in ("close_delay_s", "max_open_s", "manual_open_s", "boot_wait_s", "fallback_s"):
        c[k] = max(0.0, float(c[k]))
    return c


class _SerialLink(threading.Thread):
    """Giữ kết nối serial lâu dài (mở lại cổng sẽ làm ESP32 khởi động lại), tự kết nối lại khi rút cáp."""

    def __init__(self, owner: "BarrierController"):
        super().__init__(daemon=True, name="barrier-serial")
        self.owner = owner
        self.q: queue.Queue[str | None] = queue.Queue(maxsize=50)
        self.ser = None
        self.port: str | None = None
        self.key: tuple | None = None
        self.error: str | None = None
        self.ready_at = 0.0
        self._next_try = 0.0

    def send(self, line: str) -> None:
        try:
            self.q.put_nowait(line)
        except queue.Full:
            log.warning("Hàng đợi lệnh barrier đầy, bỏ lệnh %r", line)

    def _close(self) -> None:
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser, self.port = None, None

    def _connect(self, cfg: dict) -> bool:
        key = (cfg["port"], cfg["baud"])
        if self.ser is not None and self.key == key:
            return True
        self._close()
        self.key = key
        if time.monotonic() < self._next_try:
            return False
        self._next_try = time.monotonic() + RECONNECT_S
        try:
            import serial
        except ImportError:
            self.error = "Trạm chưa cài pyserial (pip install pyserial)"
            return False
        port = cfg["port"]
        if port == "auto":
            ports = [p for p in list_serial_ports() if p["usb"]]
            if not ports:
                self.error = "Không thấy cổng USB serial nào (ESP32 đã cắm chưa?)"
                return False
            port = ports[0]["device"]
        try:
            s = serial.Serial()
            s.port, s.baudrate, s.timeout, s.write_timeout = port, cfg["baud"], 0, 1.0
            s.dtr = False  # hạn chế kéo chân EN/IO0 của ESP32 (không reset, không vào chế độ nạp code)
            s.rts = False
            s.open()
        except Exception as e:
            self.error = f"Không mở được {port}: {e}"
            return False
        self.ser, self.port, self.error = s, port, None
        self.ready_at = time.monotonic() + cfg["boot_wait_s"]
        log.info("Barrier: đã kết nối %s @ %d", port, cfg["baud"])
        return True

    def _lost(self, why: str) -> None:
        """Mất cổng (rút cáp, ESP32 khởi động lại đổi tên cổng...): đóng để lần sau kết nối lại ngay."""
        self.error = why
        log.warning("Barrier: %s", why)
        self._close()
        self._next_try = 0.0

    def _step(self, line: str) -> None:
        cfg = self.owner.cfg
        if not cfg["enabled"]:
            self._close()
            self.error = None
            return
        # Cổng đang dùng đã biến mất (ví dụ /dev/ttyUSB0 -> /dev/ttyUSB1 sau khi cắm lại)
        if self.ser is not None and self.port.startswith("/dev/") and not os.path.exists(self.port):
            self._lost(f"Đã rút {self.port}")
        if line:
            self._next_try = 0.0  # có lệnh thật: thử kết nối ngay, không chờ nhịp 3 giây
        if not self._connect(cfg):
            if line:
                log.warning("Barrier: bỏ lệnh %r (%s)", line.strip(), self.error)
            return
        try:  # đọc bỏ dữ liệu ESP32 gửi lên (log) để bộ đệm không đầy
            n = self.ser.in_waiting
            if n:
                data = self.ser.read(n).decode(errors="replace").strip()
                if data:
                    log.debug("ESP32: %s", data)
        except Exception as e:
            self._lost(f"Mất kết nối {self.port}: {e}")
            return
        if not line:
            return
        for attempt in (1, 2):  # lỗi lần đầu: kết nối lại rồi gửi lại một lần
            wait = self.ready_at - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                self.ser.write(line.encode())
                self.ser.flush()
                log.info("Barrier: gửi %r tới %s", line, self.port)
                return
            except Exception as e:
                self._lost(f"Mất kết nối {self.port}: {e}")
                if attempt == 2 or not self._connect(cfg):
                    log.warning("Barrier: bỏ lệnh %r (%s)", line.strip(), self.error)
                    return

    def run(self) -> None:
        while True:
            try:
                line = self.q.get(timeout=1.0)
            except queue.Empty:
                line = ""
            if line is None:
                self._close()
                return
            try:
                self._step(line)
            except Exception as e:  # luồng serial không bao giờ được chết: lỗi gì cũng đóng cổng rồi thử lại
                log.exception("Barrier: lỗi luồng serial")
                self._lost(f"Lỗi cổng serial: {e}")

    def stop(self) -> None:
        self.q.put(None)


class BarrierController:
    """Quyết định mở / đóng barrier theo kết quả từng lượt và trạng thái chốt; gửi lệnh qua _SerialLink."""

    def __init__(self, cfg: dict | None = None):
        self.cfg = normalize_config(cfg)
        self._lock = threading.Lock()
        self.state = "closed"  # trạng thái theo lệnh đã gửi: open | closed
        self.open_at = 0.0
        self.manual = False
        self.gone_since: float | None = None
        self.blocked_visits: set = set()
        self.pending: dict[str, tuple[Any, dict, float]] = {}  # event_id -> (visit, kết quả tại trạm, hạn chờ)
        self.last: dict = {}  # lệnh gần nhất cho trang giám sát
        self._ports: list[dict] = []
        self._ports_t = 0.0
        self.lane_state: str | None = None  # trạng thái chốt mới nhất (main loop cập nhật); None: không phát nguồn
        self._stop = threading.Event()
        self.link = _SerialLink(self)
        self.link.start()
        self._ticker = threading.Thread(target=self._tick_loop, daemon=True, name="barrier-tick")
        self._ticker.start()
        if self.cfg["enabled"]:
            self._send("close", "khởi động trạm")

    # ---------- cấu hình / trạng thái ----------

    def configure(self, cfg: dict | None) -> None:
        new = normalize_config(cfg)
        if new == self.cfg:
            return
        was = self.cfg["enabled"]
        self.cfg = new
        log.info("Barrier: cấu hình mới %s", new)
        if new["enabled"] and not was:
            self._send("close", "bật điều khiển barrier")
        else:
            self.link.send("")  # đánh thức luồng serial để kết nối lại theo cổng / baud mới

    def status(self) -> dict:
        now = time.monotonic()
        if now - self._ports_t > 5.0:
            self._ports, self._ports_t = list_serial_ports(), now
        return {
            "enabled": self.cfg["enabled"],
            "connected": self.link.ser is not None,
            "port": self.link.port,
            "error": self.link.error if self.cfg["enabled"] else None,
            "state": self.state,
            "manual": self.manual,
            "last": self.last,
            "ports": self._ports,
        }

    # ---------- lệnh ----------

    def _send(self, action: str, reason: str) -> None:
        cmd = self.cfg["open_cmd"] if action == "open" else self.cfg["close_cmd"]
        self.state = "open" if action == "open" else "closed"
        self.last = {"action": action, "cmd": cmd, "reason": reason, "at": time.time()}
        log.info("Barrier: %s (%s)", "MỞ" if action == "open" else "ĐÓNG", reason)
        if self.cfg["enabled"]:
            self.link.send(cmd + EOL[self.cfg["eol"]])

    def _open(self, reason: str, manual: bool = False) -> None:
        self.open_at, self.manual, self.gone_since = time.monotonic(), manual, None
        if self.state != "open" or manual:
            self._send("open", reason)
        else:
            self.last = {**self.last, "reason": reason, "at": time.time()}  # đang mở: chỉ gia hạn

    def manual_command(self, action: str) -> None:
        """Mở / đóng tay từ trang web (mở tay tự đóng sau manual_open_s)."""
        with self._lock:
            if action == "open":
                self._open("mở tay trên web", manual=True)
            else:
                self.manual = False
                self._send("close", "đóng tay trên web")

    # ---------- theo lượt nhận diện ----------

    def _decide(self, visit: Any, event: dict, source: str) -> None:
        ok, why = barrier_allows(event, self.cfg["block_unknown"])
        who = (event.get("person") or {}).get("full_name") or "?"
        if not ok:
            self.blocked_visits.add(visit)  # xe chở nhiều người: một người vi phạm thì cả lượt không mở
            self.manual = False
            self._send("close", f"{why} · {who} ({source})")
        elif visit not in self.blocked_visits:
            self._open(f"{why} · {who} ({source})")

    def on_decision(self, event_id: str, visit: Any, local_event: dict) -> None:
        """Có lượt mới tại trạm. Thầy cô / nhân viên mở ngay; còn lại chờ kết luận backend (hết hạn thì dùng local)."""
        with self._lock:
            if len(self.blocked_visits) > 100:
                self.blocked_visits = {visit}
            if local_event.get("exempt"):
                self._decide(visit, local_event, "trạm")
                return
            self.pending[event_id] = (visit, local_event, time.monotonic() + self.cfg["fallback_s"])

    def on_result(self, event_id: str, event: dict) -> None:
        """Kết luận chính thức từ backend."""
        with self._lock:
            item = self.pending.pop(event_id, None)
            if item is not None:
                self._decide(item[0], event, "backend")

    def _tick_loop(self) -> None:
        while not self._stop.wait(0.1):
            try:
                self.tick(self.lane_state)
            except Exception:
                log.exception("Lỗi chu trình barrier")

    def tick(self, lane_state: str | None) -> None:
        """Chạy 10 lần/giây: hết hạn chờ backend, đóng khi người đã đi khỏi chốt."""
        now = time.monotonic()
        with self._lock:
            for eid, (visit, local, deadline) in list(self.pending.items()):
                if now >= deadline:
                    del self.pending[eid]
                    self._decide(visit, local, "trạm, backend chậm")
            if self.state != "open":
                return
            if self.manual:
                if now - self.open_at >= self.cfg["manual_open_s"]:
                    self._send("close", "hết thời gian mở tay")
                return
            if now - self.open_at >= self.cfg["max_open_s"]:
                self._send("close", "mở quá lâu")
                return
            if lane_state == "leaving":  # người vừa kiểm tra còn trong chốt
                self.gone_since = None
                return
            self.gone_since = self.gone_since if self.gone_since is not None else now
            if now - self.gone_since >= self.cfg["close_delay_s"]:
                self._send("close", f"người đã đi khỏi {self.cfg['close_delay_s']:g} giây")

    def reset(self, reason: str) -> None:
        """Đổi / dừng nguồn video: đóng barrier, bỏ các lượt đang chờ."""
        with self._lock:
            self.pending.clear()
            self.blocked_visits.clear()
            if self.state == "open":
                self.manual = False
                self._send("close", reason)

    def close(self) -> None:
        self._stop.set()
        self.reset("dừng trạm")
        time.sleep(0.2)
        self.link.stop()
        self.link.join(timeout=2.0)
