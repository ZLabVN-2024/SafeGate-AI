# Model chạy hệ thống

Git giữ bốn model tùy chỉnh đang dùng và metadata `.json` đi kèm:

- `helmet.pt`: phát hiện mũ bảo hiểm.
- `uniform_cls.pt`: phân loại đồng phục; cần `uniform_cls.json` để đọc `top_frac`.
- `vehicle_cls.pt`: phân loại dáng xe máy.
- `vehicle_family_cls.pt`: phân nhóm xe đạp, xe điện, xe máy.

Tải model pretrained sau khi clone (cần Internet):

```bash
uv run checkin models
```

Lệnh tải InsightFace `buffalo_l` và cả YOLO cho chế độ stream/chốt
(`yolo11n.pt`, `yolo11m.pt` mặc định). Các tệp này, thư mục backup và kết quả
huấn luyện không được đưa lên Git. Không cần dữ liệu huấn luyện để chạy demo.
