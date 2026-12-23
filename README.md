# Smart Light · ESP32-C3 và Flutter

Smart Light điều khiển đèn qua relay trên ESP32-C3. Trên iPhone, người dùng mở ứng dụng Flutter Web bằng Safari để bật, tắt và xem trạng thái đèn trong mạng Wi-Fi. Máy tính trong mạng chạy Gateway, Mosquitto và trợ lý tiếng Việt **Biển**.

> **Phạm vi bản 9.10F.5 trên mạng LAN**
> Nút bật và tắt của Smart Light có thể điều khiển relay thật. Biển có thể trả lời câu hỏi về trạng thái bộ điều khiển. Khi thử lệnh thoại bật hoặc tắt ở chế độ mô phỏng, chỉ trạng thái trong bộ nhớ của máy chủ thay đổi. Micro và loa dùng cho cuộc hội thoại nằm trên điện thoại. Bộ INMP441 và MAX98357A gắn với ESP32-C3 đang được thử nghiệm riêng.

## Chọn cách sử dụng

| Mục đích | Cách thực hiện | Điều kiện |
| --- | --- | --- |
| Điều khiển đèn trên iPhone | Mở Smart Light qua HTTPS, kết nối Gateway và dùng nút ON/OFF | iPhone truy cập được máy tính, Gateway kết nối được broker, ESP32-C3 đã kết nối MQTT |
| Trò chuyện với Biển | Mở trang Biển, kết nối bằng token phiên, nhập chữ hoặc dùng micro | Máy tính chạy dịch vụ AI và có sẵn các mô hình |
| Hỏi “Đèn đang bật hay tắt?” | Dùng chế độ hội thoại thông thường | Gateway có trạng thái gần đây của bộ điều khiển |
| Thử câu “Trời tối quá, bật đèn giúp tôi” | Bật chế độ mô phỏng rồi bắt đầu phiên | Quan sát trạng thái mô phỏng, relay thật giữ nguyên |
| Kết nối trực tiếp | Dùng chế độ SoftAP Direct hoặc BLE trên nền tảng hỗ trợ | Chọn đúng chế độ trên thiết bị và ứng dụng |

Khi đã có đủ phần mềm và mô hình trên máy, luồng LAN có thể hoạt động khi mất Internet. Máy tính, Wi-Fi và các dịch vụ cục bộ vẫn phải hoạt động. Tải được giao diện từ bộ nhớ đệm chưa đủ để xác nhận thiết bị đang trực tuyến.

## Kiến trúc

```mermaid
flowchart TD
    UI["Flutter Web trên iPhone"] -->|"HTTPS · 8443"| WEB["Nginx"]
    WEB -->|"/api"| GW["Smart Light Gateway"]
    GW <-->|"MQTT"| MQ["Mosquitto"]
    MQ <-->|"Lệnh và trạng thái"| ESP["ESP32-C3"]
    ESP -->|"GPIO4"| R["Relay"]
    WEB -->|"/bien"| AI["Biển · API LAN"]
    AI -->|"Đọc trạng thái"| GW
    AI -->|"Giọng nói và hội thoại"| ML["Mô hình trên máy tính"]
    AI -->|"Thử lệnh"| MOCK["Đèn mô phỏng trong RAM"]
```

Firmware dùng `light_controller` để quản lý trạng thái relay. Gateway nhận trạng thái do bộ điều khiển gửi về. Nếu dữ liệu quá cũ hoặc mất kết nối, Biển trả về `UNKNOWN`. Dự án chưa dùng cảm biến để xác nhận bóng đèn thực sự phát sáng.

## Cấu trúc mã nguồn

| Đường dẫn | Nội dung |
| --- | --- |
| [firmware-esp32c3/](firmware-esp32c3/) | Firmware ESP-IDF, điều khiển relay, MQTT, BLE, SoftAP và cấu hình lại mạng |
| [smart_light_app/](smart_light_app/) | Ứng dụng Flutter, quản lý kết nối, trang điều khiển và giao diện Biển |
| [gateway/](gateway/) | API kết nối giao diện web với MQTT |
| [mosquitto/](mosquitto/) | Cấu hình broker MQTT |
| [broker_discovery/](broker_discovery/) | Công cụ hỗ trợ tìm broker |
| [nginx/](nginx/) | Phục vụ giao diện, chuyển tiếp yêu cầu API và cấu hình HTTPS trong LAN |
| [bien_ai/](bien_ai/) | Mã Python, cấu hình, kiểm thử và công cụ đánh giá trợ lý |
| [tools/](tools/) | Các công cụ cài đặt và kiểm tra theo từng phiên bản |

## Chuẩn bị trên Windows

