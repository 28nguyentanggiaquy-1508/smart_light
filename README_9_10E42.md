# 9.10E.4.2 — Read-only device state

Prerequisites: accepted 9.10E.3 Flutter source, E.1 Mock Tool API, running 4B Gateway at 127.0.0.1:8090, successful preflight, existing local Qwen/Piper/Silero runtimes. No new dependencies or firmware changes.

Real Gateway access is limited to GET /api/health and GET /api/device/state, via fixed loopback transport with no redirects or proxies. No POST, sync, MQTT, BLE, SoftAP or control adapter for the actual device. RAM simulation remains separate. Gateway token is entered privately at process startup, held in RAM and not returned to the browser. The Gateway's original token may itself authorize control; the new API is read-only by implementation, not by a new Gateway permission. Do not expose the preview API outside loopback.

## Install
Extract into C:\IOT\Exercise202. Stop Flutter and Mock Tool API, keep Docker and llama-server running.

```powershell
cd C:\IOT\Exercise202
& .\bien_ai\.venv\Scripts\python.exe -X utf8 .\tools\install_bien_9_10e42.py --root .
& .\bien_ai\.venv\Scripts\python.exe -X utf8 .\tools\install_bien_9_10e42.py --root . --apply
```
Only apply after DRY_RUN_PASS (or ALREADY_INSTALLED). STOP means do not overwrite. Installer validates exact E.3 file hashes and keeps .pre910e42.bak backups.

## Tests and run
```powershell
cd C:\IOT\Exercise202\bien_ai
$asrPython = '.\.venv_asr\Scripts\python.exe'
& $asrPython -X utf8 -m unittest discover -s tests -p 'test_bien_readonly_api_9_10e42.py' -v
& $asrPython -X utf8 -m unittest discover -s tests -p 'test_bien*api_9_10*.py' -v
& $asrPython -X utf8 -m app.web.bien_readonly_device_api
```
Enter the Gateway token (hidden). Use the newly printed BIEN token in Flutter; do not share either token.

```powershell
cd C:\IOT\Exercise202\smart_light_app
flutter analyze
flutter run -d chrome --web-hostname 127.0.0.1 --web-port 8092
```
With mock mode off, click “Đọc trạng thái đèn thật (chỉ đọc)” or type/say “Đèn thật đang bật hay tắt?”. Also supported: “Trạng thái đèn thật”, “Đèn thật đang ở trạng thái nào”, “Kiểm tra trạng thái đèn thật”, “Đèn thật đang bật không”, “Đèn thật đang tắt không”. The route is device_read_only, with deterministic response and server timestamp. Status is a snapshot of controller readback, not proof of visible light; it expires and must be read again for new information. No polling of the real device, no sync request, no retries. Missing/invalid/stale (>12s, including read duration) information yields UNKNOWN. Voice queries must match the fixed phrases after NFC/case/whitespace normalization; other questions are normal model preview, not verified readbacks. In mock mode those read questions produce a notice, not a real read. The authenticated GET /bien/device-state endpoint exposes structured read-only state, while the Flutter button uses the ordinary chat endpoint to preserve TTS and history behavior.

Validation in build environment: 22 new tests + 24 existing E.1 tests passed; installer dry-run/apply/idempotence passed with E.3 baseline extracted from installer. No actual local Gateway, microphone, Piper/Qwen models, or Flutter SDK available in build environment. Expected full suite count on user machine: 131 prior + 22 new = 153, if test files unchanged. Do not infer hardware acceptance from mocked tests.
