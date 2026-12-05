# Cài SafeGate AI từ mã nguồn

Repo giữ mã nguồn, giao diện web, toàn bộ model qua Git LFS và 5 video demo. CSDL, thông tin
học sinh, ảnh đăng ký, ảnh bằng chứng, bộ dữ liệu train và `.env` không có trên Git.
Cài mới sẽ tạo CSDL trống; tự tạo tài khoản quản trị và đăng ký FaceID khi cần.

## 0. Tải model bằng Git LFS

Cài [Git LFS](https://git-lfs.com/) trước khi clone repo. Với repo đã clone, chạy:

```bash
git lfs install
git lfs pull
```

Các model pretrained, tùy chỉnh và backup nằm trong `models/` (khoảng 265 MiB).
GitHub lưu dung lượng LFS riêng với dung lượng Git. Ưu tiên clone thay vì tải ZIP,
vì ZIP có thể chỉ chứa pointer LFS. Hoàn tất bước này trước khi chạy Python hoặc Docker.

## 1. Chạy Python trên máy, PostgreSQL trong Docker

Cần Python 3.12 (uv có thể tự cài), [uv](https://docs.astral.sh/uv/), Docker Compose.
GPU NVIDIA là tùy chọn. Trên Linux cần thư viện OpenCV (`libgl1`, `libglib2.0-0`);
muốn phát loa bằng pyttsx3 thì cài thêm espeak/giọng đọc phù hợp.

Từ thư mục repo:

```bash
cp .env.example .env
```

Trên PowerShell dùng `Copy-Item .env.example .env`. Sửa `CHECKIN_JWT_SECRET` và
`CHECKIN_GATEWAY_API_KEY` thành hai chuỗi ngẫu nhiên riêng (lệnh tạo trong mẫu).
Giữ `.env` trên máy; không commit tệp này.

```bash
uv sync --locked --no-dev
docker compose up -d --wait postgres
uv run checkin init-db
uv run checkin create-user admin --password "MAT_KHAU_CUA_BAN" --role admin
uv run checkin seed-demo --camera-id lane-1 --source 0
```

Nếu thiếu model pretrained, `uv run checkin models` có thể tải lại InsightFace
buffalo_l và YOLO cho cả chế độ stream/chốt (cần Internet). Khi đã tải đủ bằng
Git LFS thì không cần chạy lệnh này.
Không cần bộ dữ liệu train để chạy. Máy chỉ dùng CPU có thể đặt
`CHECKIN_ONNX_PROVIDERS=CPUExecutionProvider` trong `.env`.

Trên Windows, script dưới đây tự tạo `.env` với khóa ngẫu nhiên nếu chưa có, cài
thư viện, bật riêng PostgreSQL, chạy migrations, tải model và tạo camera/lớp mẫu:

```powershell
powershell -ExecutionPolicy Bypass -File .\cai_dat.ps1
```

Sau đó tự tạo admin bằng lệnh `create-user` ở trên.

Mỗi lệnh chạy trong một terminal riêng:

```bash
uv run checkin api --port 8001
uv run checkin worker
uv run checkin gateway --camera lane-1 --mode lane --serve
```

Mở **http://127.0.0.1:8001**, đăng nhập bằng tài khoản vừa tạo. Trên trang **Giám sát**,
chọn webcam/RTSP hoặc tải `video test/demo1.mp4` (hay demo2/demo3) để chạy thử.
Muốn xem cửa sổ camera trực tiếp: thay `--serve` bằng `--show`.

## 2. Chạy toàn bộ bằng Docker trên Linux có GPU NVIDIA

Cần Docker Compose, driver NVIDIA và NVIDIA Container Toolkit. Tạo `.env`, thay
hai khóa như mục 1. Không dùng bản sao CSDL từ máy cũ.

```bash
mkdir -p data models
docker compose -f docker-compose.yml build api station
# Model đã được tải bằng git lfs pull ở mục 0; models/ được gắn chỉ đọc.
docker compose -f docker-compose.yml up -d postgres api worker
docker compose exec api checkin create-user admin --password "MAT_KHAU_CUA_BAN" --role admin
docker compose exec api checkin seed-demo --camera-id lane-1 --source 0
docker compose -f docker-compose.yml up -d station
```

API tự chạy migrations khi khởi động; nếu API chưa sẵn sàng ở lệnh `exec`, xem
`docker compose logs api` rồi chạy lại lệnh đó. Web ở **http://127.0.0.1:8001**.
Các container dùng UID/GID 1000 mặc định; thư mục `data/` cần cho UID này ghi được.
Model và dữ liệu lưu trên máy qua volume. Dừng bằng `docker compose down`;
khởi động lại bằng `docker compose -f docker-compose.yml up -d`.

Chế độ sửa code: bỏ `-f docker-compose.yml` để Compose tự đọc thêm file override,
gắn `src/` vào container và bật tự nạp lại API. Xem log trạm:
`docker compose logs -f station`.

## 3. Demo và dữ liệu tự tạo

- Video đầu vào: `video test/demo1.mp4`, `demo2.mp4`, `demo3.mp4`.
- Video giới thiệu/demo hoàn chỉnh: `video test/ket_qua_demo/`.
- Không cần backend để thử AI: xem [video test/README.md](video%20test/README.md).
- Muốn hiện tên học sinh: thêm học sinh và đăng ký FaceID qua giao diện.
- CSDL nằm trong Docker volume `pgdata`; ảnh, video tải lên, bằng chứng phát sinh
  trong `data/`. Chúng được `.gitignore` bỏ qua.

Hướng dẫn giao diện: [docs/HUONG_DAN_SU_DUNG.md](docs/HUONG_DAN_SU_DUNG.md).
Cấu hình, huấn luyện lại và đánh giá: [README.md](README.md).
