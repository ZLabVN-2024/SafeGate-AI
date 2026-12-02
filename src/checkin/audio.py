"""Âm thanh cảnh báo thu sẵn (static/audio/*.wav): chọn chuỗi file theo kết quả lượt qua cổng và phát ở luồng nền.

Trang Giám sát (app.js, hàm audioCues) dùng cùng quy tắc chọn file như cues() bên dưới.
"""

import logging
import platform
import queue
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

AUDIO_DIR = Path(__file__).resolve().parent / "backend" / "static" / "audio"
VIOLATION_ORDER = ("helmet", "vehicle", "uniform")


MERGE_WINDOW_S = 0.5  # xe chở nhiều người: chờ kết quả các người cùng lượt xe rồi thông báo một lần


def cues(event: dict[str, Any], detail: bool = True) -> list[str]:
    """Tên các file cần phát (không đuôi) cho kết quả một người (xem cues_many).

    - Thầy cô / nhân viên: chuông đạt + "Kính chào thầy cô. Mời thầy cô đi qua".
    - Chưa nhận diện: chuông thông báo + "Chưa nhận diện được…".
    - Có vi phạm: chuông cảnh báo + từng lỗi (mũ, phương tiện, đồng phục) nếu detail, rồi "Mời bạn gặp thầy cô trực cổng".
    - Còn lại (đạt, kể cả tiêu chí "chưa rõ" không chặn): chuông đạt + "Hợp lệ. Mời bạn vào trường".
    """
    return cues_many([event], detail)


def cues_many(events: list[dict[str, Any]], detail: bool = True) -> list[str]:
    """Một thông báo cho cả lượt xe (một hoặc nhiều người), ưu tiên: vi phạm > chưa nhận diện > hợp lệ > thầy cô.

    Vi phạm đọc gộp các lỗi của mọi người trên xe, mỗi lỗi một lần.
    """
    from checkin.rules import is_exempt

    fails: set[str] = set()
    unknown = student = False
    for ev in events:
        person = ev.get("person")
        if person is None:
            unknown = True
        elif not (ev.get("exempt") or is_exempt(person.get("person_type"))):
            student = True
            fails |= {v.get("violation_type") for v in ev.get("violations") or [] if v.get("result") == "fail"}
    if fails:
        specific = [f"fail_{t}" for t in VIOLATION_ORDER if t in fails] if detail else []
        return ["chime_fail", *specific, "violation"]
    if unknown:
        return ["chime_info", "unknown"]
    if student:
        return ["chime_pass", "pass"]
    return ["chime_pass", "staff"]


def _linux_player() -> list[str] | None:
    for cmd in (["paplay"], ["pw-play"], ["aplay", "-q"], ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"]):
        if shutil.which(cmd[0]):
            return cmd
    return None


class CuePlayer:
    """Phát chuỗi file WAV ở luồng nền. Lượt mới đến khi lượt cũ chưa phát xong thì bỏ phần còn lại của lượt cũ."""

    def __init__(self, audio_dir: Path = AUDIO_DIR):
        self.audio_dir = audio_dir
        self.q: queue.Queue[list[str] | None] = queue.Queue(maxsize=2)
        self._system = platform.system()
        self._cmd = None if self._system in ("Windows", "Darwin") else _linux_player()
        if self._system == "Darwin":
            self._cmd = ["afplay"]
        self.available = self._system == "Windows" or self._cmd is not None
        if not self.available:
            log.warning("Không tìm thấy trình phát âm thanh (paplay / aplay / ffplay): tắt âm thanh cảnh báo tại trạm")
        self._thread = threading.Thread(target=self._run, daemon=True, name="lane-audio")
        self._thread.start()

    def __call__(self, names: list[str]) -> None:
        if not self.available or not names:
            return
        while True:
            try:
                self.q.put_nowait(names)
                return
            except queue.Full:
                try:
                    self.q.get_nowait()
                except queue.Empty:
                    pass

    def _play(self, path: Path) -> None:
        if self._system == "Windows":
            import winsound

            winsound.PlaySound(str(path), winsound.SND_FILENAME)
        else:
            subprocess.run([*self._cmd, str(path)], check=False, timeout=15, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)  # fmt: skip

    def _run(self) -> None:
        while (names := self.q.get()) is not None:
            for name in names:
                if not self.q.empty():
                    break  # đã có lượt mới: không đọc tiếp lượt cũ
                path = self.audio_dir / f"{name}.wav"
                if not path.is_file():
                    log.warning("Thiếu file âm thanh %s", path)
                    continue
                try:
                    self._play(path)
                except Exception:
                    log.exception("Lỗi phát âm thanh %s", path.name)

    def close(self) -> None:
        self.q.put(None)
