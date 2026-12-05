# Hệ thống điểm danh học sinh tại cổng trường (POC)

Camera trước cổng nhận diện khuôn mặt học sinh đi **vào**, ghi nhận có mặt, kiểm tra phương tiện / mũ bảo hiểm /
đồng phục (mỗi loại `pass` / `fail` / `unknown` độc lập), lưu ảnh bằng chứng, đẩy realtime lên dashboard và phát loa.

```text
VideoSource (webcam / file / RTSP)
  -> Gateway (checkin gateway), một trong hai chế độ:
       stream: YOLO + ByteTrack -> hướng vào -> SCRFD/ArcFace top-k -> ghép người-xe-mũ -> chống trùng
       lane:   chốt có thanh chắn, 1 học sinh/lượt: dừng trước thanh chắn -> chụp loạt -> mặt/xe/mũ/đồng phục
               -> loa tại chốt đọc kết quả backend trả về
     -> ảnh/clip bằng chứng
  -> HTTP (event_id, idempotent) -> Backend FastAPI + PostgreSQL (checkin api)
     -> luật nghiệp vụ, daily_attendance, SSE dashboard, bảng jobs -> Worker (checkin worker): TTS, dọn dữ liệu
```

Hướng dẫn thao tác trên dashboard cho nhà trường: [`docs/HUONG_DAN_SU_DUNG.md`](docs/HUONG_DAN_SU_DUNG.md).

## Bản mã nguồn trên GitHub

Repo gồm mã nguồn, giao diện, cấu hình chạy, toàn bộ model (pretrained, tùy chỉnh,
backup) qua **Git LFS** và **5 video demo**.
Không kèm CSDL, danh sách học sinh, ảnh đăng ký, ảnh bằng chứng, dữ liệu huấn luyện,
hoặc khóa trong `.env`. Các tệp gốc trên máy được giữ nguyên và bỏ qua
bởi `.gitignore`.

**Cài mới từ CSDL trống:** xem [CAI_DAT.md](CAI_DAT.md). Cài Git LFS rồi chạy
`git lfs install` và `git lfs pull` để tải toàn bộ model trong [models/](models/README.md).
Lệnh `uv run checkin models` chỉ cần khi muốn tải lại model pretrained bị thiếu.
Video xem trước và đầu vào chạy thử: [video test/](video%20test/README.md).
Chưa đăng ký FaceID thì kết quả khuôn mặt sẽ là chưa nhận diện.

## Thành phần

| Thư mục | Nội dung |
|---|---|
| `src/checkin/backend/` | FastAPI: models (schema mục 12), migrations Alembic, auth/phân quyền, routers, services, worker, dashboard tĩnh |
| `src/checkin/gateway/` | Edge gateway: `VideoSource`, detector YOLO, tracking/hướng vào, gallery trong RAM, pipeline, client gửi event |
| `src/checkin/vision/` | Nhận diện khuôn mặt (SCRFD + ArcFace pretrained InsightFace qua ONNX Runtime), kiểm tra chất lượng ảnh |
| `src/checkin/rules.py` | Bộ luật nghiệp vụ thuần (đối chiếu xe đăng ký, mũ, đồng phục) + cấu hình mặc định |
| `src/checkin/eval/` | Đánh giá replay so với ground truth |

## Cài đặt

