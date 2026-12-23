# Biển AI 9.10E.4.3B — LED Lab trên Flutter

## Phạm vi
Baseline: E.4.2 đã nghiệm thu, E.4.3A đạt theo xác nhận người dùng. Không ghi đè firmware, không đổi model, không mở LAN. Mặc định LED lab là bộ giả lập riêng trong RAM, không phải chế độ mock E.2. Chat, Wake Word và session thông thường vẫn preview-only. Endpoint đọc thật E.4.2 vẫn chỉ GET. LED lab không phải tự động điều khiển nhà thông minh hoàn chỉnh.

Chỉ kiểm thử vật lý với bộ LED điện áp thấp cấp USB đã lắp sẵn, dưới sự giám sát của người lớn/giảng viên. Không dùng relay nối điện lưới hoặc tải khác, không đấu nối mới. API không tự xác minh loại tải vật lý. Nếu không chắc chắn, chỉ dùng chế độ mặc định RAM.

## Cài đặt
Giải nén vào C:\IOT\Exercise202. Dừng API và Flutter, giữ Docker/Gateway và llama-server. Đảm bảo E.4.2 còn nguyên.

```powershell
cd C:\IOT\Exercise202
& .\bien_ai\.venv\Scripts\python.exe -X utf8 .\tools\install_bien_9_10e43b.py --root .
& .\bien_ai\.venv\Scripts\python.exe -X utf8 .\tools\install_bien_9_10e43b.py --root . --apply
```
Chỉ chạy apply khi DRY_RUN_PASS; nếu STOP không ghi đè. Installer tạo .pre910e43b.bak.

```powershell
cd C:\IOT\Exercise202\bien_ai
$asrPython = '.\.venv_asr\Scripts\python.exe'
& $asrPython -X utf8 -m unittest discover -s tests -p 'test_bien*api_9_10*.py' -v
& $asrPython -X utf8 -m app.web.bien_led_lab_api
```
153 test E.4.2 dự kiến + 36 mới = 189 nếu toàn bộ file test có mặt. Gateway token nhập ẩn; dùng token Biển mới trong Flutter. Mặc định SIMULATION, Gateway token chỉ cần cho chức năng đọc thật cũ.

```powershell
cd C:\IOT\Exercise202\smart_light_app
flutter analyze
flutter run -d chrome --web-hostname 127.0.0.1 --web-port 8092
```

## Test RAM
Tắt công tắc giả lập E.2, nhấn nút 'Thử LED giả lập · Dual-ASR', nói một câu (6 giây). Hai ASR đồng thuận, Qwen Intent và guard xác nhận thì hiện đề xuất ON/OFF. Chỉ khi xác nhận trên màn hình mới commit. Hủy, hết 20 giây, phủ định, ASR bất đồng, lệnh hẹn giờ hoặc sai thiết bị không gửi lệnh. Đề xuất chỉ được sử dụng một lần, không lưu audio. Lệnh trùng target được xác nhận ALREADY_IN_STATE. Mỗi lượt chỉ một lệnh.

## Chế độ LED USB (chỉ sau test RAM đạt)
Dùng bộ LED USB đã lắp sẵn như giới hạn nêu trên, có giảng viên/người lớn giám sát. Không kết nối thiết bị điện lưới. Dừng API, chạy `& $asrPython -X utf8 -m app.web.bien_led_lab_api --usb-led`, xác nhận nhắc USB-LED, nhập Gateway token. Kết nối token Biển mới. Nút 'Thử LED USB bằng giọng nói' thay thế nút lab RAM. Thực hiện từng lượt ON và OFF, xác nhận màn hình, đối chiếu kết quả bộ điều khiển và quan sát LED. Không kích hoạt từ hội thoại thường/Wake Word. Nếu UNCONFIRMED/POSTCHECK_UNCONFIRMED hoặc lỗi kết nối sau commit, không thử lại, kiểm tra trạng thái bằng chế độ đọc thật. Dừng API để kết thúc lab. Không mở cổng 8091 ra ngoài loopback.

## Giới hạn
20 giây là hạn chấp nhận đề xuất, không phải deadline hoàn tất request. Sau khi request commit đã được gửi, việc đóng tab không thể thu hồi một yêu cầu đang xử lý. Không tự retry. UI khóa khi phản hồi không rõ; lỗi adapter/đọc lại khóa lab ở server cho tới khi khởi động lại. Kiểm tra tình trạng trước khi mở lại. Cờ health device_control=False giữ tương thích với các route cũ, led_lab_mode mô tả lab riêng. Xác nhận màn hình chỉ là bảo vệ của lab, không phải xác nhận vật lý. Chưa biên dịch Flutter/chạy ASR thật/Gateway thật trong môi trường tạo bản vá. Test mới dùng ASR/classifier giả lập, RAM transport và HTTP mock, không điều khiển phần cứng. Các test liên quan đã chạy: 36 mới + 22 readonly + 24 mock + 18 adapter + 15 voice = 115 PASS. Không tuyên bố toàn bộ 189 test đã chạy.
