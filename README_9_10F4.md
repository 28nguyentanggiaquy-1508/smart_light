# 9.10F.4 — HTTPS LAN foreground conversation + wake preview

Prerequisite: installed 9.10F.3, previous D.1/D.2 Python modules, B.2 audio gate, local ASR/TTS environments and working F.3 HTTPS PWA. No new models or packages. No device routes on port 8093. No Internet services. No automatic background or lock-screen capture. The token is temporary and private.

## Install (PowerShell)

Extract to C:\IOT\Exercise202. Stop the F.3 Python API and Flutter dev instance if running. Keep Docker Gateway and llama-server. From project root:

```powershell
& .\bien_ai\.venv\Scripts\python.exe -X utf8 .\tools\install_bien_9_10f4.py --root .
& .\bien_ai\.venv\Scripts\python.exe -X utf8 .\tools\install_bien_9_10f4.py --root . --apply
```

Apply only after DRY_RUN_PASS. STOP means baseline or backup differs; do not manually overwrite. Seven files patched with backups under tools/backups_9_10f4. Rollback: stop API and Web containers, restore those seven backups to original paths, restart F.3 API, rebuild PWA/cache and recreate Web containers. F.4 Python files are additive.

```powershell
cd C:\IOT\Exercise202\bien_ai
$asrPython = '.\.venv_asr\Scripts\python.exe'
& $asrPython -X utf8 -m unittest discover -s tests -p 'test_bien_lan*api_9_10f*.py' -v
$lanIp = Read-Host 'Nhap IPv4 Wi-Fi cua laptop'
& $asrPython -X utf8 -m app.web.bien_lan_session_api --lan-ip $lanIp
```

Expected 64 tests if F.2, F.3, F.4 tests all present. New token; do not share. Keep API bound to loopback only, use same HTTPS Nginx LAN proxy on 8443. Do not use ngrok or expose Python ports.

Build with `flutter analyze` and existing F.3 procedure: stop web/web-lan only, `build_web.ps1`, `offline_8g6/prepare_offline.py --web-root .\build\web_public`, run `tools/check_bien_lan_9_10f1.py` on web_public, recreate web and web-lan using existing compose env, verify `nginx -t`. Close/reopen Safari/PWA and connect using new token. F.3 API still supported by new Flutter client for text/ASR/TTS only, no session.

## Acceptance

1. First use Bắt đầu hội thoại; ask name, MQTT, previous question. Speak only when listening. 6-second fixed captures, 30-second listening deadline (does not count synthesis/LLM time), max 6 history pairs and 3800 UTF-8 bytes. History is client RAM per session, not durable. Display history remains until disconnect. Server processes submitted context statelessly. End by button, exact stop phrase, silence or leaving foreground. Microphone tracks stop before processing/playback. HTTP inference already submitted may finish after session closes; UI discards stale results.
2. Only after normal conversation works, try Chờ gọi Biển ơi. Exact phrase alone; both ASRs must agree. No command suffix allowed. Standby max 30 seconds; no automatic rearm. A/B false accept and false reject still possible. No device authority.
3. Verify silence, explicit stop, hiding tab, locking screen and switching apps close the session and mic; return must require explicit start. Confirm text/manual audio fallback still works. Safari can suspend audio or require another gesture; session stops on failure, latest answer WAV can be replayed manually. No background wake.
4. No device commands. Tests use fake models and HTTP, not real Safari or model inference. If Safari shows a permission prompt each capture, autoplay blocks, or mic does not stop, stop the session and send exact error (no token). Do not disable browser security.
