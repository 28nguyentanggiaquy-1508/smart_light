# 9.10E.3 – Đồng bộ RAM trên Flutter

Yêu cầu: 9.10E.2 đã áp dụng; API `app.web.bien_mock_tool_api` 9.10E.1 ở chế độ normal. Không đổi firmware, Gateway, MQTT, model, backend. Chỉ mô phỏng RAM; không kết nối phần cứng.

Từ C:\IOT\Exercise202, dừng Flutter rồi chạy PowerShell:

```powershell
& .\bien_ai\.venv\Scripts\python.exe -X utf8 .\tools\install_bien_9_10e3.py --root .
& .\bien_ai\.venv\Scripts\python.exe -X utf8 .\tools\install_bien_9_10e3.py --root . --apply
cd smart_light_app
flutter analyze
flutter run -d chrome --web-hostname 127.0.0.1 --web-port 8092
```

Chỉ áp dụng sau DRY_RUN_PASS. STOP: không ghi đè; kiểm tra file. Installer sao lưu hai file Dart `.pre910e3.bak`. ALREADY_INSTALLED: không cần áp dụng lại.

Kiểm thử: bật chế độ RAM, theo dõi thời gian đọc thay đổi mỗi khoảng 3 giây khi rảnh; nút refresh chỉ GET. Không polling đồng thời khi đang hội thoại/thu âm/phát/đang gửi; đọc lại trước và sau mock-chat. Đọc timeout 5 giây, lỗi khóa điều khiển. Dừng API khi đang rảnh, chờ lỗi UNKNOWN; khởi động API normal lại, ngắt kết nối UI và nhập token mới, không tự gửi lại. API khởi động lại reset RAM. Trong phiên đang xử lý, trạng thái chỉ là ảnh chụp (có giờ đọc), không phải realtime. Khi tab ẩn dừng polling, vô hiệu hóa phản hồi cũ; khi hiện lại đọc mới nếu không khóa. Không kiểm thử điều khiển thật.

Kiểm tra phát triển: 6/6 tình huống installer, 24/24 test E.1 đạt. Bộ regression lịch sử dựng từ ZIP có sẵn: 125 test, 103 đạt và 22 lỗi do thiếu helper `_read_payload` trong bản vá B.1 không có trong các ZIP. E.3 không sửa Python. Chưa biên dịch Dart/Flutter hay kiểm thử trình duyệt thật. Tình trạng API trên máy người dùng cần kiểm chứng riêng.
