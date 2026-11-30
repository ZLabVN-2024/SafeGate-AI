"""Cấu hình hệ thống, đọc từ biến môi trường (tiền tố CHECKIN_) hoặc file .env."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CHECKIN_", env_file=".env", extra="ignore")

    # Backend
    database_url: str = "postgresql+psycopg://checkin:checkin@localhost:5432/checkin"
    data_dir: Path = Path("data")
    jwt_secret: str = "change-me-in-production-please-32-bytes-min"
    jwt_expire_minutes: int = 12 * 60
    # Khóa dùng chung giữa gateway và backend (header X-Gateway-Key)
    gateway_api_key: str = "dev-gateway-key"

    # Model
    models_dir: Path = Path("models")
    face_model_pack: str = "buffalo_l"
    yolo_model: str = "yolo11n.pt"
    # Chế độ chốt (1 học sinh/lượt, 1 chốt/máy): model lớn hơn bắt xe tốt hơn. Chạy nhiều chốt trên một GPU
    # thì đặt lại yolo11n (đo trên RTX 3060 Laptop: 2 chốt YOLO11m còn 8,5 khung/giây, 3 chốt 4,7)
    lane_yolo_model: str = "yolo11m.pt"
    helmet_model: str = ""  # weights YOLO mũ bảo hiểm; trống = models/helmet.pt nếu có, không có thì unknown
    vehicle_cls_model: str = ""  # weights phân loại dáng xe máy; trống = models/vehicle_cls.pt nếu có
    vehicle_family_model: str = ""  # weights nhóm xe (xe đạp/xe điện/xe máy); trống = models/vehicle_family_cls.pt
    uniform_cls_model: str = ""  # weights phân loại đồng phục; trống = models/uniform_cls.pt nếu có
    onnx_providers: str = "CUDAExecutionProvider,CPUExecutionProvider"

    # Gateway
    api_url: str = "http://127.0.0.1:8000"
    gateway_id: str = "gw-01"
    preview_interval_s: float = 1.0  # gửi hình có khung nhận diện lên trang chủ web mỗi bao nhiêu giây; 0 = tắt
    preview_width: int = 960  # chiều rộng ảnh gửi lên web (trang giám sát toàn màn hình nên đặt 1280)
    gateway_fps: float = 8.0  # số khung xử lý mỗi giây (camera trên trang giám sát mượt hơn khi tăng, tốn GPU hơn)

    @property
    def evidence_dir(self) -> Path:
        return self.data_dir / "evidence"

    @property
    def enrollment_dir(self) -> Path:
        return self.data_dir / "enrollment"

    @property
    def vehicle_image_dir(self) -> Path:
        return self.data_dir / "vehicles"


@lru_cache
def get_settings() -> Settings:
    return Settings()
