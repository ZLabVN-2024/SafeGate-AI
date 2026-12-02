"""Tạo bộ âm thanh cảnh báo cho trạm và trang Giám sát (src/checkin/backend/static/audio/*.wav).

Giọng đọc: Microsoft Edge neural TTS (cần mạng, `pip install edge-tts`), chỉ gửi các câu cố định bên dưới, không có tên
hay dữ liệu học sinh. Tiếng chuông: tự tổng hợp. Cần ffmpeg để chuyển sang WAV 24 kHz mono và chuẩn hóa âm lượng.

    python tools/audio/make_audio.py                 # tạo lại tất cả
    python tools/audio/make_audio.py --voice vi-VN-HoaiMyNeural   # giọng nữ (mặc định: giọng nam NamMinh)

Muốn đổi câu: sửa VOICE_LINES rồi chạy lại. Muốn dùng file thu âm riêng: ghi đè file .wav cùng tên (WAV PCM 16-bit).
"""

import argparse
import asyncio
import math
import struct
import subprocess
import tempfile
import wave
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "src" / "checkin" / "backend" / "static" / "audio"
RATE = 24000

# Tên file -> câu đọc. Thứ tự phát do checkin.audio.cues() quyết định.
VOICE_LINES = {
    "pass": "Hợp lệ. Mời bạn vào trường.",
    "staff": "Kính chào thầy cô. Mời thầy cô đi qua.",
    "unknown": "Chưa nhận diện được khuôn mặt. Mời bạn gặp thầy cô trực cổng.",
    "look_at_camera": "Mời bạn nhìn thẳng vào camera.",
    "fail_helmet": "Bạn chưa đội mũ bảo hiểm.",
    "fail_vehicle": "Phương tiện của bạn không đúng quy định.",
    "fail_uniform": "Bạn chưa mặc đúng đồng phục.",
    "violation": "Mời bạn gặp thầy cô trực cổng.",
}

# Tiếng chuông: (tần số Hz, thời điểm bắt đầu s); giống tiếng báo cũ trên trang Giám sát
CHIMES = {
    "chime_pass": [(880, 0.0), (1320, 0.12)],
    "chime_fail": [(440, 0.0), (330, 0.22), (440, 0.44), (330, 0.66)],
    "chime_info": [(660, 0.0)],
}


def write_chime(path: Path, notes: list[tuple[float, float]], amp: float = 0.35) -> None:
    length = max(t for _, t in notes) + 0.45
    n = int(length * RATE)
    buf = [0.0] * n
    for f, t0 in notes:
        start = int(t0 * RATE)
        for i in range(int(0.4 * RATE)):
            if start + i >= n:
                break
            t = i / RATE
            env = min(1.0, t / 0.02) * math.exp(-t * 9)  # vào nhanh, tắt dần như tiếng chuông
            buf[start + i] += amp * env * (math.sin(2 * math.pi * f * t) + 0.25 * math.sin(4 * math.pi * f * t))
    peak = max(1e-9, max(abs(x) for x in buf))
    scale = min(1.0, 0.9 / peak)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(x * scale * 32767)) for x in buf))


async def write_voice(path: Path, text: str, voice: str, rate: str) -> None:
    import edge_tts

    with tempfile.TemporaryDirectory() as td:
        mp3 = Path(td) / "v.mp3"
        for attempt in range(8):  # dịch vụ thỉnh thoảng không trả âm thanh: thử lại
            try:
                await asyncio.wait_for(edge_tts.Communicate(text, voice, rate=rate).save(str(mp3)), timeout=20)
                break
            except (edge_tts.exceptions.NoAudioReceived, TimeoutError, OSError):
                if attempt == 7:
                    raise
                await asyncio.sleep(1.5 * (attempt + 1))
        subprocess.run(
            [
                "ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3),
                # cắt khoảng lặng đầu/cuối, chuẩn hóa âm lượng để các câu to đều nhau
                "-af", "silenceremove=start_periods=1:start_threshold=-50dB,areverse,"
                "silenceremove=start_periods=1:start_threshold=-50dB,areverse,"
                "loudnorm=I=-16:TP=-1.5:LRA=11,"
                # rút khoảng nghỉ giữa hai câu (TTS để ~1 giây) xuống còn ~0,6 giây cho liền mạch
                "silenceremove=stop_periods=-1:stop_duration=0.3:stop_threshold=-45dB:stop_silence=0.3,"
                "apad=pad_dur=0.15",
                "-ar", str(RATE), "-ac", "1", "-c:a", "pcm_s16le", str(path),
            ],
            check=True,
        )  # fmt: skip


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", default="vi-VN-NamMinhNeural")
    ap.add_argument("--rate", default="+0%", help="tốc độ đọc, VD: -10%%")
    ap.add_argument("--only", nargs="*", help="chỉ tạo các câu này (tên file, không đuôi)")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for name, notes in CHIMES.items():
        write_chime(OUT / f"{name}.wav", notes)
        print("chuông", name, flush=True)
    only = set(args.only or VOICE_LINES)
    for name, text in VOICE_LINES.items():
        if name not in only:
            continue
        await write_voice(OUT / f"{name}.wav", text, args.voice, args.rate)
        print("giọng ", name, "-", text, flush=True)


if __name__ == "__main__":
    asyncio.run(main())
