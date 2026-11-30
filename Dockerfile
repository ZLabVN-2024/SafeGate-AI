# Image cho backend (API + giao diện web) và worker. Gateway (camera, GPU) chạy trực tiếp trên máy ở chốt.
# Backend chỉ cần ONNX Runtime CPU để tính embedding khi đăng ký khuôn mặt, không cần PyTorch.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Lớp thư viện: chỉ build lại khi đổi danh sách thư viện
RUN pip install \
        "alembic>=1.13" "fastapi>=0.115" "httpx>=0.27" "numpy>=1.26,<3" "onnxruntime>=1.19" \
        "opencv-python-headless>=4.10" "psycopg[binary]>=3.2" "pydantic-settings>=2.4" "pyjwt>=2.9" \
        "python-multipart>=0.0.9" "sqlalchemy>=2.0.30" "tzdata>=2024.1" "uvicorn[standard]>=0.30" "openpyxl>=3.1" "uv_build>=0.12.23,<0.13.0"

# Lớp mã nguồn: sửa giao diện/code chỉ build lại từ đây (vài giây)
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-deps --no-build-isolation -e .

ENV CHECKIN_DATA_DIR=/app/data \
    CHECKIN_MODELS_DIR=/app/models \
    CHECKIN_ONNX_PROVIDERS=CPUExecutionProvider

EXPOSE 8000
CMD ["sh", "-c", "checkin init-db && checkin api --host 0.0.0.0 --port 8000"]
