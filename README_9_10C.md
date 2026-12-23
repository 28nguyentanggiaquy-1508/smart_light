# 9.10C - Biển AI TTS preview

Requires the working 9.10B + HTTP fix 9.10B.1 + peak fix 9.10B.2, existing `.venv_asr`, `.venv_tts`, local Piper `app/tts/bien_tts.py` and llama-server. The worker expects `BienTTS().synthesize(text)` to return `(wav_bytes, metrics)` as in 9.5; startup probes this without playing audio. No new dependencies, models or credentials. No Gateway calls. Windows localhost development only.

1. Extract into `C:\IOT\Exercise202`. Stop 9.10B API and Flutter, leave llama-server on 8088.
2. From project root: `& .\bien_ai\.venv\Scripts\python.exe -X utf8 .\tools\install_bien_9_10c.py --root .` then repeat with `--apply` if DRY_RUN_PASS. Stop if STOP appears; installer checks previous Dart files and saves .pre910c.bak. Only updates preview page/service and index.html.
3. From bien_ai: `& .\.venv_asr\Scripts\python.exe -X utf8 -m unittest discover -s tests -p "test_bien_tts_api_9_10c.py" -v` (20 tests); optionally pattern `test_bien*api_9_10*.py` (73 with all earlier files).
4. `& .\.venv_asr\Scripts\python.exe -X utf8 -m app.web.bien_tts_api` (8091). Keep token private; use new token to reconnect.
5. From smart_light_app: `flutter analyze`, `flutter run -d chrome --web-hostname 127.0.0.1 --web-port 8092`.
6. Ask a question or dictate and send. The latest reply is synthesized in RAM; click “Phát câu trả lời mới nhất”, then “Dừng phát” if needed. Mic is disabled during playback. No autoplay; no model call on replay. New reply clears previous WAV. Text is preserved if synthesis fails. No persistent recordings, TTS files or history. One-shot Piper process per synthesis (startup overhead), timeout 45s, WAV cap 3 MiB/60s.

If startup TTS probe fails, do not replace dependencies blindly. Check `.venv_tts` and the local `BienTTS.synthesize` signature. If the 9.10B files differ, keep local changes and inspect installer STOP. To roll back, restore the three `.pre910c.bak` files and run the original `app.web.bien_audio_api` again. The original Python modules remain unchanged.

Validated: 73 API tests including 20 new mocked TTS tests, JS syntax, installer dry-run/apply/idempotence on reconstructed B baseline. Not validated: actual Piper worker on Windows, Dart compilation, microphone or browser playback. Existing 9.10B.2 audio gate unchanged. No deployment to LAN/iPhone or control of ESP32.