Các lệnh bên dưới dùng PowerShell. Bắt đầu ở thư mục gốc của dự án, nơi có `docker-compose.yml`. Dùng Docker Desktop với Compose, Flutter SDK, Python và ESP-IDF 5.3.6 cho ESP32-C3. Chỉ cần ESP-IDF khi biên dịch hoặc nạp firmware.

**Trước khi chạy trên máy mới**, chuẩn bị các thành phần được lưu riêng. Sao chép mã nguồn từ GitHub chưa đủ để khởi động toàn bộ hệ thống.

| Thành phần | Cần chuẩn bị |
| --- | --- |
| MQTT | Volume Docker ngoài `exercise202-auth` đã chứa dữ liệu xác thực phù hợp với cấu hình Mosquitto. Volume rỗng sẽ thiếu tài khoản broker. |
| Gateway | Đặt `MQTT_USERNAME`, `MQTT_PASSWORD` và `GATEWAY_TOKEN` trong môi trường chạy Compose hoặc tệp `.env` riêng tại thư mục gốc. |
| HTTPS cho iPhone | `LAN_IP` là IPv4 Wi-Fi của máy tính. `LAN_TLS_DIR` trỏ tới thư mục ngoài dự án chứa `server.pem` và `server-key.pem`. Chứng chỉ cần khớp với địa chỉ truy cập và được iPhone tin cậy. |
| ESP32-C3 | Cấu hình ESP-IDF, bảng phân vùng và các tệp cấu hình riêng mà mã nguồn yêu cầu, gồm `mqtt_config.h` và `provisioning_config.h` nếu được include. |
| Biển | Môi trường Python cục bộ, mô hình nhận dạng giọng nói, tổng hợp tiếng nói và máy chủ mô hình hội thoại. Xem phần Biển bên dưới. |

Không đưa mật khẩu, token thật, khóa riêng, hồ sơ người dùng, bản ghi âm hoặc trọng số mô hình vào Git hay thư mục web công khai. Không chép khóa riêng của máy chủ sang điện thoại.

### 1. Kiểm tra và tạo giao diện web

Chạy từ thư mục gốc. Nếu đang cập nhật một hệ thống đã chạy, xem mục **Cập nhật riêng giao diện** bên dưới trước khi tạo lại thư mục web.

```powershell
Push-Location .\smart_light_app
flutter pub get
flutter analyze
flutter test
.\build_web.ps1
python .\offline_8g6\prepare_offline.py --web-root .\build\web_public
Test-Path .\build\web_public\index.html
Pop-Location
```

Kiểm tra kết quả từng lệnh. Chỉ triển khai khi quá trình tạo web thành công và `Test-Path` trả về `True`. Nginx dùng thư mục `build/web_public`. Từ thư mục gốc, kiểm tra tài nguyên web trước khi triển khai.

```powershell
python .\tools\check_bien_lan_9_10f1.py --web-root .\smart_light_app\build\web_public
```

### 2. Khởi động dịch vụ lần đầu

Dùng cùng cửa sổ PowerShell cho các lệnh Compose. Tệp cơ sở chạy Mosquitto, tệp deploy bổ sung Gateway và web, tệp LAN bổ sung HTTPS cho iPhone.

```powershell
$composeFiles = @(
    '-f', 'docker-compose.yml',
    '-f', 'docker-compose.deploy.yml',
    '-f', 'docker-compose.lan.yml'
)
docker volume inspect exercise202-auth --format '{{.Name}}'
docker compose @composeFiles config --quiet
```

Nếu volume bị thiếu hoặc Compose báo thiếu biến, hoàn tất cấu hình trước. Khi các điều kiện đã đủ, chạy lần lượt các lệnh sau.

```powershell
docker compose @composeFiles up -d --build
docker compose @composeFiles ps
docker compose @composeFiles exec -T web-lan nginx -t
Invoke-RestMethod -Uri 'http://127.0.0.1:8090/api/health'
```

Đợi Gateway và web khởi động xong rồi kiểm tra lại nếu cần. Phản hồi từ `/api/health` chỉ xác nhận API có phản hồi. Hãy kiểm tra thêm kết nối MQTT và trạng thái thiết bị trên giao diện.

| Nơi kết nối | Địa chỉ hoặc cổng |
| --- | --- |
| Gateway trong Docker tới broker | `mosquitto:1883` |
| ESP32-C3 tới broker qua Wi-Fi | IPv4 của máy tính, cổng `1884` theo Compose cơ sở |
| Trình duyệt trên máy tính | `http://127.0.0.1:8090` |
| Safari trên iPhone | `https://<IPv4-Wi-Fi-của-máy-tính>:8443` |
| API Biển trên máy tính | `127.0.0.1:8093`, giao diện LAN truy cập qua Nginx |

