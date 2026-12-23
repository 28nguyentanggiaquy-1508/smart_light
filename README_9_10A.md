# Biển AI 9.10A – Flutter Web text preview

Additive package for C:\IOT\Exercise202. Requires the existing 9.9B SemanticPreviewChat, Python .venv, Qwen llama-server at 127.0.0.1:8088, Flutter project with http dependency. No new dependencies. No ASR/TTS, device control, personal memory, persistent chat or remote access. Each question is independent. Browser history is RAM-only and capped. Not a release build.

Extract into project root. Run from root:

```powershell
& .\bien_ai\.venv\Scripts\python.exe -X utf8 .\tools\install_bien_9_10a.py --root .
& .\bien_ai\.venv\Scripts\python.exe -X utf8 .\tools\install_bien_9_10a.py --root . --apply
```

Patch creates gateway_control_page.dart.pre910a.bak. It adds only one import and one AppBar button. If patch stops, inspect the current source rather than overwriting. Native Android placeholder unchanged. To roll back restore the backup (only if no subsequent edits), or remove the two additions manually.

From bien_ai run:

```powershell
& .\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -p 'test_bien_preview_api_9_10a.py' -v
& .\.venv\Scripts\python.exe -X utf8 -m app.web.bien_preview_api
```

Keep llama-server running and keep the API terminal open. The temporary preview token is printed locally; do not share it. This is not the Gateway token or llama-server key. The API listens only on 127.0.0.1:8091, accepts only the selected exact origin, and has no actuation endpoints. No proxy/ngrok/port forwarding. Health means HTTP API is ready, not that the LLM is ready.

From smart_light_app in another terminal:

```powershell
flutter pub get
flutter analyze
flutter test
flutter run -d chrome --web-hostname 127.0.0.1 --web-port 8092
```

Use http://127.0.0.1:8092 exactly. Open the Biển AI sparkle button at the top. Enter preview token, connect, test name, MQTT, ON request and negation. ON is preview only, no actuation. The development origin 8092 does not proxy the existing Gateway API; existing control is not expected to work there. Keep the current Docker deployment at 8090 unchanged. Optional API flag --origin http://127.0.0.1:8090 is for later regression-tested deployment at that origin, not for LAN or ngrok. No production deployment at this phase.

Tests: 17 real local HTTP requests/logic tests with fake chat passed in authoring environment; patch idempotence tested on two saved GatewayControlPage variants and unknown source refusal. Flutter SDK unavailable in authoring environment; Dart analysis/build/UI runtime and actual Qwen inference must be verified on Windows. No acceptance of 9.9C.3B.4 claimed.