Yêu cầu: [uv](https://docs.astral.sh/uv/), Docker (cho PostgreSQL). GPU NVIDIA là tùy chọn (CPU vẫn chạy được, chậm hơn).

```powershell
git lfs install
git lfs pull                             # tải trọng số model từ Git LFS
uv sync                                  # Python 3.12 + thư viện (torch CUDA 12.6, onnxruntime-gpu)
docker compose up -d --wait postgres     # chỉ bật PostgreSQL 16 tại localhost:5432
copy .env.example .env                   # chỉnh CHECKIN_JWT_SECRET, CHECKIN_GATEWAY_API_KEY
uv run checkin init-db                   # tạo schema (alembic upgrade head)
uv run checkin models                    # tùy chọn: tải lại pretrained bị thiếu
uv run checkin create-user admin --password <mat-khau> --role admin
uv run checkin seed-demo --camera-id cam-01 --source 0   # camera webcam 0 + vài lớp mẫu
```

> Driver NVIDIA cần hỗ trợ CUDA 12.x. `onnxruntime-gpu` được ghim `<1.24` vì bản mới hơn cần CUDA 13;
> DLL CUDA/cuDNN được dùng chung với PyTorch.

## Chạy

Ba tiến trình (mỗi lệnh một terminal):

```powershell
uv run checkin api --port 8001           # backend + dashboard: http://127.0.0.1:8001
uv run checkin worker                    # TTS, dọn bằng chứng quá hạn
uv run checkin gateway --camera cam-01 --show      # nguồn lấy từ cấu hình camera (webcam 0)
```

Tùy chọn gateway:

- `--source video.mp4` / `--source rtsp://...` / `--source 1`: ghi đè nguồn video.
- `--fast`: replay file nhanh nhất có thể (không theo FPS gốc); mặc định chạy theo thời gian thực.
- `--output events.jsonl`: ghi từng event ra file (dùng cho đánh giá).
- `--no-send`: dùng gallery/cấu hình từ backend nhưng không ghi event; `--dry-run`: không cần backend.

### Thử bằng webcam

1. Dashboard → **Học sinh & đăng ký** → thêm người → **Bật webcam** → chụp 3-5 ảnh (nhìn thẳng, hơi quay trái/phải).
   Mỗi ảnh được kiểm tra chất lượng (cỡ mặt, độ nét, độ sáng, góc mặt, nhiều mặt); chỉ ảnh đạt mới được đăng ký.
   Hoặc đăng ký hàng loạt: `uv run checkin enroll-dir anh_dang_ky/` với cấu trúc `<mã>__<Họ tên>/*.jpg`.
2. Gateway tự nhận `gallery_version` mới trong vài giây (hoặc bấm **Đồng bộ ngay** ở trang **Đồng bộ**).
3. Đi từ xa tiến lại gần webcam. Khi ngồi cố định trước máy (không có chuyển động tiến lại), đặt cấu hình camera
   `"require_approach": false` ở trang **Lớp & camera** để bỏ điều kiện hướng vào khi thử.

### Chế độ chốt (lane)

Bố trí: mỗi làn xe có một chốt với thanh chắn; camera gắn trên chốt bên phải làn, cao 1,5-1,8 m, nhìn ngang làn.
Học sinh (đi xe hoặc đi bộ) dừng trước thanh chắn, quay mặt về camera; hệ thống chụp, nhận diện và **chỉ thông báo**
(không điều khiển thanh chắn). Mỗi chốt chạy một tiến trình gateway riêng:

```powershell
uv run checkin gateway --camera lane-1 --mode lane --show
```

Chốt dùng **YOLO11m** để phát hiện người / xe (`CHECKIN_LANE_YOLO_MODEL`, mặc định `yolo11m.pt`; chế độ quét dòng người
vẫn dùng `yolo11n.pt`). Đo trên RTX 3060 Laptop, chạy song song nhiều chốt trên một GPU (cần >= 8 khung/giây mỗi chốt):

| Số chốt / máy | YOLO11n (khung/giây mỗi chốt) | YOLO11m |
|---|---|---|
| 1 | 19,9 | 17,7 |
| 2 | 18,8 | 8,5 |
| 3 | 14,6 | 4,7 |
| 4 | 10,7 | 2,9 |

Một chốt / máy thì dùng YOLO11m; nhiều chốt trên một máy thì đặt `CHECKIN_LANE_YOLO_MODEL=yolo11n.pt`.

Hoặc đặt `"mode": "lane"` trong cấu hình camera (trang **Lớp & camera**) để khỏi truyền `--mode`.

Luồng một lượt: `idle` -> có người đủ lớn trong vùng chốt -> **đứng yên** `still_s` giây (hoặc đã có mặt
`moving_capture_s` giây dù chưa dừng: học sinh đi qua không dừng vẫn được ghi, đánh dấu `stopped = false`) -> **chụp
loạt** `capture_s` giây (gom mặt, xe, mũ, đồng phục qua nhiều khung) -> chưa thấy rõ mặt thì loa nhắc "Mời bạn nhìn
vào camera" và chờ thêm `face_wait_s` giây -> gửi event -> loa tại chốt đọc kết quả (chào / mời gặp nhân viên / chưa
nhận diện) -> chờ học sinh **đi khỏi** `leave_s` giây mới nhận lượt mới. Học sinh đi khỏi khi chưa thấy mặt vẫn được
ghi (khuôn mặt "Chưa rõ").