### 3. Chuẩn bị ESP32-C3

Nếu thiết bị đã chạy đúng firmware và đang báo trạng thái qua MQTT, có thể chuyển sang bước 4. Khi cần biên dịch, mở terminal ESP-IDF ở thư mục dự án. Kiểm tra target `esp32c3`, flash 4 MB và bảng phân vùng theo [partitions.csv](firmware-esp32c3/partitions.csv).

```powershell
Push-Location .\firmware-esp32c3
idf.py build
idf.py size
```

Sau khi build thành công, thay `COM10` bằng cổng USB thực tế. Lệnh nạp sẽ thay ứng dụng đang chạy trên bo mạch, kể cả chương trình thử âm thanh nếu có.

```powershell
idf.py -p COM10 flash monitor
Pop-Location
```

Nhấn `Ctrl+]` để thoát monitor. Khi chưa có cấu hình mạng, dùng luồng thiết lập Wi-Fi và MQTT của firmware. Kiểm tra thiết bị kết nối được tới địa chỉ broker trong LAN. Sau khi thiết lập, bo mạch có thể chạy khi được cấp nguồn mà không cần mở monitor.

### 4. Kiểm tra trên iPhone

1. Kết nối iPhone vào cùng mạng Wi-Fi với máy tính và mở địa chỉ HTTPS ở bảng trên bằng Safari.
2. Xác nhận trang tải được với chứng chỉ hợp lệ. Có thể dùng **Thêm vào Màn hình chính** để mở dưới dạng ứng dụng web.
3. Kết nối Gateway bằng thông tin đã cấu hình. Yêu cầu đồng bộ trạng thái trước khi thử điều khiển.
4. Khi thiết bị sẵn sàng, thử bật rồi tắt bằng nút trên trang điều khiển. Đối chiếu trạng thái hiển thị với relay thực tế.
5. Thử mở lại giao diện và đồng bộ. Nếu trạng thái chưa xác định, kiểm tra kết nối trước khi gửi thêm lệnh.

## Chạy Biển trong mạng LAN

Phần này dùng API 9.10F.5. Có thể kiểm tra giao diện điều khiển đèn trước khi chạy Biển. Để dùng giọng nói, chuẩn bị các môi trường `.venv`, `.venv_asr` và `.venv_tts` theo cấu hình dự án, các mô hình Silero VAD, Qwen ASR, Piper và `llama-server` cục bộ trên cổng `8088`. Giữ Gateway hoạt động để đọc được trạng thái thật.

Trong một cửa sổ PowerShell khác, bắt đầu từ thư mục gốc. Các biến chế độ ngoại tuyến dưới đây giả định mô hình đã có sẵn trên máy.

```powershell
Set-Location .\bien_ai
$asrPython = '.\.venv_asr\Scripts\python.exe'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_HUB_DISABLE_TELEMETRY = '1'
& $asrPython -X utf8 -m unittest discover -s tests -p 'test_bien_lan*api_9_10f*.py' -v
```

Kiểm tra có bài thử được chạy và kết quả thành công. Dừng phiên API Biển cũ nếu đang chiếm cổng 8093, sau đó chạy trong cùng cửa sổ.

```powershell
$lanIp = Read-Host 'Nhap IPv4 Wi-Fi cua may tinh'
& $asrPython -X utf8 -m app.web.bien_lan_device_api --lan-ip $lanIp
```

Nhập token Gateway khi chương trình yêu cầu trong terminal. Trên trang Biển của iPhone, nhập **token BIỂN LAN** do phiên API vừa tạo. Hai token có mục đích riêng. Khi khởi động lại API, kết nối lại bằng token phiên mới.

| Thử nghiệm | Kết quả mong đợi |
| --- | --- |
| Cho phép micro, nói một câu và phát câu trả lời | Có văn bản nhận dạng và âm thanh phát trên điện thoại |
| Hỏi trạng thái trong chế độ thông thường | Kết quả khớp với trạng thái gần đây của Gateway hoặc báo `UNKNOWN` |
| Mở phiên mô phỏng mới, lần lượt bật, bật, tắt | Hai lần đổi trạng thái mô phỏng, relay thật giữ nguyên |
| Tắt API Biển trong khi thử mô phỏng | Giao diện báo mất kết nối hoặc khóa chức năng, không tự phát lại lệnh cũ |

Trạng thái mô phỏng được chia sẻ giữa các máy khách của cùng tiến trình API và trở về OFF khi tiến trình khởi động lại. Chế độ đánh thức tạm ngừng trong lúc mô phỏng. Giữ ứng dụng ở màn hình trước khi dùng micro.

## Cập nhật riêng giao diện

