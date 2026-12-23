# 9.10E.2 — Flutter RAM mock

Requires installed D.2 Flutter files and running E.1 `app.web.bien_mock_tool_api` on 127.0.0.1:8091. No backend or real hardware changes.

Stop Flutter. From Exercise202: `& .\bien_ai\.venv\Scripts\python.exe -X utf8 .\tools\install_bien_9_10e2.py --root .` then repeat with `--apply` after DRY_RUN_PASS. STOP means baseline mismatch; do not overwrite. Backups `.pre910e2.bak`. Run flutter analyze and flutter run -d chrome --web-hostname 127.0.0.1 --web-port 8092. Connect using new BIEN token. Enable mock switch. Manual text or manual-start voice only. Wake remains preview-only. Snapshot after each successful request, not live polling. No real device calls, no retries. Mock mode is disabled after fault until reconnect; server latch persists until API restart. Stop API/restart with --fault offline or --fault lost_response for fault tests, then restart normal. Do not share tokens.

Tests: OFF initial; ON; duplicate ON; negation unchanged; OFF; knowledge question; preview mode unchanged; manual-start voice; fault locks controls; no retry. Dart compilation/browser audio require local validation.
