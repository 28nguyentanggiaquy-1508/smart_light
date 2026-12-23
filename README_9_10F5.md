# 9.10F.5 – LAN device preview (RAM + read-only)

Baseline: 9.10F.4 accepted, plus E.1 and E.4.2 modules already installed.

- Only /bien/mock-chat (POST), /bien/mock-state (GET), /bien/device-state (GET) added to the LAN API allowlist. Existing F.4 speech/session routes retained. The simulated device is one RAM state shared by clients of this API process, reset OFF on restart. No real actuation route. Wake/ordinary chat remain preview-only for control. Fixed state questions in ordinary chat route to ReadOnlyGateway, which uses only GET /api/health and GET /api/device/state on 127.0.0.1:8090. UNKNOWN on stale/unavailable status. This is reported controller state, not measured light.
- The existing separate Smart Light web routes and their original permissions are unchanged; this is not a global read-only restriction on Smart Light Gateway.
- API binds only 127.0.0.1:8093. Nginx exact paths, same-origin HTTPS, token auth, no proxy retry, no API caching. Gateway token stays in server RAM; BIEN LAN token is separate. No ngrok, public forwarding or firewall changes. Do not share tokens.
- No models, firmware, JS audio changes, or additional Python dependencies. Desktop baseline unchanged except the shared Dart files' LAN branch. LED Lab routes are NOT proxied. No hardware wiring required.

## Install (PowerShell, root C:\IOT\Exercise202)
Stop old LAN API and any Flutter dev process. Keep llama-server and Gateway running.

```powershell
cd C:\IOT\Exercise202
& .\bien_ai\.venv\Scripts\python.exe -X utf8 .\tools\install_bien_9_10f5.py --root .
# Only after DRY_RUN_PASS:
& .\bien_ai\.venv\Scripts\python.exe -X utf8 .\tools\install_bien_9_10f5.py --root . --apply
```

On STOP do not overwrite; inspect baseline. Backups under tools/backups_9_10f5. To roll back, stop web and API, restore the three original files from backup (remove .pre910f5.bak suffix), rebuild PWA/offline assets and restart F.4 API and web containers. Preserve other local changes.

```powershell
cd C:\IOT\Exercise202\bien_ai
$asrPython = '.\.venv_asr\Scripts\python.exe'
& $asrPython -X utf8 -m unittest discover -s tests -p 'test_bien_lan*api_9_10f*.py' -v
$lanIp = Read-Host 'Nhap IPv4 Wi-Fi cua laptop'
& $asrPython -X utf8 -m app.web.bien_lan_device_api --lan-ip $lanIp
```
Expected 82 LAN tests with complete F.2–F.5. Enter existing Gateway token at hidden prompt. Use new BIEN LAN token in Flutter.

Rebuild and deploy exactly as F.4: flutter analyze, stop web and web-lan, build_web.ps1, offline_8g6/prepare_offline.py, check_bien_lan_9_10f1.py, recreate web/web-lan only with the existing compose/env, nginx -t. Keep Gateway/MQTT and LLM running. Open updated HTTPS PWA on iPhone. No private keys/audio in static assets.

## Acceptance
1. Connect, read real controller state by button and voice (ordinary mode). Compare state to current Gateway; stale/offline reports UNKNOWN, not guessed state.
2. Enable RAM-only mock mode, start manually, voice ON/OFF/duplicate/negation. Initial OFF, ON twice then OFF -> 2 state changes, zero real actuation. Read-only button hidden in mock mode; read question asks to exit mock mode. Poll while idle, stop API -> unknown/locked, reconnect with new token after restart. No replay.
3. Ordinary chat and wake retained; wake is unavailable while mock mode enabled. No LED Lab button on LAN. Audio foreground only.

## Verification in packaging environment
18 new HTTP tests + 64 existing LAN tests = 82 PASS. 22 existing read-only + 24 mock API tests PASS. 24 Nginx HTTPS proxy checks PASS with fake models and fake reader. Installer dry-run/apply/reapply PASS. No Flutter SDK, real Windows Docker, Safari, Qwen/Piper or physical Gateway test in packaging environment. Existing E.4.2 GET-only code reused, no new real control transport.
