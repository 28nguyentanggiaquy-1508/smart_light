# 9.10D.1 – Manual-start voice conversation preview

Requires working 9.10C, 9.10B.2, installed local ASR/TTS and local llama-server. Extract the archive into `C:\IOT\Exercise202`. Stop Flutter and the old preview API. Keep llama-server running. Run installer dry-run, then --apply only if dry-run passes. Backups of both Dart files are created with suffix `.pre910d1.bak`; no other existing source is changed.

```powershell
cd C:\IOT\Exercise202
& .\bien_ai\.venv\Scripts\python.exe -X utf8 .\tools\install_bien_9_10d1.py --root .
& .\bien_ai\.venv\Scripts\python.exe -X utf8 .\tools\install_bien_9_10d1.py --root . --apply
cd bien_ai
$asrPython = '.\.venv_asr\Scripts\python.exe'
& $asrPython -X utf8 -m unittest discover -s tests -p 'test_bien*api_9_10*.py' -v
& $asrPython -X utf8 -m app.web.bien_session_api
```

In another terminal, run `flutter analyze` and `flutter run -d chrome --web-hostname 127.0.0.1 --web-port 8092` from `smart_light_app`. Enter the new temporary token locally; do not share it. Start conversation by clicking Bắt đầu hội thoại. Speak while Đang nghe is displayed. Recording uses existing six-second chunks, no barge-in. The mic is closed during inference and playback. After playback ends, a new capture starts. A 30-second timer during listening/ASR stops the session if no transcript is recognized. End with Dừng hội thoại or exact recognized phrase Kết thúc cuộc trò chuyện. Hidden/paused/detached app ends active session. If playback is blocked or another error occurs, session stops; manual replay remains available for the last WAV. An in-flight HTTP request may finish after stopping, but generation checks discard the result and block a new operation until the old one settles.

Context: up to six user/assistant pairs and 3800 UTF-8 bytes, in browser RAM only. Each session request rehydrates a fresh SemanticPreviewChat instance, no server session store. Ending clears context, not visible message history (logout clears messages). Manual text chat remains independent. No memory DB, audio recording files, real device calls, Wake Word, LAN, or Ngrok. Existing preview endpoints unchanged except health capability fields in the new module. No new dependencies.

Verified locally: 89 Python API unit tests passed (16 new, 73 previous); exact baseline installer dry-run/apply/idempotence/custom-source rejection; local fact and context routes through real SemanticPreviewChat without model inference. Flutter SDK and real audio models unavailable in test environment. Fixed-window capture may cut off long sentences. Browser autoplay and lifecycle need real testing. TTS still uses one-shot worker. No claims of offline phone operation or actual device control.
