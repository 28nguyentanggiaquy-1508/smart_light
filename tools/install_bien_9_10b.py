"""9.10B loopback-only speech-to-text preview; no device calls or persistent audio."""
import os
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
import secrets
import sys
import time
from http.server import ThreadingHTTPServer
from .bien_preview_api import ROOT, HOST, ORIGIN, Preview, EmptyMemory, handler_for

RATE = 16000
MIN_BYTES = RATE * 2 // 2  # 0.5 s
MAX_BYTES = RATE * 2 * 6

class AudioPreview(Preview):
    def __init__(self, factory, detect, infer):
        super().__init__(factory)
        self.detect, self.infer = detect, infer

    def transcribe(self, raw):
        import numpy as np
        if len(raw) % 2 or not MIN_BYTES <= len(raw) <= MAX_BYTES:
            return 400, {'error': 'invalid_audio_length'}
        if not self.lock.acquire(blocking=False):
            return 409, {'error': 'busy'}
        try:
            audio = np.frombuffer(raw, dtype='<i2').astype(np.float32) / 32768.0
            if not np.any(audio) or not self.detect(audio):
                return 422, {'error': 'no_speech'}
            if float(np.max(np.abs(audio))) >= .99:
                return 422, {'error': 'clipping'}
            start = time.perf_counter()
            text = self.infer(audio)
            if type(text) is not str or not 0 < len(text.strip()) <= 600:
                return 422, {'error': 'invalid_transcript'}
            return 200, {'transcript': text.strip(), 'asr_seconds': round(time.perf_counter()-start, 3), 'preview_only': True}
        except Exception:
            return 503, {'error': 'local_asr_unavailable'}
        finally:
            self.lock.release()


def audio_handler(preview, token, host=HOST):
    base = handler_for(preview, token, ORIGIN, host)
    class Handler(base):
        def do_GET(self):
            if self.path != '/bien/health':
                return super().do_GET()
            if self._auth():
                self._send(200, {'status':'ok','phase':'9.10B','preview_only':True,'context':False,'audio':True})
        def do_OPTIONS(self):
            if self.path != '/bien/transcribe':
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
            if self.path != '/bien/transcribe':
                return super().do_POST()
            if not self._auth(): return
            if self.headers.get_all('Transfer-Encoding') or self.headers.get_all('Content-Type') != ['application/octet-stream']:
                self._send(415, {'error':'invalid_content_type'}); return
            try:
                lengths = self.headers.get_all('Content-Length') or []
                if len(lengths) != 1 or not lengths[0].isdigit(): raise ValueError()
                size = int(lengths[0])
                if size % 2 or not MIN_BYTES <= size <= MAX_BYTES: raise ValueError()
                raw = self._read_payload(size)
            except (ValueError, OSError):
                self._send(400, {'error':'invalid_audio_length'}); return
            self._send(*preview.transcribe(raw))
    return Handler


def main():
    import torch
    import numpy as np
    from transformers import AutoProcessor, AutoModelForMultimodalLM
    from silero_vad import load_silero_vad, get_speech_timestamps
    from app.llm.bien_semantic_chat import SemanticPreviewChat
    sys.path.insert(0, str(ROOT/'benchmarks'))
    from test_qwen_asr_context import MODEL_PATH, HOTWORDS, transcribe
    torch.set_num_threads(6)
    print('Loading local Silero VAD + Qwen ASR...', flush=True)
    vad = load_silero_vad(onnx=False)
    def detect(audio):
        return get_speech_timestamps(torch.from_numpy(audio), vad, sampling_rate=RATE, threshold=.5, min_speech_duration_ms=150, speech_pad_ms=200, return_seconds=False)
    if detect(np.zeros(RATE, dtype=np.float32)):
        raise RuntimeError('VAD silence check failed')
    processor = AutoProcessor.from_pretrained(str(MODEL_PATH), local_files_only=True)
    model = AutoModelForMultimodalLM.from_pretrained(str(MODEL_PATH), dtype=torch.float32, local_files_only=True).to('cpu').eval()
    preview = AudioPreview(lambda: SemanticPreviewChat(ROOT, EmptyMemory()), detect, lambda audio: transcribe(processor, model, audio, HOTWORDS)[0])
    token = secrets.token_urlsafe(32)
    with ThreadingHTTPServer(('127.0.0.1',8091), audio_handler(preview,token)) as server:
        print('9.10B | text + speech-to-text preview | no TTS or device calls', flush=True)
        print('Allowed browser origin:', ORIGIN, flush=True)
        print('Temporary BIEN preview token (do not share):',token,flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
if __name__ == '__main__': main()