Khi MQTT và Gateway đang chạy ổn định, dùng lại biến `$composeFiles` ở bước 2 cùng cấu hình môi trường đang triển khai. Từ thư mục gốc, dừng hai dịch vụ web trước khi tạo lại tài nguyên.

```powershell
docker compose @composeFiles stop web web-lan
```

Chạy lại bước 1. Sau khi bản web mới đã qua kiểm tra, khởi động lại hai dịch vụ này.

```powershell
docker compose @composeFiles up -d --no-deps --no-build --pull never --force-recreate web web-lan
docker compose @composeFiles exec -T web nginx -t
docker compose @composeFiles exec -T web-lan nginx -t
docker compose @composeFiles ps
```

Đóng cửa sổ web cũ và mở lại ứng dụng trên iPhone. Quy trình này dành cho thay đổi giao diện hoặc cấu hình Nginx khi các image đã có sẵn.

## Xử lý sự cố

| Hiện tượng | Kiểm tra trước |
| --- | --- |
| Máy tính mở được trang nhưng iPhone không vào được | IP Wi-Fi hiện tại, `LAN_IP`, chứng chỉ, cổng 8443 và khả năng liên lạc giữa hai máy trong Wi-Fi |
| Trang mở được nhưng không điều khiển được đèn | Token Gateway, trạng thái MQTT, tài khoản broker và địa chỉ broker mà ESP32-C3 đang lưu |
| Đổi mạng Wi-Fi | Cập nhật IP máy tính, địa chỉ broker và chứng chỉ nếu địa chỉ thay đổi. Kiểm tra cấu hình mạng trên bo mạch trước khi nạp lại firmware. |
| Safari không thu được tiếng | Kiểm tra HTTPS, quyền micro và ứng dụng đang ở màn hình trước |
| Biển báo lỗi xác thực sau khi khởi động lại | Dùng token BIỂN LAN của phiên mới |
| Biển hiểu câu bật đèn nhưng relay đứng yên | Kiểm tra đang dùng chế độ mô phỏng hay nút điều khiển thật. API Biển LAN 9.10F.5 chỉ đọc trạng thái thiết bị thật. |

## Tài liệu theo tính năng

Các liên kết dưới đây mở hướng dẫn cũ tại phiên bản `2b9f42c` trên GitHub.

- [Nhập văn bản](https://github.com/28nguyentanggiaquy-1508/smart_light/blob/2b9f42c06737616e406891c66e4af50dc6341b59/README_9_10A.md), [thu âm trên trình duyệt](https://github.com/28nguyentanggiaquy-1508/smart_light/blob/2b9f42c06737616e406891c66e4af50dc6341b59/README_9_10F3.md) và [phát tiếng nói](https://github.com/28nguyentanggiaquy-1508/smart_light/blob/2b9f42c06737616e406891c66e4af50dc6341b59/README_9_10C.md)
- [Phiên hội thoại](https://github.com/28nguyentanggiaquy-1508/smart_light/blob/2b9f42c06737616e406891c66e4af50dc6341b59/README_9_10D1.md) và [đánh thức trợ lý](https://github.com/28nguyentanggiaquy-1508/smart_light/blob/2b9f42c06737616e406891c66e4af50dc6341b59/README_9_10D2.md)
- [Mô phỏng thiết bị](https://github.com/28nguyentanggiaquy-1508/smart_light/blob/2b9f42c06737616e406891c66e4af50dc6341b59/README_9_10E1.md) và [đọc trạng thái thật](https://github.com/28nguyentanggiaquy-1508/smart_light/blob/2b9f42c06737616e406891c66e4af50dc6341b59/README_9_10E42.md)
- [Văn bản qua LAN](https://github.com/28nguyentanggiaquy-1508/smart_light/blob/2b9f42c06737616e406891c66e4af50dc6341b59/README_9_10F2.md), [giọng nói qua LAN](https://github.com/28nguyentanggiaquy-1508/smart_light/blob/2b9f42c06737616e406891c66e4af50dc6341b59/README_9_10F3.md), [phiên hội thoại qua LAN](https://github.com/28nguyentanggiaquy-1508/smart_light/blob/2b9f42c06737616e406891c66e4af50dc6341b59/README_9_10F4.md) và [trạng thái thiết bị qua LAN](https://github.com/28nguyentanggiaquy-1508/smart_light/blob/2b9f42c06737616e406891c66e4af50dc6341b59/README_9_10F5.md)

Các hướng dẫn theo phiên bản mô tả quá trình nâng cấp từ từng mốc mã nguồn. Nếu mã hiện tại đã có tính năng tương ứng, bỏ qua bước chạy lại trình cài đặt cũ.
