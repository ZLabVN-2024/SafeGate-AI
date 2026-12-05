# Model chạy hệ thống

Repo giữ toàn bộ trọng số model trong thư mục này bằng **Git LFS**, cùng metadata `.json`:

- `helmet.pt`: phát hiện mũ bảo hiểm.
- `uniform_cls.pt`: phân loại đồng phục; cần `uniform_cls.json` để đọc `top_frac`.
- `vehicle_cls.pt`: phân loại dáng xe máy.
- `vehicle_family_cls.pt`: phân nhóm xe đạp, xe điện, xe máy.
- `yolo11n.pt`, `yolo11m.pt`: phát hiện người và phương tiện ở chế độ stream/chốt.
- `buffalo_l/det_10g.onnx`: phát hiện khuôn mặt (SCRFD).
- `buffalo_l/w600k_r50.onnx`: nhận diện khuôn mặt (ArcFace).
- `backup/`: các phiên bản model trước và metadata đi kèm để đối chiếu.

Cài [Git LFS](https://git-lfs.com/) trước khi clone. Với repo đã clone, tải trọng số bằng:

```bash
git lfs install
git lfs pull
```

Git LFS tải các file model thật về đúng đường dẫn; không đưa file pointer LFS vào chương trình AI.
Tổng dung lượng model khoảng 265 MiB, được GitHub lưu riêng với dung lượng Git thông thường.
Tải ZIP mã nguồn có thể chỉ nhận pointer, nên ưu tiên clone và chạy `git lfs pull`.

Nếu cần tải lại model pretrained bị thiếu (cần Internet):

```bash
uv run checkin models
```

Lệnh tải InsightFace `buffalo_l` và cả YOLO cho chế độ stream/chốt
(`yolo11n.pt`, `yolo11m.pt` mặc định). Không cần chạy lệnh này nếu đã tải đủ
model bằng Git LFS. Không cần dữ liệu huấn luyện để chạy demo.