- **Xe chở nhiều người**: người có thân dưới chồng lên cùng chiếc xe (thấy ở >= `min_rider_frames` khung, tối đa
  `max_riders`) là một lượt riêng: nhận diện mặt, mũ, đồng phục từng người, dùng chung loại xe; cả hai đều được điểm
  danh. Ai thuộc lượt nào dựa vào mã theo dõi của ByteTrack (người lớn nhất đổi qua lại giữa người lái và người ngồi
  sau không bị tách lượt; học sinh kế tiếp dừng đúng chỗ đó có mã mới nên không bị nhầm là người cũ).
- Màn hình chốt (`--show` / `--record`): bảng kết quả tiếng Việt từng người (phương tiện, mũ, đồng phục, kết luận);
  có học sinh mới vào thì hiện "Đang kiểm tra...". Chạy không có backend thì tự áp luật để xem trước ("dự kiến");
  `--policy '{"uniform_check_enabled": true}'` ghi đè luật khi chạy thử.

- Xe được ghép theo phần thân dưới của học sinh (camera nhìn ngang nên xe rộng hơn người); xe dựng xa bị bỏ qua.
  Không có xe -> đi bộ.
- Loa của chốt chạy ngay trên máy gateway (pyttsx3); backend **không** đọc loa trung tâm cho camera `mode = lane`.
  Nội dung loa: `tts_messages.welcome`, `violation`, `look_at_camera`, `unknown` (trang **Cấu hình luật**).
- Thử không cần backend: `--dry-run --source video.mp4 --record out.mp4` (chỉ có kết quả khuôn mặt, chưa có luật).
- Thử trên 4 video quay tại cổng (`eval_out/final_test/`, 13 lượt, 21 người, có xe chở 2 người, xe đạp, đi bộ, người
  không đội mũ): đủ 13 lượt / 21 người, không tách / gộp nhầm lượt; loại xe đúng ở các lượt có xe điện và xe đạp, trừ một
  xe điện ra "chưa rõ" (0,58); mũ: 2 người không đội mũ đều ra "không đội", những người còn lại ra "có đội".

Cấu hình camera cho chế độ chốt (`cameras.config`):

| Khóa | Mặc định | Ý nghĩa |
|---|---|---|
| `mode` | `stream` | `lane` để chạy chế độ chốt |
| `roi` | `[0, 0, 1, 1]` | Vùng chốt trong ảnh (tỉ lệ x1, y1, x2, y2); tâm người phải nằm trong vùng |
| `min_person_frac` | 0.3 | Chiều cao người / chiều cao ảnh tối thiểu (bỏ người ở xa, ở làn bên cạnh) |
| `still_s` | 0.6 | Đứng yên bao lâu thì bắt đầu chụp |
| `capture_s` | 1.5 | Thời gian chụp loạt |
| `face_wait_s` | 4.0 | Chờ thêm sau khi nhắc nhìn camera |
| `leave_s` | 1.0 | Vắng bao lâu thì coi là đã đi khỏi |
| `moving_capture_s` | 1.0 | Có mặt bao lâu thì chụp luôn dù chưa dừng |
| `min_face_px` | 60 | Cỡ mặt tối thiểu (px) |

### Cấu hình

- Biến môi trường `CHECKIN_*` (xem `.env.example`): DB, thư mục dữ liệu, khóa gateway, model.
- Cấu hình luật (`policy_config`, trang **Cấu hình luật**): ngưỡng nhận diện, cửa sổ chống trùng, bảng tương thích xe,
  nhóm xe phải đội mũ, dung tích xe máy tối đa, thời hạn lưu bằng chứng, bật clip, bật loa. Mỗi lần lưu tăng `rule_version`.
- Cấu hình camera (`cameras.config`): `approach_ratio` (mặc định 1.3), `approach_min_frames` (5), `require_approach`,
  `min_face_samples` (3), `max_wait_s` (2.5), `min_face_px` (40).

## Phân loại dáng xe máy (Cub 50cc / xe máy thường)

```powershell
uv run checkin train-vehicle --data C:\Users\<bạn>\Downloads\motorcycle.v3i.folder.zip
```

