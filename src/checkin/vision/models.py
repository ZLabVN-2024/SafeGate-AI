"""Tải model pretrained về thư mục models/."""

import logging
import shutil
import tempfile
import zipfile
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

FACE_PACKS = {
    "buffalo_l": "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip",
    "buffalo_s": "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_s.zip",
}


def download_face_pack(models_dir: Path, pack: str) -> Path:
    target = models_dir / pack
    if any(target.glob("*.onnx")):
        log.info("Model %s đã có tại %s", pack, target)
        return target
    url = FACE_PACKS[pack]
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        zip_path = Path(tmp) / f"{pack}.zip"
        log.info("Tải %s ...", url)
        with httpx.stream("GET", url, follow_redirects=True, timeout=600) as r:
            r.raise_for_status()
            with open(zip_path, "wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
        with zipfile.ZipFile(zip_path) as z:
            for name in z.namelist():
                if Path(name).name.startswith(("det_", "w600k_")):
                    with z.open(name) as src, open(target / Path(name).name, "wb") as dst:
                        shutil.copyfileobj(src, dst)
    log.info("Đã lưu model vào %s", target)
    return target


def download_yolo(models_dir: Path, name: str) -> Path:
    """Ultralytics tự tải weights theo tên; gọi trước để không phải đợi lúc chạy gateway."""
    from ultralytics import YOLO

    models_dir.mkdir(parents=True, exist_ok=True)
    path = models_dir / name
    if not path.exists():
        YOLO(name)  # tải về thư mục hiện tại
        if Path(name).exists():
            shutil.move(name, path)
    return path
