"""Phát loa bằng SAPI (Windows) / espeak (Linux) qua pyttsx3; ưu tiên giọng tiếng Việt nếu có."""

import logging
import queue
import threading

log = logging.getLogger(__name__)


class TTS:
    def __init__(self) -> None:
        self._engine = None
        self._lock = threading.Lock()

    def say(self, text: str, rate: int = 170) -> None:
        with self._lock:
            if self._engine is None:
                import pyttsx3

                self._engine = pyttsx3.init()
                for v in self._engine.getProperty("voices"):
                    if "vi" in (v.id or "").lower() or "viet" in (v.name or "").lower():
                        self._engine.setProperty("voice", v.id)
                        break
            self._engine.setProperty("rate", rate)
            self._engine.say(text)
            self._engine.runAndWait()


class BackgroundSpeaker:
    """Loa tại chốt: đọc ở luồng nền để không chặn camera; câu cũ chưa kịp đọc thì bỏ (chỉ giữ câu mới nhất)."""

    def __init__(self, rate: int = 170, tts: TTS | None = None):
        self.rate = rate
        self.tts = tts or TTS()
        self.q: queue.Queue[str | None] = queue.Queue(maxsize=2)
        self._thread = threading.Thread(target=self._run, daemon=True, name="lane-speaker")
        self._thread.start()

    def __call__(self, text: str) -> None:
        while True:
            try:
                self.q.put_nowait(text)
                return
            except queue.Full:
                try:
                    self.q.get_nowait()
                except queue.Empty:
                    pass

    def _run(self) -> None:
        while (text := self.q.get()) is not None:
            try:
                self.tts.say(text, self.rate)
            except Exception:
                log.exception("Lỗi phát loa")

    def close(self) -> None:
        self(None)  # type: ignore[arg-type]