- Dữ liệu dạng Roboflow "Folder Structure" (`<split>/<lớp>/*.jpg`, zip hoặc thư mục). Quy ước nhãn mặc định:
  `dream super cub` → `cub_50cc`; `wave 110i`, `wave 125i`, `pcx` → `xe_thuong` (đổi bằng `--mapping`).
- Model lưu ở `models/vehicle_cls.pt` (kèm `vehicle_cls.json`); gateway tự dùng nếu có file này
  (hoặc đặt `CHECKIN_VEHICLE_CLS_MODEL`).
- Gateway chỉ phân loại khi một xe máy gắn rõ với một người, bỏ phiếu qua nhiều frame (cần ≥ 2 frame).
- Luật (`motorcycle_subtype_check`, `vehicle_subtype_min_confidence` = 0,7): xe đăng ký là xe máy ≤ 50cc mà camera
  thấy rõ dáng **xe máy thường** → phương tiện **Chưa rõ** (xe không khớp đăng ký), **không** kết luận vi phạm.
  Vi phạm dung tích vẫn chỉ dựa trên thông tin đăng ký đã xác nhận.
- Độ tin cậy: đánh giá chéo 5-fold trên tập Roboflow (ảnh quảng cáo, chụp chéo thân xe) đúng khoảng 97%, nhưng khi ảnh
  kiểm tra khác kiểu ảnh huấn luyện chỉ nhận đúng 32% ảnh Cub; thử trên ảnh Kaggle chưa học có nhầm theo cả hai chiều
  với độ tin cậy cao. Cần tinh chỉnh bằng ảnh thật từ camera cổng trường trước khi bật luật này khi vận hành.

## Loại phương tiện ở chốt

Năm loại: **đi bộ / xe đạp / xe điện / xe máy 50cc / xe máy thường** (xe điện gộp xe đạp điện và xe máy điện;
quy ước nhà trường: xe máy **dáng Cub = xe 50cc**).

1. Đi bộ: không có xe nào gắn với học sinh (ghép theo phần thân dưới).
2. Nhóm xe `xe_dap / xe_dien / xe_may` (xăng): model `models/vehicle_family_cls.pt` trên ảnh cắt người + xe, gộp
   4 ảnh chụp loạt (có lật ngang); độ tin cậy dưới `ai_vehicle_type_min_confidence` (0,6) -> chưa rõ.
3. Xe máy xăng: model dáng xe (`models/vehicle_cls.pt`) -> Cub = 50cc, còn lại = xe máy thường.
4. Ngoại lệ xe đạp: camera nhìn ngang thì YOLO chỉ gọi "bicycle" với xe đạp thật (mọi xe đạp điện / xe máy điện trong
   video thử đều ra "motorcycle"), còn model nhóm xe hay kéo xe đạp có người sang "xe điện" -> YOLO gọi bicycle ở >= 60%
   số khung và model nhóm xe không chắc là xe máy (< 0,7) thì kết luận xe đạp.

Luật phương tiện khi học sinh **chưa đăng ký xe** (`vehicle_use_ai_type`, mặc định bật): đi bộ / xe đạp / xe điện /
xe 50cc = Đạt; xe máy thường = Vi phạm (khi có `motorcycle_max_cc`); loại xe AI dưới 0,6 hoặc xe máy chưa rõ dáng =
Chưa rõ. Học sinh đã đăng ký xe vẫn đối chiếu với đăng ký như trước.

```powershell
uv run checkin build-vehicle-crops data/Dataset.v10-do-an.yolov11.zip data/vehicle_crops `
    --map "nguoi_di_xe_dien=xe_dien,nguoi_di_xe_may=xe_may,nguoi_di_xe_dap=xe_dap"
