"""9.10C: loopback text/ASR/TTS preview; no device or persistent memory."""
import base64
import io
import json
import secrets
import subprocess
import sys
import time
import wave
from http.server import ThreadingHTTPServer
from .bien_audio_api import AudioPreview, audio_handler, RATE
from .bien_preview_api import ROOT, HOST, ORIGIN, MAX_BODY, EmptyMemory

MAX_WAV = 3 * 1024 * 1024


def validate_wav(raw):
    if type(raw) is not bytes or not 44 <= len(raw) <= MAX_WAV:
        raise ValueError('invalid WAV size')
    with wave.open(io.BytesIO(raw), 'rb') as w:
        if (w.getnchannels() != 1 or w.getsampwidth() != 2 or
                not 8000 <= w.getframerate() <= 48000 or
                not 0 < w.getnframes() <= w.getframerate()*60):
            raise ValueError('invalid WAV format')
        if len(w.readframes(w.getnframes())) != w.getnframes()*2:
            raise ValueError('incomplete WAV')
    return raw


def synthesize_local(text):
    # One-shot subprocess: reuse installed Piper environment, no temporary files.
    python = ROOT/'.venv_tts'/'Scripts'/'python.exe'
    if not python.is_file():
        raise RuntimeError('TTS environment missing')
    proc = subprocess.run([str(python), '-X', 'utf8', '-m', 'app.web.bien_tts_worker'],
                          cwd=str(ROOT), input=json.dumps({'text':text}, ensure_ascii=False).encode('utf-8'),
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=45, check=True)
    return validate_wav(proc.stdout)


class SpeechPreview(AudioPreview):
    def __init__(self, factory, detect, infer, synthesize=synthesize_local):
        super().__init__(factory, detect, infer)
        self.synthesize = synthesize

    def speak(self, text):
        if type(text) is not str or not 0 < len(text.strip()) <= 600:
            return 400, {'error':'invalid_input'}
        if not self.lock.acquire(blocking=False):
            return 409, {'error':'busy'}
        try:
            start = time.perf_counter()
            raw = validate_wav(self.synthesize(text.strip()))
            elapsed = round(time.perf_counter()-start, 3)
            print(f'TTS_PREVIEW | WAV bytes={len(raw)} | elapsed={elapsed:.3f}s', flush=True)
            return 200, {'wav_base64':base64.b64encode(raw).decode('ascii'),
                         'tts_seconds':elapsed, 'preview_only':True}
        except Exception:
            return 503, {'error':'local_tts_unavailable'}
        finally:
            self.lock.release()


def speech_handler(preview, token, host=HOST):
    base = audio_handler(preview, token, host)
    class Handler(base):
        def do_GET(self):
            if self.path != '/bien/health':
                return super().do_GET()
            if self._auth():
                self._send(200, {'status':'ok','phase':'9.10C','preview_only':True,
                                 'context':False,'audio':True,'tts':True})
        def do_OPTIONS(self):
            if self.path != '/bien/tts':
                return super().do_OPTIONS()
            if not self._allowed_origin():
                self._send(403); return
            if self.headers.get('Access-Control-Request-Method') != 'POST':
                self._send(405); return
            headers = {h.strip().lower() for h in self.headers.get('Access-Control-Request-Headers','').split(',') if h.strip()}
            if not headers <= {'authorization','content-type'}:
                self._send(403); return
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin', ORIGIN)
            self.send_header('Access-Control-Allow-Methods','POST')
            self.send_header('Access-Control-Allow-Headers','Authorization, Content-Type')
            self.send_header('Vary','Origin')
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Length','0')
            self.end_headers()
        def do_POST(self):
            if self.path != '/bien/tts':
                return super().do_POST()
            if not self._auth(): return
            if self.headers.get_all('Transfer-Encoding') or self.headers.get_all('Content-Type') != ['application/json']:
                self._send(415, {'error':'invalid_content_type'}); return
            try:
                lengths = self.headers.get_all('Content-Length') or []
                if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit(): raise ValueError()
                size = int(lengths[0])
                if not 0 < size <= MAX_BODY: raise ValueError()
                data = json.loads(self._read_payload(size).decode('utf-8'))
                if type(data) is not dict or set(data) != {'text'} or type(data['text']) is not str or not 0 < len(data['text'].strip()) <= 600: raise ValueError()
            except (ValueError, UnicodeError, OSError, RecursionError):
                self._send(400, {'error':'invalid_input'}); return
            self._send(*preview.speak(data['text']))
    return Handler


def main():
    import numpy as np
    import torch
    from transformers import AutoProcessor, AutoModelForMultimodalLM
    from silero_vad import load_silero_vad, get_speech_timestamps
    from app.llm.bien_semantic_chat import SemanticPreviewChat
    sys.path.insert(0, str(ROOT/'benchmarks'))
    from test_qwen_asr_context import MODEL_PATH, HOTWORDS, transcribe
    torch.set_num_threads(6)
    print('Checking local Piper TTS...', flush=True)
    synthesize_local('Tôi tên là Biển.')
    print('TTS startup check: PASS', flush=True)
    print('Loading local Silero VAD + Qwen ASR...', flush=True)
    vad = load_silero_vad(onnx=False)
    def detect(audio):
        return get_speech_timestamps(torch.from_numpy(audio), vad, sampling_rate=RATE, threshold=.5, min_speech_duration_ms=150, speech_pad_ms=200, return_seconds=False)
    if detect(np.zeros(RATE, dtype=np.float32)):
        raise RuntimeError('VAD silence check failed')
    processor = AutoProcessor.from_pretrained(str(MODEL_PATH), local_files_only=True)
    model = AutoModelForMultimodalLM.from_pretrained(str(MODEL_PATH), dtype=torch.float32, local_files_only=True).to('cpu').eval()
    preview = SpeechPreview(lambda: SemanticPreviewChat(ROOT, EmptyMemory()), detect, lambda audio: transcribe(processor, model, audio, HOTWORDS)[0])
    token = secrets.token_urlsafe(32)
    with ThreadingHTTPServer(('127.0.0.1',8091), speech_handler(preview,token)) as server:
        print('9.10C | text + ASR + TTS preview | no device calls', flush=True)
        print('Allowed browser origin:', ORIGIN, flush=True)
        print('Temporary BIEN preview token (do not share):',token,flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
if __name__ == '__main__': main()
