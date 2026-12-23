"""9.10F.3: single-turn LAN text, PCM ASR and Piper TTS, no device or session routes."""
import argparse
import json
import secrets
import sys
from http.server import ThreadingHTTPServer
from .bien_lan_text_api import PORT, lan_origin, lan_handler, unique_object
from .bien_preview_api import ROOT, EmptyMemory, MAX_BODY
from .bien_audio_api import RATE, MIN_BYTES, MAX_BYTES
from .bien_tts_api import SpeechPreview, synthesize_local

PHASE = '9.10F.3'


def lan_speech_handler(preview, token, ip):
    base = lan_handler(preview, token, ip)
    class Handler(base):
        def do_GET(self):
            if self.path != '/bien/health':
                return super().do_GET()
            if not self._auth(): return
            if self.headers.get_all('Transfer-Encoding') or (self.headers.get_all('Content-Length') or ['0']) != ['0']:
                self._send(400, {'error':'invalid_input'}); return
            self._send(200, {'status':'ok','phase':PHASE,'preview_only':True,'context':False,'audio':True,'tts':True,'wake':False,'device_control':False,'device_read_only':False,'mock_tools':False})
        def do_POST(self):
            if self.path not in ('/bien/transcribe','/bien/tts'):
                return super().do_POST()
            if not self._auth(): return
            pcm = self.path == '/bien/transcribe'
            mime = 'application/octet-stream' if pcm else 'application/json'
            if self.headers.get_all('Transfer-Encoding') or self.headers.get_all('Content-Type') != [mime]:
                self._send(415, {'error':'invalid_content_type'}); return
            error = 'invalid_audio_length' if pcm else 'invalid_input'
            try:
                lens = self.headers.get_all('Content-Length') or []
                if len(lens)!=1 or not lens[0].isascii() or not lens[0].isdigit() or len(lens[0])>6: raise ValueError()
                n = int(lens[0])
                if pcm:
                    if n % 2 or not MIN_BYTES <= n <= MAX_BYTES: raise ValueError()
                elif not 0 < n <= MAX_BODY: raise ValueError()
                raw = self.rfile.read(n)
                if len(raw)!=n: raise ValueError()
                if not pcm:
                    data=json.loads(raw.decode('utf-8'),object_pairs_hook=unique_object)
                    if type(data) is not dict or set(data)!={'text'} or type(data['text']) is not str or not 0<len(data['text'].strip())<=600: raise ValueError()
            except (ValueError, UnicodeError, OSError, RecursionError):
                self._send(400, {'error':error}); return
            self._send(*(preview.transcribe(raw) if pcm else preview.speak(data['text'])))
    return Handler


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--lan-ip',required=True)
    a=p.parse_args()
    try: origin=lan_origin(a.lan_ip)
    except ValueError as e: p.error(str(e))
    import numpy as np
    import torch
    from transformers import AutoProcessor, AutoModelForMultimodalLM
    from silero_vad import load_silero_vad, get_speech_timestamps
    from app.llm.bien_semantic_chat import SemanticPreviewChat
    sys.path.insert(0,str(ROOT/'benchmarks'))
    from test_qwen_asr_context import MODEL_PATH, HOTWORDS, transcribe
    torch.set_num_threads(6)
    print('Checking local Piper TTS...',flush=True)
    synthesize_local('Tôi tên là Biển.')
    print('TTS startup check: PASS',flush=True)
    print('Loading local Silero VAD + Qwen ASR...',flush=True)
    vad=load_silero_vad(onnx=False)
    def detect(audio):
        return get_speech_timestamps(torch.from_numpy(audio),vad,sampling_rate=RATE,threshold=.5,min_speech_duration_ms=150,speech_pad_ms=200,return_seconds=False)
    if detect(np.zeros(RATE,dtype=np.float32)): raise RuntimeError('VAD silence check failed')
    processor=AutoProcessor.from_pretrained(str(MODEL_PATH),local_files_only=True)
    model=AutoModelForMultimodalLM.from_pretrained(str(MODEL_PATH),dtype=torch.float32,local_files_only=True).to('cpu').eval()
    preview=SpeechPreview(lambda:SemanticPreviewChat(ROOT,EmptyMemory()),detect,lambda audio:transcribe(processor,model,audio,HOTWORDS)[0])
    token=secrets.token_urlsafe(32)
    with ThreadingHTTPServer(('127.0.0.1',PORT),lan_speech_handler(preview,token,a.lan_ip)) as server:
        print('9.10F.3 | HTTPS LAN text + ASR + TTS preview | no device or session routes',flush=True)
        print('Allowed PWA origin:',origin,flush=True)
        print('Temporary BIEN LAN token (do not share):',token,flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass

if __name__=='__main__': main()