uv run checkin build-vehicle-crops data/e-biki.v2i.yolov11.zip data/vehicle_crops --map "E-bike=xe_dien,bicycle=xe_dap"
uv run checkin train-vehicle-family --data data/vehicle_crops --gate-data data/gate_vehicles
```

- Dữ liệu (Roboflow, định dạng "YOLOv11"): [Dataset-hue1z](https://universe.roboflow.com/cs-pleo3/dataset-hue1z) v10
  (người đi bộ / đi xe đạp / đi xe điện / đi xe máy; nhãn đa giác, lệnh tự đổi thành khung) và
  [e-biki](https://universe.roboflow.com/eason-xu/e-biki) (E-bike / bicycle), cộng 310 ảnh xe máy chụp ngang của tập
  Cub/Wave. Tổng 1.954 xe đạp, 6.863 xe điện, 3.318 xe máy. Tập PTGT (camera giao thông nhìn từ trên cao) không dùng.
- Đo trên 24 ảnh xe của trường (không có trong dữ liệu học, khoảng 7 chiếc xe): nhóm xe đúng 24/24, năm loại đúng
  23/24 (một xe Cub chụp chính diện ra xe máy thường). Video giả lập chốt ghép từ 24 ảnh này (ảnh thu nhỏ còn
  1280x960): 17/23 lượt đúng loại, 3 chưa rõ (xe Cub, độ tin cậy 0,51-0,58), 3 sai (Cub -> xe điện, xe đạp -> xe
  máy, xe ga không được YOLO11n phát hiện -> đi bộ). Cần video quay tại chốt để đo thật.
- Thêm [Kaggle Vietnamese bike and motorbike](https://www.kaggle.com/datasets/nqa112/vietnamese-bike-and-motorbike)
  (6.072 ảnh xe máy xăng -> `xe_may`, 6.046 ảnh xe đạp -> `xe_dap`) và ảnh xe chụp tại chốt (`--gate-data
  data/gate_vehicles`, 13 lượt trong 4 video thử, nhãn nhà trường xác nhận: chỉ 1 xe ga xăng là Honda Vision).
  Thử bỏ-một-video: xe máy điện trước ra "chưa rõ 0,58" nay ra xe điện 0,81; **Honda Vision vẫn ra xe điện (0,62)**:
  xe ga xăng và xe ga điện nhìn ngang rất giống nhau (ống xả, cụm máy bị chân người che), ảnh Kaggle là ảnh sản phẩm
  không người ngồi. Cần thêm video tại chốt có nhiều xe ga xăng (10-20 xe) để học. Sai lệch hiện tại nghiêng về phía
  bỏ sót vi phạm "xe máy thường", chưa có trường hợp xe điện bị báo là xe máy thường.
- Loại xe AI được ghi vào chi tiết lượt vào ("loại xe AI: Xe điện (0.99)"). Học sinh chưa đăng ký xe thì luật mũ dùng
  loại xe AI để biết có phải đội mũ không (`helmet_use_ai_vehicle_type`).

## Mũ bảo hiểm

```powershell
uv run python data/helmet_yolo/build_helmet_yolo.py data/helmet_yolo   # gộp 2 tập công khai -> YOLO 2 lớp
uv run checkin train-helmet --data data/helmet_yolo/data.yaml --epochs 50        # -> models/helmet.pt
```

- Dữ liệu: [helmet-detection-dataset v10](https://universe.roboflow.com/the-intruder/helmet-detection-dataset-3blvo)
  (CC BY 4.0, ảnh Pexels, đầu người cỡ lớn) và Kaggle andrewmvd helmet-detection (764 ảnh). Chia train/val theo ảnh
  gốc (bản Roboflow có ảnh trùng giữa các phần). Lớp: `helmet`, `no_helmet`.
- YOLO11n, 50 vòng: trên phần kiểm tra (361 ảnh) mAP50 0,81, precision 0,82, recall 0,74.
- Model chạy trên toàn khung một lần, mũ / đầu trần thuộc về học sinh khi tâm nằm ở phần trên khung người. Cách cũ cắt
  vùng đầu bỏ sót 7/24 ảnh vì đầu sát mép ảnh (học sinh đứng gần camera).
- Đo trên ảnh của trường: 24 ảnh học sinh đội mũ (chủ yếu mũ nửa đầu) -> 23 có mũ, 1 không xác định, không ảnh nào
  ra "không đội mũ"; 617 ảnh hành lang không ai đội mũ -> 608 không đội mũ, 8 không xác định, 1 báo nhầm có mũ (0,69).
  Chưa có ảnh học sinh **không** đội mũ khi đi xe, nên chưa đo được khả năng bắt vi phạm ở chốt.
- Luật: xe điện / xe máy phải đội mũ (`helmet_required_vehicles`); `helmet_min_confidence` 0,5, thấp hơn -> chưa rõ.

## Phân loại đồng phục

```powershell
uv run checkin crop-persons <thư mục ảnh thường phục> data/uniform_neg     # cắt ảnh từng người (YOLO)
uv run checkin train-uniform --data data/uniform_labels/crops --negatives data/uniform_neg --gate-data data/gate_uniform
```

- `--data`: mỗi thư mục con là một mẫu đồng phục (ảnh đã cắt quanh một người). Hiện có `dong_phuc_mua_dong` (237 ảnh)
  và `ao_doan` (380 ảnh), gán nhãn tự động từ ảnh của trường (`data/uniform_labels/`, xem `README.txt` trong đó).
- `--negatives`: ảnh người mặc thường phục (đọc cả thư mục con). Đang dùng 1.776 ảnh cắt từ COCO val2017 và 287 ảnh
  Penn-Fudan.
- `--gate-data`: ảnh chụp **tại chốt** đã gán nhãn (`<lớp>/*.jpg`, cả `khong_dong_phuc`), đã cắt sẵn như lúc chạy nên
  không cắt lại, nhân bản `--gate-repeat` (5) lần. Hiện có `data/gate_uniform/` từ 4 video thử: 7 người đồng phục mùa
  đông, 7 người áo Đoàn, 6 người không đồng phục (mỗi người 8 ảnh; nhãn theo áo đang mặc, đã được nhà trường xác nhận).
- Model chỉ xem **phần thân trên** (60% phía trên khung người, `TORSO_FRAC`; `--full-body` để học cả người).
- Model lưu ở `models/uniform_cls.pt`; gateway tự dùng nếu có. Ở chốt, kết quả là trung bình nhiều ảnh chụp loạt.
- **Ảnh tại chốt là bắt buộc**: model chỉ học ảnh hành lang (học sinh đứng) nhận đúng 2/14 học sinh mặc đồng phục ngồi
  trên xe ở chốt (đeo ba lô, ngồi nghiêng, huy hiệu Đoàn trên ngực không thấy). Thêm ảnh chốt, đánh giá bỏ-một-video
  (học 3 video, thử video còn lại): đồng phục đúng 13/14, không đồng phục đúng 6/6; ở ngưỡng 0,85 không ai bị báo vi
  phạm nhầm (người sai duy nhất ra 0,68 -> chưa rõ). Chỉ 20 người, có thể trùng học sinh giữa các video -> cần thêm
  video tại chốt để đo chắc hơn.
- Còn sai: áo polo Đoàn vẫn bị nhận là áo Đoàn (chưa có ảnh polo Đoàn để học làm ví dụ "không đồng phục").
- Luật: `uniform_check_enabled` (mặc định **tắt**) và `uniform_min_confidence` (0,85). Khi tắt, nhãn AI vẫn ghi vào
  chi tiết lượt vào để đối chiếu; bật sau khi đã kiểm tra trên camera ở chốt.
- Đánh giá chéo 5 phần, chia theo học sinh (gom ảnh cùng người bằng khuôn mặt, 174 nhóm): ở ngưỡng 0,85 ảnh đồng phục
  100% đạt (617/617), ảnh thường phục 99,5% bị nhận là không đồng phục, 0,5% chưa rõ, không ảnh thường phục nào bị
  nhận là đạt. **Lưu ý**: toàn bộ ảnh đồng phục chụp ở hành lang trường còn ảnh thường phục lấy từ COCO, nên model có
  thể dựa một phần vào phông nền; cần ảnh học sinh mặc thường phục chụp tại chốt để kiểm tra trước khi bật luật.
- Kiểm tra phông nền: 104 mảng hành lang trống (không người) cắt từ chính ảnh đồng phục đều ra không đồng phục;
  31 ảnh người áo sơ mi trắng ở sân trường (thư mục ảnh xe) đều ra không đồng phục. Ảnh học sinh mặc thường phục
  chụp tại hành lang/chốt vẫn chưa có, nên đây chưa phải kiểm tra đầy đủ.

## Đánh giá (replay)

```powershell
uv run checkin gateway --camera cam-01 --source clip.mp4 --fast --no-send --output out.jsonl
uv run checkin eval ground_truth.json out.jsonl --report report.json
```

`ground_truth.json`:

```json
{
  "tolerance_s": 1.0,
  "entries": [
    {"person_id": 6, "start": 0.0, "end": 4.0, "vehicle": "walking"},
    {"person_id": 7, "start": 5.0, "end": 9.0, "vehicle": "motorcycle", "helmet": true},
    {"person_id": null, "start": 10.0, "end": 13.0}
  ],
  "non_entries": [{"start": 20.0, "end": 25.0, "note": "đi ra"}]
}
```

Báo cáo gồm: recall lượt vào, tỷ lệ ghi trùng, lỗi hướng vào, nhận diện đúng / gán nhầm (FAR) / unknown với người
đã đăng ký, độ chính xác phương tiện và mũ, latency p50/p95/p99 (từ lúc thấy track đến khi có kết quả) và ms/frame.

## Test

```powershell
uv run ruff check src
```

## Trạng thái so với kế hoạch (mục 15)

| Bước | Trạng thái |
|---|---|
| 1. Backend nền | Xong: schema + Alembic, JWT/phân quyền, CRUD, API event idempotent (`ON CONFLICT DO NOTHING`), audit log |
| 2. Đăng ký khuôn mặt | Xong: upload / webcam, kiểm tra chất lượng, `gallery_version`, API gallery, tính lại embedding khi đổi model |
| 3. Gateway | Xong: webcam/file/RTSP, YOLO + ByteTrack, hướng vào, top-k, chống trùng, ảnh bằng chứng, đồng bộ gallery; **chế độ chốt** (`--mode lane`): một học sinh/lượt, đứng yên -> chụp loạt -> loa tại chốt |
| 4. Dashboard v1 | Xong: realtime SSE, tra cứu, bằng chứng, sửa khiếu nại (bắt buộc lý do), đăng ký mặt/xe, đồng bộ |
| 5. Đánh giá | Xong: replay, ground truth, script chỉ số |
| 6. Phương tiện | Xong phần POC: YOLO COCO (xe đạp/xe máy), ghép người-xe bỏ phiếu nhiều frame, đối chiếu xe đăng ký; ở chốt phân loại 5 loại đi bộ / xe đạp / xe điện / xe máy 50cc (dáng Cub) / xe máy thường (`checkin build-vehicle-crops`, `train-vehicle-family`, `train-vehicle`) |
| 7. Mũ bảo hiểm | Có model `models/helmet.pt` (YOLO11n, helmet / no_helmet, mAP50 0,81 trên tập công khai); chưa đo được khả năng bắt vi phạm trên ảnh thật của trường |
| 8. Đồng phục | Có model 3 lớp (đồng phục mùa đông / áo Đoàn / không đồng phục, `checkin train-uniform`); luật mặc định tắt cho tới khi kiểm tra ở chốt |
| 9. Tác vụ nền | Xong: TTS (pyttsx3/SAPI, không đọc tên đầy đủ), dọn bằng chứng quá hạn, clip tùy chọn, thống kê |

Ghi chú thiết kế:

- Luật nghiệp vụ chạy ở backend khi nhận event (gateway gửi quan sát AI thô trong `observations`), vì cần bảng
  `student_vehicles`; nhờ vậy khi gán người cho sự kiện `unknown` hệ thống tính lại vi phạm từ cùng quan sát.
- Sự kiện `unknown` không tạo bản ghi vi phạm; staff không tạo điểm danh/vi phạm.
- Bảng `gateways` (bổ sung) lưu `gallery_version` và lần liên lạc cuối của từng gateway; cột `observations`, `metrics`
  trong `gate_events` lưu quan sát AI và latency để đánh giá.
- SSE dùng pub/sub trong tiến trình: chạy API một worker uvicorn. Khi cần nhiều tiến trình thì chuyển sang
  PostgreSQL `LISTEN/NOTIFY` hoặc Redis (mục 17).
- Hàng đợi gửi event của gateway nằm trong RAM (gửi lại theo `event_id` khi lỗi mạng); buffer xuống đĩa khi tách máy
  là việc của mục 17.

Còn lại trước khi triển khai thật: xem mục 16-17 của tài liệu thiết kế (nội quy cụ thể, dữ liệu thật, fine-tune xe
điện/mũ/đồng phục bằng video quay tại chốt, liveness, pháp lý, đồng bộ khi mất mạng).
