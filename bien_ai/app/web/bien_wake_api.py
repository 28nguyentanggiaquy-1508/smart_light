"""9.10D.2: explicit foreground wake preview, no audio storage or device tools."""
import secrets
import sys
import unicodedata
from http.server import ThreadingHTTPServer
from .bien_session_api import SessionPreview, session_handler, synthesize_local, RATE, ROOT, HOST, ORIGIN, EmptyMemory
from .bien_audio_api import AudioPreview, MAX_BYTES

PATH = '/bien/wake'


def exact_wake(text):
    if type(text) is not str:
        return False
    normalized = unicodedata.normalize('NFC', text).casefold().strip(' \t\r\n.,!?;:…')
    return ' '.join(normalized.split()) == 'biển ơi'


class WakePreview(SessionPreview):
    def __init__(self, factory, detect, infer, baseline, synthesize=synthesize_local):
        super().__init__(factory, detect, infer, synthesize)
        def classify(audio):
            a = baseline(audio)
            b = infer(audio)
            return 'WAKE' if exact_wake(a) and exact_wake(b) else 'IGNORE'
        # Reuse installed B.2 audio gate, share the model lock with chat/ASR/TTS.
        self._probe = AudioPreview(factory, detect, classify)
        self._probe.lock = self.lock

    def wake(self, raw):
        if len(raw) != MAX_BYTES:
            return 400, {'error':'invalid_audio_length'}
        status, data = self._probe.transcribe(raw)
        if status == 422 and data.get('error') in ('no_speech','clipping','invalid_transcript'):
            reason = data['error']
            print('WAKE_PREVIEW | '+reason.upper(), flush=True)
            return 200, {'wake_detected':False,'preview_only':True,'reason':reason}
        if status != 200:
            return status, data
        accepted = data['transcript'] == 'WAKE'
        reason = 'accepted' if accepted else 'ignored'
        print('WAKE_PREVIEW | '+reason.upper(), flush=True)
        return 200, {'wake_detected':accepted,'preview_only':True,'reason':reason}


def wake_handler(preview, token, host=HOST):
    base = session_handler(preview, token, host)
    class Handler(base):
        def do_GET(self):
            if self.path != '/bien/health':
                return super().do_GET()
            if self._auth():
                self._send(200, {'status':'ok','phase':'9.10D.2','preview_only':True,'context':True,'audio':True,'tts':True,'wake':True})
        def do_OPTIONS(self):
            if self.path != PATH:
                return super().do_OPTIONS()
            if not self._allowed_origin():
                self._send(403); return
            if self.headers.get('Access-Control-Request-Method') != 'POST':
                self._send(405); return
            headers = {h.strip().lower() for h in self.headers.get('Access-Control-Request-Headers','').split(',') if h.strip()}
            if not headers <= {'authorization','content-type'}:
                self._send(403); return
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin',ORIGIN)
            self.send_header('Access-Control-Allow-Methods','POST')
            self.send_header('Access-Control-Allow-Headers','Authorization, Content-Type')
            self.send_header('Vary','Origin')
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Length','0')
            self.end_headers()
        def do_POST(self):
            if self.path != PATH:
                return super().do_POST()
            if not self._auth(): return
            if self.headers.get_all('Transfer-Encoding') or self.headers.get_all('Content-Type') != ['application/octet-stream']:
                self._send(415, {'error':'invalid_content_type'}); return
            try:
                lengths = self.headers.get_all('Content-Length') or []
                if lengths != [str(MAX_BYTES)]: raise ValueError()
                raw = self._read_payload(MAX_BYTES)
            except (ValueError,OSError):
                self._send(400, {'error':'invalid_audio_length'}); return
            self._send(*preview.wake(raw))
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
    preview = WakePreview(lambda: SemanticPreviewChat(ROOT, EmptyMemory()), detect, lambda audio: transcribe(processor, model, audio, HOTWORDS)[0], lambda audio: transcribe(processor, model, audio)[0])
    token = secrets.token_urlsafe(32)
    with ThreadingHTTPServer(('127.0.0.1',8091), wake_handler(preview,token)) as server:
        print('9.10D.2 | explicit wake standby preview | no device calls', flush=True)
        print('Allowed browser origin:', ORIGIN, flush=True)
        print('Temporary BIEN preview token (do not share):',token,flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
if __name__ == '__main__': main()
