# Tinh chỉnh model bằng video quay tại chốt

Chạy trên GPU (ảnh để sẵn trên GPU, tăng cường dữ liệu trên GPU) nên gần như không tốn CPU/RAM; mỗi lần ~1 phút.

| File | Việc |
|---|---|
| `labels.py` | **Nhãn thật** theo lượt (xe) và theo người (áo) cho 5 video trong `video test/` — thêm video mới thì thêm nhãn ở đây |
| `dump_crops.py` | Chạy pipeline chốt trên một video, lưu ảnh cắt xe / áo từng lượt vào `crops/<video>/visit<k>/` |
| `train_vf.py` | Tinh chỉnh model nhóm xe (`xe_dap / xe_dien / xe_may`) từ `crops/` + `data/ẢNH XE` |
| `train_uni.py` | Tinh chỉnh model đồng phục (thêm lớp `ao_the_duc`) từ `ucrops/` (hành lang, COCO, Penn-Fudan) + `crops/` |
| `build_helmet.py` | Lấy khung chụp loạt tại chốt -> ảnh vùng đầu + nhãn mũ theo `HELM` (`labels.py`) vào `helm/<video>/` |
| `train_helmet.py` | Tinh chỉnh model mũ `helmet.pt` (YOLO detect, GPU, ~100 giây) từ `helm/` |
| `build_webveh.py` | Ảnh xe từ web (ImageNet, Wikimedia theo dòng xe) -> ảnh cắt người + xe giống ở chốt, vào `webveh/<lớp>/` |
| `recolor.py`, `build_blue.py` | Tô xanh phần áo (mặt nạ người YOLO11m-seg) -> mẫu "áo xanh thường phục" chống nhận nhầm áo đoàn, vào `ublue/` |
| `eval_vf.py`, `eval_blue.py` | Chấm model xe theo lượt; kiểm tra áo xanh thường phục có bị nhận là áo đoàn |
| `train_gpu.py` | Vòng huấn luyện GPU dùng chung |
| `run_lane_test.py`, `score.py`, `eval_uni.py` | Chạy hệ thống trên video (không cần backend) và chấm điểm theo `labels.py` |

```bash
python tools/finetune/train_vf.py  models/vehicle_family_cls.pt      # dùng toàn bộ dữ liệu
python tools/finetune/train_uni.py models/uniform_cls.pt
python tools/finetune/train_helmet.py models/helmet.pt
python tools/finetune/train_vf.py  /tmp/vf_test.pt qwx                # bỏ video qwx ra để đo trên video chưa học
```

Bản 27/10: thêm ảnh xe máy xăng từ web (`webveh/`) và dữ liệu áo xanh (`ublue/`). Dựng lại dữ liệu:

```bash
python tools/finetune/build_webveh.py xe_may tools/finetune/webveh <thư mục ảnh web> ...
python tools/finetune/build_blue.py yolo11m-seg.pt
VF_FREEZE=1 VF_LR=2e-3 python tools/finetune/train_vf.py models/vehicle_family_cls.pt
python tools/finetune/train_uni.py models/uniform_cls.pt        # NO_BLUE=1: công thức cũ để so sánh
```

Model gốc trước khi tinh chỉnh nằm ở `models/backup/` (dùng làm điểm xuất phát và để quay lại nếu cần).
