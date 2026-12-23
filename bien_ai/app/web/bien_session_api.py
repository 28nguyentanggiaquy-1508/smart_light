"""9.10D.1: stateless loopback conversation preview; history is client RAM only."""
import json
from http.server import ThreadingHTTPServer
from .bien_tts_api import SpeechPreview, speech_handler, synthesize_local, RATE
from .bien_preview_api import ROOT, HOST, ORIGIN, EmptyMemory

PATH = '/bien/session-chat'
MAX_SESSION_BODY = 32768
MAX_HISTORY_BYTES = 3800
MAX_TURNS = 6


def parse_turn(data):
    if type(data) is not dict or set(data) != {'text', 'history'}:
        raise ValueError('invalid turn')
    text, history = data['text'], data['history']
    if type(text) is not str or not 0 < len(text.strip()) <= 600:
        raise ValueError('invalid text')
    if type(history) is not list or len(history) > MAX_TURNS:
        raise ValueError('invalid history')
    pairs = []
    size = 0
    for item in history:
        if type(item) is not dict or set(item) != {'user','assistant'}:
            raise ValueError('invalid pair')
        q, a = item['user'], item['assistant']
        if any(type(v) is not str or not 0 < len(v.strip()) <= 600 for v in (q,a)):
            raise ValueError('invalid pair text')
        size += len((q+a).encode('utf-8'))
        pairs.append((q,a))
    if size > MAX_HISTORY_BYTES:
        raise ValueError('history too long')
    return text.strip(), pairs


class SessionPreview(SpeechPreview):
    def session_chat(self, data):
        try:
            question, history = parse_turn(data)
        except (ValueError, UnicodeError):
            return 400, {'error':'invalid_input'}
        if not self.lock.acquire(blocking=False):
            return 409, {'error':'busy'}
        try:
            chat = self.factory()
            # Same bounded context format as BienChat; no server session storage.
            for q,a in history:
                chat._remember_turn(q,a)
            answer = chat.ask(question)
            if type(answer) is not str or not 0 < len(answer.strip()) <= 600:
                raise ValueError('invalid answer')
            return 200, {'reply':answer,'route':str(chat.last_route or 'unknown'),
                         'intent':chat.last_intent,'preview_only':True}
        except Exception:
            return 503, {'error':'local_model_unavailable'}
        finally:
            self.lock.release()


def session_handler(preview, token, host=HOST):
    base = speech_handler(preview, token, host)
    class Handler(base):
        def do_GET(self):
            if self.path != '/bien/health':
                return super().do_GET()
            if self._auth():
                self._send(200, {'status':'ok','phase':'9.10D.1','preview_only':True,
                                 'context':True,'audio':True,'tts':True})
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
            if self.headers.get_all('Transfer-Encoding') or self.headers.get_all('Content-Type') != ['application/json']:
                self._send(415, {'error':'invalid_content_type'}); return
            try:
                lengths = self.headers.get_all('Content-Length') or []
                if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit() or len(lengths[0]) > 6:
                    raise ValueError()
                size = int(lengths[0])
                if not 0 < size <= MAX_SESSION_BODY: raise ValueError()
                data = json.loads(self._read_payload(size).decode('utf-8'))
            except (ValueError, UnicodeError, OSError, RecursionError):
                self._send(400, {'error':'invalid_input'}); return
            self._send(*preview.session_chat(data))
    return Handler

import secrets
import sys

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
    preview = SessionPreview(lambda: SemanticPreviewChat(ROOT, EmptyMemory()), detect, lambda audio: transcribe(processor, model, audio, HOTWORDS)[0])
    token = secrets.token_urlsafe(32)
    with ThreadingHTTPServer(('127.0.0.1',8091), session_handler(preview,token)) as server:
        print('9.10D.1 | manual-start voice conversation preview | no device calls', flush=True)
        print('Allowed browser origin:', ORIGIN, flush=True)
        print('Temporary BIEN preview token (do not share):',token,flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
if __name__ == '__main__': main()
