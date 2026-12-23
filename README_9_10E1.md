# 9.10E.1 – RAM-only mock Device Tool API

Extract into C:\IOT\Exercise202. This archive adds three new Python files only. No installer or changes to existing Flutter, Docker, Gateway, firmware, ASR, TTS files. Requires the already working 9.10D.2 baseline and 9.9C.3B.2 adapter.

## Scope

- `POST /bien/mock-chat` accepts JSON `{ "text": "Bật đèn đi.", "history": [] }`.
- `GET /bien/mock-state` exposes internal simulator state, command and control request counts and fault latch. `ram_state` is not confirmation of a real device state; in a lost-response simulation it can differ from confirmed state.
- `GET /bien/health` retains phase `9.10D.2` for compatibility with current Flutter client, adds `mock_phase: 9.10E.1`, `mock_tools: true`, `device_control: false`.
- All existing D.2 routes remain preview-only; only the new mock-chat route changes RAM. Existing Flutter does not call it yet. No real Gateway client or token, no MQTT, no hardware operation. Restart server to clear simulator state and fault latch. No persistent transcript or audio storage added. Explicitly loopback-only, same existing origin + token checks. Never expose this server publicly.

## Windows quick start

Keep Qwen llama-server running. Stop old `bien_wake_api` on port 8091. No need to stop Docker or Flutter. In terminal 3:

```powershell
cd C:\IOT\Exercise202\bien_ai
$asrPython = '.\.venv_asr\Scripts\python.exe'
& $asrPython -X utf8 -m unittest discover -s tests -p 'test_bien_mock_api_9_10e1.py' -v
& $asrPython -X utf8 -m app.web.bien_mock_tool_api
```

In a separate terminal (or reuse Docker diagnostic terminal):

```powershell
cd C:\IOT\Exercise202\bien_ai
& .\.venv\Scripts\python.exe -X utf8 .\benchmarks\test_bien_mock_tool_9_10e1.py
```

Enter the current temporary BIEN preview token (not Gateway token). Expect 8/8 if Qwen classifies the test phrases correctly; stops at first mismatch without retry. This is a development test, not independent accuracy acceptance. Requires fresh RAM state OFF, zero counters. Stop old API and restart with `--fault offline` or `--fault lost_response` to run fault diagnostics, respectively pass `--expect-fault offline` or `--expect-fault lost_response` to the benchmark. Each requires the new token and fresh server. Restart without fault for normal use. Existing Flutter must reconnect with each new token.

## Verification in build environment

24/24 new tests on loopback HTTP, injected classifier/model responses; 57/57 targeted old tests (18 Gateway adapter, 15 semantic chat, 24 hybrid guard). CLI 8/8 normal, 2/2 offline, 2/2 lost_response with simulated classifier. Python compile checked. This is not a full historical API regression: the standalone 9.10B.1 patch is not in the available archives. The new handler implements exact-length body read locally without changing earlier files. No test of actual Qwen/Windows/microphone/Piper/Flutter performed here. E.2 will handle Flutter integration after this stage.
