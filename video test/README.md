# Video demo

- `demo1.mp4`, `demo2.mp4`, `demo3.mp4`: video đầu vào để chạy thử nhận diện.
- `ket_qua_demo/SafeGate_AI_gioi_thieu.mp4`: giới thiệu dự án.
- `ket_qua_demo/SafeGate_AI_video_final.mp4`: bản demo hoàn chỉnh.

Chạy thử không cần backend (từ thư mục gốc, sau khi tải model):

```bash
uv run checkin gateway --camera lane-1 --mode lane --dry-run --source "video test/demo1.mp4" --show
```

Hoặc tải một trong ba video đầu vào lên trang **Giám sát** khi backend và trạm
đang chạy. Repo không kèm danh sách học sinh hay ảnh đăng ký khuôn mặt; cần tự
đăng ký FaceID nếu muốn kết quả có tên học sinh. Video khác và kết quả chạy
thử được bỏ qua bởi `.gitignore`.
