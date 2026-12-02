# Hướng dẫn sử dụng hệ thống điểm danh cổng trường

Tài liệu dành cho nhà trường: quản trị viên, nhân viên trực cổng và giáo viên tra cứu.
Phần cài đặt kỹ thuật xem [`README.md`](../README.md).

> Ảnh minh họa dùng dữ liệu thử; khuôn mặt đã được làm mờ.

## Mục lục

1. [Hệ thống làm gì](#1-hệ-thống-làm-gì)
2. [Vai trò và quyền](#2-vai-trò-và-quyền)
3. [Đăng nhập](#3-đăng-nhập)
4. [Đọc kết quả: Đạt / Vi phạm / Chưa rõ](#4-đọc-kết-quả-đạt--vi-phạm--chưa-rõ)
5. [Nhân viên cổng: theo dõi realtime](#5-nhân-viên-cổng-theo-dõi-realtime)
6. [Giáo viên: điểm danh, tra cứu, thống kê](#6-giáo-viên-điểm-danh-tra-cứu-thống-kê)
7. [Quản trị viên: chuẩn bị dữ liệu](#7-quản-trị-viên-chuẩn-bị-dữ-liệu)
8. [Quản trị viên: xử lý khiếu nại](#8-quản-trị-viên-xử-lý-khiếu-nại)
9. [Quản trị viên: cấu hình luật](#9-quản-trị-viên-cấu-hình-luật)
10. [Quản trị viên: đồng bộ dữ liệu khuôn mặt](#10-quản-trị-viên-đồng-bộ-dữ-liệu-khuôn-mặt)
11. [Quản trị viên: tài khoản](#11-quản-trị-viên-tài-khoản)
12. [Vận hành hằng ngày và xử lý sự cố](#12-vận-hành-hằng-ngày-và-xử-lý-sự-cố)
13. [Câu hỏi thường gặp](#13-câu-hỏi-thường-gặp)

---

## 1. Hệ thống làm gì

Camera đặt trực diện cổng, nhìn về phía học sinh đi vào. Mỗi khi một người **đi vào** (tiến dần về camera), hệ thống:

1. Nhận diện khuôn mặt và so với dữ liệu đã đăng ký.
2. Ghi nhận **có mặt** cho học sinh (mốc giờ là lượt vào đầu tiên trong ngày).
3. Kiểm tra nội quy: **phương tiện** (đi bộ / xe đạp / xe điện / xe máy, đối chiếu xe đã đăng ký),
   **mũ bảo hiểm** (khi đi xe thuộc nhóm phải đội mũ), **đồng phục**.
4. Lưu ảnh bằng chứng (ảnh khuôn mặt, ảnh toàn khung; clip ngắn nếu bật).
5. Hiển thị ngay trên dashboard và có thể phát loa.

Những điều hệ thống **không** làm:

- Không ghi lượt ra (camera chỉ thấy lưng).
- Không tự gán một người chưa chắc chắn vào học sinh "giống nhất": trường hợp đó ghi là **Không xác định**.
- Không nhập điểm danh bằng tay. Khi camera hoặc máy lỗi, các lớp điểm danh theo cách truyền thống.
- Chưa tính đi muộn, vắng có phép.

## 2. Vai trò và quyền

| Chức năng | Quản trị viên | Nhân viên cổng | Giáo viên (tra cứu) |
|---|:-:|:-:|:-:|
| Xem Realtime, tra cứu lượt vào, xem bằng chứng | ✔ | ✔ | ✔ |
| Xem điểm danh, dashboard thống kê | ✔ | ✔ | ✔ |
| Xem danh sách học sinh, xe đã đăng ký, lịch sử | ✔ | ✔ | ✔ |
| Đăng ký khuôn mặt, đăng ký và xác nhận xe, sửa thông tin học sinh | ✔ | | |
| Sửa kết quả khi khiếu nại | ✔ | | |
| Lớp & camera, cấu hình luật, đồng bộ, tài khoản | ✔ | | |

Tài khoản **nhân viên cổng** và **giáo viên** chỉ **xem**: các trang cấu hình không hiện trên menu, các nút sửa không
hiện, và máy chủ cũng từ chối mọi yêu cầu sửa từ hai vai trò này. Mọi thao tác xem và sửa dữ liệu đều được ghi nhật
ký (người làm, thời điểm).

## 3. Đăng nhập

Mở trình duyệt tới địa chỉ do bộ phận kỹ thuật cung cấp (khi chạy thử trên một máy: `http://127.0.0.1:8000`),
nhập tên đăng nhập và mật khẩu.

![Đăng nhập](images/01_dang_nhap.png)

Sau khi đăng nhập, các trang nằm trên **thanh menu ngang** ở đầu màn hình (chỉ hiện những trang vai trò của bạn
được dùng); trang đang mở được tô **vàng**. Bên phải thanh menu có:

- **Tối / Sáng**: đổi chế độ hiển thị. Chế độ tối dễ nhìn hơn cho màn hình đặt ở phòng bảo vệ cả ngày; trình duyệt
  nhớ lựa chọn cho lần sau.
- **Đăng xuất**: bấm khi rời máy dùng chung (rê chuột lên nút để xem tài khoản đang đăng nhập). Phiên đăng nhập tự hết
  hạn sau 12 giờ.

![Giao diện tối](images/02b_realtime_toi.png)

## 4. Đọc kết quả: Đạt / Vi phạm / Chưa rõ

Mỗi lượt vào có các kết quả **độc lập** với nhau:

| Cột | Nhãn | Ý nghĩa |
|---|---|---|
| Nhận diện | **Đạt** + điểm | Đã xác định đúng người; điểm càng gần 1 càng chắc chắn |
| Nhận diện | **Chưa rõ** | Không đủ tin cậy để xác định, hoặc người chưa đăng ký (phụ huynh, khách) |
| Kiểm tra | **Đạt** | Đúng nội quy |
| Kiểm tra | **Vi phạm** | Hệ thống chắc chắn có vi phạm |
| Kiểm tra | **Chưa rõ** | Hệ thống không đủ căn cứ. **Không tính là vi phạm** |

Một số lý do "Chưa rõ" thường gặp (rê chuột lên nhãn để xem):

| Lý do | Nghĩa và cách xử lý |
|---|---|
| chưa có model | Chưa có model kiểm tra mũ bảo hiểm (giai đoạn hiện tại) |
| chưa bật kiểm tra | Có model đồng phục nhưng luật đồng phục đang tắt; xem nhãn AI trong chi tiết để đối chiếu |
| người quá nhỏ trong ảnh | Học sinh đứng quá xa camera, không đủ rõ để kiểm tra đồng phục |
| chưa đăng ký xe | Học sinh đi xe nhưng chưa khai báo xe → nhắc học sinh đăng ký |
| xe không khớp đăng ký | Loại xe camera thấy khác xe đã khai báo (kể cả: đăng ký xe 50cc nhưng camera thấy dáng xe máy thường) → kiểm tra lại xe, nhắc cập nhật thông tin xe |
| không rõ ai đi xe nào | Nhiều người sát nhau / chở nhau, không xác định được xe thuộc ai |
| chưa xác định loại xe | Không chắc loại xe nên không biết có phải đội mũ không |
| thiếu dung tích xe | Xe máy đã đăng ký nhưng chưa nhập dung tích |

Các trường hợp "Không xác định" và "Chưa rõ" **không cần xử lý ngay**. Chỉ xem lại khi có khiếu nại hoặc khi nhà
trường muốn rà soát.

## 5. Nhân viên cổng: theo dõi realtime

Trang **Realtime** hiện các lượt vào trong ngày, lượt mới nhất ở trên cùng và tự cập nhật (không cần tải lại).

![Realtime](images/02_realtime.png)

- Bốn thẻ màu trên cùng: tổng lượt vào (xanh dương), đã nhận diện (xanh lá), không xác định (vàng), có vi phạm (đỏ).
- Nhãn **Đang nhận trực tiếp** màu xanh ở góc phải nghĩa là màn hình đang nhận cập nhật; nếu chuyển đỏ
  (**Mất kết nối**) hệ thống tự thử kết nối lại, quá lâu thì tải lại trang.
- Vạch màu ở đầu mỗi dòng: **xanh** = đã nhận diện, **vàng** = không xác định, **đỏ** = có vi phạm.
- Lượt vào mới trượt vào đầu bảng và hiện thêm một **thông báo nhỏ ở góc dưới bên phải** (viền đỏ nếu có vi phạm);
  bấm vào thông báo để mở luôn lượt vào đó.
- Lọc nhanh bằng thanh **Tất cả / Không xác định / Có vi phạm**; chọn camera nếu trường có nhiều cổng.
- Bấm vào một dòng (hoặc chọn dòng bằng phím Tab rồi Enter) để mở **ngăn chi tiết bên phải**; bấm ra ngoài hoặc
  nhấn Esc để đóng.

Khi loa được bật, hệ thống chỉ đọc lời chào kèm **tên gọi** (không đọc họ tên đầy đủ). Với lượt có vi phạm, loa chỉ
đọc câu trung tính "Mời bạn vừa qua cổng gặp nhân viên trực cổng" — nhân viên xem chi tiết trên màn hình.

### Âm thanh cảnh báo

Mỗi lượt qua cổng phát một tiếng chuông kèm câu đọc tiếng Việt thu sẵn (giọng nam):

| Kết quả | Âm thanh |
|---|---|
| Hợp lệ | chuông ngắn + "Hợp lệ. Mời bạn vào trường." |
| Thầy cô / nhân viên | chuông ngắn + "Kính chào thầy cô. Mời thầy cô đi qua." |
| Vi phạm | chuông cảnh báo + từng lỗi ("Bạn chưa đội mũ bảo hiểm." / "Phương tiện của bạn không đúng quy định." / "Bạn chưa mặc đúng đồng phục.") + "Mời bạn gặp thầy cô trực cổng." |
| Chưa nhận diện | chuông thông báo + "Chưa nhận diện được khuôn mặt. Mời bạn gặp thầy cô trực cổng." |
| Trạm chờ người nhìn vào camera | "Mời bạn nhìn thẳng vào camera." |

- **Trên trang Giám sát** (máy tính / màn hình tại cổng): bấm nút chuông trên thanh công cụ để bật / tắt. Trình duyệt chỉ
  cho phát tiếng sau khi người dùng bấm vào trang một lần.
- **Tại trạm** (loa cắm vào máy chạy trạm): quản trị viên bật `audio_enabled` trong **Cấu hình luật**. Nếu trạm và trang
  Giám sát chạy trên cùng một máy thì chỉ bật một trong hai để tiếng không bị lặp.
- `audio_violation_detail` = `false`: không đọc tên lỗi trước mọi người, chỉ đọc "Mời bạn gặp thầy cô trực cổng".
- File âm thanh nằm ở `src/checkin/backend/static/audio/`. Muốn đổi câu: sửa `tools/audio/make_audio.py` rồi chạy
  `python tools/audio/make_audio.py` (cần mạng và `pip install edge-tts`), hoặc ghi đè bằng file thu âm riêng
  (WAV, cùng tên file).

## 6. Giáo viên: điểm danh, tra cứu, thống kê

### Điểm danh theo ngày

Trang **Điểm danh**: chọn ngày và lớp để xem ai đã được ghi nhận có mặt và giờ vào đầu tiên.
Bấm vào giờ để mở ảnh bằng chứng của lượt vào đó.

![Điểm danh](images/05_diem_danh.png)

"Chưa ghi nhận" **không** có nghĩa là vắng: học sinh có thể đến nhưng không được nhận diện (cúi mặt, đi sát người
khác...) hoặc hệ thống đang lỗi. Đối chiếu với điểm danh của lớp; nếu học sinh khiếu nại, báo quản trị viên (mục 8).

### Xuất báo cáo theo ngày

Trên trang **Điểm danh**, bấm **Xuất báo cáo ngày (Excel)** để tải báo cáo của ngày và lớp đang chọn (để "Tất cả" =
toàn trường). File Excel gồm 4 trang tính:

- **Tổng hợp**: sĩ số, số có mặt / chưa ghi nhận, tỷ lệ có mặt, số lượt không xác định, số lượt và số học sinh vi phạm
  từng loại; bảng theo lớp ở bên dưới.
- **Điểm danh**: từng học sinh, giờ vào đầu tiên, lượt cuối, số lượt và số vi phạm trong ngày.
- **Vi phạm**: từng lượt vi phạm (giờ, học sinh, lớp, cổng, loại, chi tiết, độ tin cậy AI, đã sửa tay hay chưa).
- **Lượt vào**: nhật ký mọi lượt qua cổng, kể cả lượt không xác định và thầy cô.

Nút **CSV ▾** tải riêng một bảng dạng .csv. Cần báo cáo nhiều ngày (tuần, tháng): vào trang **Thống kê**, chọn khoảng
ngày rồi bấm **Xuất báo cáo (Excel)** (tối đa 3 tháng mỗi lần).

### Tra cứu lượt vào

Trang **Tra cứu** có khung **Bộ lọc** (nền xanh nhạt, tách khỏi bảng kết quả) lọc theo: khoảng ngày, khoảng giờ, tên/mã học sinh, lớp, camera, trạng thái nhận diện,
loại kiểm tra, kết quả và lý do.

![Tra cứu](images/04_tra_cuu.png)

Ví dụ hay dùng:

- Tìm học sinh khiếu nại "em có đến": nhập ngày, khoảng giờ em nói đã qua cổng, **Nhận diện = Không xác định**,
  rồi xem ảnh từng dòng.
- Danh sách học sinh đi xe chưa đăng ký: **Lý do = chưa đăng ký xe**.
- Các lượt vi phạm mũ bảo hiểm trong tuần: **Loại kiểm tra = Mũ bảo hiểm**, **Kết quả = Vi phạm**.

### Chi tiết một lượt vào

![Chi tiết lượt vào](images/03_chi_tiet_luot_vao.png)

- Ảnh khuôn mặt, ảnh toàn khung (khung xanh là người, khung vàng là mặt, khung cam là xe), clip nếu có.
- **Ứng viên**: những người có khuôn mặt giống nhất kèm điểm — giúp tìm nhanh khi lượt vào là "Không xác định".
- **Kiểm tra nội quy**: kết quả từng loại và lý do.
- **Lịch sử sửa**: ai đã sửa gì, khi nào, lý do.

### Thống kê (dashboard)

Trang **Thống kê** là bảng điều khiển biểu đồ. Khung **Bộ lọc** (nền xanh nhạt) ở trên cùng:

- **Thời gian**: Hôm nay / 7 ngày / 30 ngày / Tháng này, hoặc chọn **Từ ngày – Đến ngày**.
- **Lớp**, **Cổng / camera**.
- **Học sinh**: gõ 2 ký tự tên hoặc mã rồi chọn trong danh sách; bấm **✕** để bỏ chọn.

![Thống kê](images/06_thong_ke.png)

Nội dung dashboard:

- Bốn thẻ: **Tỉ lệ có mặt** (lượt có mặt / sĩ số × số ngày học), **Lượt vào**, **Không xác định**, **Vi phạm**.
- Biểu đồ **Tỉ lệ có mặt & vi phạm** có 2 trục: **đường** là tỉ lệ có mặt (trục trái, %), **cột** là số lượt vi phạm
  (trục phải). Ngay trên biểu đồ:
  - Ô **Lớp**: **Toàn trường (gộp)** — một đường tỉ lệ, cột vi phạm chia theo mũ bảo hiểm / phương tiện / đồng phục;
    **So sánh tất cả các lớp** — mỗi lớp một màu cho cả đường và cột (hiện tối đa 8 lớp); hoặc chọn **một lớp**.
    Khi bộ lọc chung đã chọn lớp, ô này tự khóa theo lớp đó.
  - **Ngày / Tuần / Tháng**: gom số liệu theo kỳ.
- Biểu đồ **Giờ đến trường**: số học sinh theo từng 10 phút (lượt vào đầu tiên mỗi ngày). Lượt đến quá sớm hoặc quá
  muộn so với khung giờ chung được gom vào cột **Trước …** và **Từ …** ở hai đầu.
- Rê chuột lên biểu đồ để xem số liệu từng kỳ; bấm **Bảng** ở góc mỗi biểu đồ để xem dạng bảng số.
- Hai bảng **Học sinh có nhiều vi phạm nhất** và **Học sinh chưa ghi nhận nhiều ngày nhất**; bấm vào một dòng để lọc
  dashboard theo học sinh đó.
- Khi đã chọn một học sinh: thêm dải **Lịch sử điểm danh** (xanh = có mặt kèm giờ vào, vàng = chưa ghi nhận).

"Ngày học" là ngày có ít nhất một lượt vào trong toàn trường. Vi phạm chỉ đếm kết quả **Vi phạm**; "Chưa rõ" không
tính.

## 7. Quản trị viên: chuẩn bị dữ liệu

Thứ tự khi bắt đầu sử dụng: **lớp → camera → học sinh và giáo viên → khuôn mặt → xe**.

### 7.1. Lớp và camera

Trang **Lớp & camera**.

![Lớp và camera](images/09_lop_camera.png)

- Thêm lớp: nhập tên lớp và năm học.
- Thêm camera: mã camera (ví dụ `cam-02`), tên cổng, nguồn video (`0` là webcam đầu tiên của máy, hoặc đường dẫn
  file video, hoặc địa chỉ `rtsp://...` của camera IP).
- Cấu hình hướng vào của camera (JSON), thường không cần đổi:
  - `approach_ratio` (mặc định 1.3): người phải "lớn dần" trong khung hình bao nhiêu lần mới tính là đi vào.
  - `approach_min_frames` (5): số khung hình tối thiểu để xét hướng.
  - `require_approach`: đặt `false` **chỉ khi thử nghiệm** ngồi yên trước webcam.
- Camera ở **chốt có thanh chắn** (mỗi làn một camera trên chốt, học sinh dừng lại rồi check-in): đặt
  `"mode": "lane"`. Các khóa thường chỉnh:
  - `roi` (mặc định `[0, 0, 1, 1]`): vùng chốt trong ảnh, theo tỉ lệ `[trái, trên, phải, dưới]`. Thu hẹp nếu camera
    nhìn thấy cả làn bên cạnh.
  - `min_person_frac` (0.3): người phải cao ít nhất 30% khung hình mới tính (bỏ người ở xa).
  - `still_s` (0.6) / `capture_s` (1.5): đứng yên bao lâu thì chụp, chụp trong bao lâu.
  - `face_wait_s` (4): sau khi loa nhắc "Mời bạn nhìn vào camera", chờ thêm bao lâu.

  Ở chế độ chốt, loa đặt tại chốt đọc kết quả của từng lượt; loa trung tâm không đọc cho camera này.
  Xe chở hai học sinh: mỗi người là một lượt riêng (kiểm tra mặt, mũ, đồng phục từng người), cả hai đều được điểm
  danh. Học sinh đi qua chốt mà không dừng vẫn được ghi lượt.

### 7.2. Học sinh và giáo viên/nhân viên

Trang **Học sinh & đăng ký**: bên trái là danh sách (lọc theo tên/mã, lớp, loại), cột **Mặt** là số ảnh khuôn mặt
đã đăng ký (màu vàng = chưa có ảnh, học sinh này sẽ không được nhận diện).

![Danh sách học sinh](images/07_hoc_sinh.png)

- **Thêm người**: nhập mã, họ tên, chọn **Học sinh** (và lớp) hoặc **GV/NV**.
  Giáo viên/nhân viên được đăng ký để hệ thống nhận ra và **không** tạo điểm danh hay vi phạm cho họ.
- Chọn một người để mở hồ sơ: sửa thông tin, chuyển lớp, hoặc đặt **Nghỉ (vô hiệu hóa)** khi học sinh thôi học.
  Người bị vô hiệu hóa sẽ không còn được nhận diện.
- **Xóa khỏi CSDL** (cuối hồ sơ): xóa hẳn người đó cùng toàn bộ ảnh và dữ liệu khuôn mặt, xe, điểm danh; gõ lại mã
  để xác nhận. Mặc định lượt vào cũ được giữ nhưng gỡ tên (thành "không xác định") để thống kê toàn trường không đổi;
  tích **Xóa luôn lịch sử lượt vào** để xóa cả lượt vào và ảnh chụp tại cổng. Không hoàn tác được.
- **Xóa nhiều người** (VD: học sinh đã ra trường): bấm **Chọn để xóa**, tích chọn từng người hoặc **Chọn tất cả** trong
  lớp đang xem, rồi bấm **Xóa N người**.

### 7.3. Đăng ký khuôn mặt

Trong hồ sơ học sinh, mục **Khuôn mặt đã đăng ký**.

![Hồ sơ học sinh](images/08_ho_so_hoc_sinh.png)

Cách 1 — chụp bằng webcam:

1. Bấm **Bật webcam** (trình duyệt sẽ hỏi quyền dùng camera, chọn Cho phép).
2. Học sinh đứng cách camera khoảng 0,5–1 m, không đeo khẩu trang, kính râm, mũ che trán.
3. Bấm **Chụp** 3–5 lần: nhìn thẳng, hơi quay trái, hơi quay phải, hơi ngẩng/cúi.
4. Mỗi ảnh được kiểm tra ngay: viền **xanh** là đạt, viền **đỏ** kèm lý do là không đạt (quá tối, mờ, mặt quá nhỏ,
   quay ngang quá nhiều, có nhiều khuôn mặt...). Bấm **×** để bỏ ảnh hỏng và chụp lại.
5. Bấm **Đăng ký N ảnh đạt**.

Cách 2 — chọn file ảnh có sẵn (ảnh thẻ rõ nét, chỉ một khuôn mặt). Ảnh cũng được kiểm tra như trên.

Lưu ý:

- Nên có ảnh ở vài điều kiện ánh sáng khác nhau (sáng, chiều), giống ánh sáng thực tế ở cổng.
- Cập nhật ảnh khi học sinh thay đổi nhiều (cắt tóc, đeo kính mới...). Có thể bấm **Vô hiệu** để bỏ ảnh cũ chất
  lượng kém.
- Sau khi đăng ký, máy camera tự cập nhật trong vài giây (xem mục 10).
- Đăng ký hàng loạt cho cả lớp: bộ phận kỹ thuật dùng lệnh `checkin enroll-dir` (xem README).

### 7.4. Đăng ký xe

Trong hồ sơ học sinh, mục **Xe đã đăng ký**:

1. Chọn loại xe (**Xe đạp / Xe điện / Xe máy**); với xe máy nhập **dung tích (cc)**; biển số nếu có.
2. Bấm **Thêm xe**, tải ảnh xe lên (cột Ảnh).
3. Sau khi kiểm tra giấy tờ / ảnh, bấm **Xác nhận**. Nếu sau này sửa loại xe hoặc dung tích, xe cần xác nhận lại.
4. Học sinh đổi xe: bấm **Ngừng dùng** xe cũ và thêm xe mới. Một học sinh có thể có nhiều xe.

Camera kiểu cũ (quét dòng người) chỉ phân biệt thô xe đạp / xe máy; xe điện được nhận ra qua thông tin đăng ký (xe
điện đăng ký sẽ khớp với kết quả "xe đạp" hoặc "xe máy" của camera). Camera ở **chốt** phân loại thêm **5 loại**: đi
bộ / xe đạp / xe điện / xe máy 50cc / xe máy thường (quy ước của trường: xe máy **dáng Cub** được tính là **50cc**).
Loại xe AI hiện trong chi tiết lượt vào để đối chiếu. Học sinh **chưa đăng ký xe** thì hệ thống kết luận theo loại xe
AI: đi bộ / xe đạp / xe điện / xe 50cc là **Đạt**, xe máy thường là **Vi phạm**, AI không chắc là **Chưa rõ**; loại xe
AI cũng dùng để biết có phải đội mũ hay không (xe điện, xe máy phải đội). Biển số chỉ để lưu thông tin, không dùng để nhận diện.

## 8. Quản trị viên: xử lý khiếu nại

Không có hàng đợi bắt buộc phải duyệt. Chỉ xử lý khi học sinh/phụ huynh/giáo viên phản ánh.

### "Em có đến nhưng không được ghi nhận"

1. **Tra cứu** → chọn ngày, khoảng giờ em nói đã qua cổng → **Nhận diện = Không xác định** → **Tìm**.
2. Mở từng dòng, so ảnh bằng chứng với học sinh. Danh sách **Ứng viên** thường đã có tên em.
3. Bấm **Gán người này** cạnh tên đúng (hoặc gõ tên vào ô **Tìm học sinh khác**).
4. Nhập **lý do** (bắt buộc), ví dụ: "Học sinh khiếu nại, đã đối chiếu ảnh". Hệ thống tự:
   - ghi nhận có mặt (giờ vào = lượt vào sớm nhất đã xác định trong ngày),
   - tính lại kết quả phương tiện/mũ/đồng phục cho lượt đó theo xe đã đăng ký của em,
   - lưu lịch sử sửa.

Nếu không tìm thấy ảnh của em ở khoảng giờ đó, hệ thống không có căn cứ: làm theo điểm danh truyền thống của lớp.

### "Gán nhầm người"

Mở lượt vào, bấm **Bỏ gán (unknown)** hoặc gán sang người đúng, nhập lý do. Điểm danh của người bị gán nhầm được tính
lại (nếu đó là lượt vào duy nhất trong ngày thì người đó trở về "Chưa ghi nhận").

### "Em có đội mũ nhưng bị ghi vi phạm" (hoặc ngược lại)

Mở lượt vào, xem ảnh/clip. Ở bảng **Kiểm tra nội quy**, cột **Sửa** chọn kết quả đúng → **Lưu** → nhập lý do.

Mọi lần sửa đều hiện trong **Lịch sử sửa** của lượt vào (giá trị trước/sau, người sửa, lý do).

## 9. Quản trị viên: cấu hình luật

Trang **Cấu hình luật**: mỗi dòng là một khóa, giá trị viết dạng JSON. Sửa xong bấm **Lưu thay đổi**; mỗi lần lưu tăng
`rule_version` và các lượt vào sau đó ghi phiên bản luật mới (lượt cũ giữ nguyên).

![Cấu hình luật](images/10_cau_hinh_luat.png)

| Khóa | Ý nghĩa | Ví dụ |
|---|---|---|
| `helmet_required_vehicles` | Nhóm xe phải đội mũ | `["electric_bike", "motorcycle"]` |
| `helmet_min_confidence` | Độ tin cậy tối thiểu để kết luận có / không đội mũ; thấp hơn thì **Chưa rõ** | `0.5` |
| `helmet_use_ai_vehicle_type` | Học sinh chưa đăng ký xe: xét có phải đội mũ theo loại xe AI ở chốt | `true` |
| `vehicle_use_ai_type` | Học sinh chưa đăng ký xe: kết luận phương tiện theo loại xe AI (xe máy thường = vi phạm) | `true` |
| `ai_vehicle_type_min_confidence` | Độ tin cậy tối thiểu của loại xe AI để dùng trong luật mũ | `0.6` |
| `motorcycle_max_cc` | Dung tích xe máy tối đa được phép; `null` = không giới hạn | `50` |
| `motorcycle_subtype_check` | Đối chiếu dáng xe: xe đăng ký ≤ 50cc mà camera thấy dáng xe máy thường → Chưa rõ (không phải vi phạm) | `true` |
| `vehicle_subtype_min_confidence` | Độ tin cậy tối thiểu của model dáng xe để áp dụng luật trên | `0.7` |
| `vehicle_compatibility` | Loại xe đăng ký khớp với kết quả nào của camera | xem giá trị mặc định |
| `face_match_threshold` | Ngưỡng điểm để xác định người; tăng thì ít gán nhầm hơn nhưng nhiều "Không xác định" hơn | `0.45` |
| `face_match_margin` | Khoảng cách tối thiểu giữa ứng viên 1 và 2 | `0.05` |
| `dedup_window_seconds` | Trong khoảng này, cùng một người chỉ ghi một lượt vào | `10` |
| `evidence_retention_days` | Số ngày giữ ảnh/clip bằng chứng; quá hạn tự xóa (bản ghi vẫn còn) | `30` |
| `evidence_clip_enabled` | Lưu thêm clip ngắn mỗi lượt vào (tốn dung lượng hơn nhiều) | `false` |
| `tts_enabled` | Bật loa | `true` |
| `tts_messages` | Nội dung loa; `{short_name}` là tên gọi. Chốt dùng thêm `look_at_camera` (nhắc nhìn camera) và `unknown` (chưa nhận diện được) | `{"welcome": "Xin chào {short_name}", ...}` |
| `uniform_check_enabled` | Bật kết luận đồng phục (Đạt/Vi phạm). Khi tắt, nhãn AI vẫn được ghi để đối chiếu | `false` |
| `uniform_min_confidence` | Độ tin cậy tối thiểu để kết luận đồng phục; thấp hơn thì **Chưa rõ** | `0.85` |
| `timezone` | Múi giờ của trường | `"Asia/Ho_Chi_Minh"` |

Chỉ thay đổi ngưỡng nhận diện sau khi đã thử trên dữ liệu thực tế và có ý kiến của bộ phận kỹ thuật.

## 10. Quản trị viên: đồng bộ dữ liệu khuôn mặt

Máy xử lý tại cổng (gateway) giữ bản sao dữ liệu khuôn mặt. Mỗi lần thêm, vô hiệu ảnh hoặc vô hiệu một người, số
**gallery_version** ở máy chủ tăng lên; gateway tự kiểm tra vài giây một lần và tải bản mới.

![Đồng bộ](images/11_dong_bo.png)

- **Đã đồng bộ** (xanh): gateway đang dùng dữ liệu mới nhất.
- **Chưa đồng bộ** (vàng): gateway đang dùng bản cũ. Bình thường sẽ tự hết sau vài giây; nếu không, bấm **Đồng bộ ngay**.
- Chấm đỏ ở cột "Lần cuối liên lạc": gateway không liên lạc quá 20 giây (máy tắt, mất mạng, chương trình dừng)
  → báo bộ phận kỹ thuật.
- **Tính lại embedding**: chỉ dùng khi bộ phận kỹ thuật đổi model nhận diện.

## 11. Quản trị viên: tài khoản

Trang **Tài khoản**: tạo tài khoản (tên đăng nhập, mật khẩu tối thiểu 6 ký tự, vai trò), đổi vai trò, **Khóa** tài
khoản người đã nghỉ, **Đặt lại mật khẩu**.

![Tài khoản](images/12_tai_khoan.png)

Mỗi người dùng một tài khoản riêng để nhật ký ghi đúng người thao tác. Đổi mật khẩu mặc định của `admin` ngay lần
đầu sử dụng.

## 12. Vận hành hằng ngày và xử lý sự cố

Đầu ngày (trước giờ học):

1. Mở trang **Đồng bộ**: gateway có chấm xanh và **Đã đồng bộ**.
2. Mở **Realtime**: nhãn **Đang nhận trực tiếp** màu xanh; cho một người đi thử qua cổng để thấy lượt vào hiện lên.

| Hiện tượng | Nguyên nhân thường gặp | Cách xử lý |
|---|---|---|
| Realtime không có lượt vào mới | Gateway dừng hoặc camera mất tín hiệu | Kiểm tra trang Đồng bộ; báo kỹ thuật khởi động lại gateway. Trong lúc chờ, các lớp điểm danh truyền thống |
| Nhãn "Mất kết nối" màu đỏ | Mạng giữa máy xem và máy chủ chập chờn | Tải lại trang |
| Học sinh mới đăng ký không được nhận diện | Gateway chưa đồng bộ, hoặc ảnh đăng ký ít/kém | Bấm Đồng bộ ngay; đăng ký thêm ảnh ở nhiều góc |
| Nhiều lượt "Không xác định" vào buổi sáng sớm / chiều | Ánh sáng ngược, mặt tối | Đăng ký thêm ảnh ở điều kiện sáng tương tự; báo kỹ thuật chỉnh camera, đèn |
| Một học sinh bị ghi 2 lượt liền nhau | Em quay lại cổng sau khoảng chống trùng | Không ảnh hưởng điểm danh (chỉ tính lượt đầu tiên) |
| Người đứng lâu trước cổng không được ghi | Hệ thống chỉ ghi khi người **tiến lại gần** camera | Bình thường, đúng thiết kế |
| Ảnh bằng chứng cũ không mở được | Đã quá thời hạn lưu (`evidence_retention_days`) | Bình thường; bản ghi lượt vào vẫn còn |

## 13. Câu hỏi thường gặp

**Học sinh đeo khẩu trang có được nhận diện không?**
Không đảm bảo. Nội quy vận hành là bỏ khẩu trang khi qua cổng.

**Có thể dùng ảnh để điểm danh hộ không?**
Giai đoạn hiện tại chưa có chống giả mạo. Ảnh bằng chứng của mỗi lượt vào là căn cứ để phát hiện khi có nghi vấn.

**"Chưa rõ" có bị tính là vi phạm không?**
Không. Chỉ nhãn **Vi phạm** mới là vi phạm.

**Phụ huynh, khách đi qua cổng thì sao?**
Hệ thống ghi một lượt "Không xác định" kèm ảnh; không ảnh hưởng điểm danh hay thống kê vi phạm của học sinh.

**Sửa sai một lần gán người có hoàn tác được không?**
Có: mở lại lượt vào, gán sang người đúng hoặc bấm Bỏ gán. Mọi lần sửa đều được lưu lịch sử.

**Dữ liệu khuôn mặt được bảo vệ thế nào?**
Chỉ quản trị viên xem được ảnh đăng ký; mọi lần xem ảnh, bằng chứng và mọi lần sửa đều ghi nhật ký. Chính sách lưu
và xóa dữ liệu sinh trắc học do nhà trường quyết định và cấu hình qua `evidence_retention_days`.
