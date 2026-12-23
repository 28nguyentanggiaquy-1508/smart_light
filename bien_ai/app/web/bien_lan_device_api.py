"""9.10F.5: HTTPS LAN foreground session, RAM mock and GET-only device reader."""
import argparse
import getpass
import json
import secrets
import sys
from http.server import ThreadingHTTPServer
from .bien_lan_speech_api import lan_speech_handler, PORT, lan_origin, unique_object, ROOT, EmptyMemory, RATE, MAX_BYTES, synthesize_local
from .bien_session_api import MAX_SESSION_BODY
from .bien_readonly_device_api import ReadOnlyPreview, ReadOnlyGateway
from .bien_lan_session_api import lan_session_handler

PHASE = '9.10F.5'


def lan_device_handler(preview, token, ip):
    base = lan_session_handler(preview, token, ip)
    class Handler(base):
        def do_GET(self):
            if self.path not in ('/bien/health','/bien/mock-state','/bien/device-state'):
                return super().do_GET()
            if not self._auth(): return
            if self.headers.get_all('Transfer-Encoding') or (self.headers.get_all('Content-Length') or ['0']) != ['0']:
                self._send(400, {'error':'invalid_input'}); return
            if self.path == '/bien/mock-state': self._send(*preview.mock_state()); return
            if self.path == '/bien/device-state': self._send(*preview.device_state()); return
            self._send(200, {'status':'ok','phase':PHASE,'preview_only':True,'context':True,'audio':True,'tts':True,'wake':True,'device_control':False,'device_read_only':True,'device_read_phase':'9.10E.4.2','mock_tools':True,'mock_phase':'9.10E.1'})
        def do_POST(self):
            if self.path != '/bien/mock-chat': return super().do_POST()
            if not self._auth(): return
            if self.headers.get_all('Transfer-Encoding') or self.headers.get_all('Content-Type') != ['application/json']:
                self._send(415, {'error':'invalid_content_type'}); return
            try:
                lens = self.headers.get_all('Content-Length') or []
                if len(lens)!=1 or not lens[0].isascii() or not lens[0].isdigit() or len(lens[0])>6: raise ValueError()
                n=int(lens[0])
                if not 0<n<=MAX_SESSION_BODY: raise ValueError()
                raw=self.rfile.read(n)
                if len(raw)!=n: raise ValueError()
                data=json.loads(raw.decode('utf-8'),object_pairs_hook=unique_object)
            except (ValueError,UnicodeError,OSError,RecursionError):
                self._send(400, {'error':'invalid_input'}); return
            self._send(*preview.mock_chat(data))
    return Handler


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--lan-ip',required=True)
    a=p.parse_args()
    try: origin=lan_origin(a.lan_ip)
    except ValueError as e: p.error(str(e))
    try: reader=ReadOnlyGateway(getpass.getpass("Gateway token (not displayed): "))
    except (ValueError, EOFError, KeyboardInterrupt):
        print("STOP: invalid or cancelled Gateway token"); return 1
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
    preview=ReadOnlyPreview(lambda:SemanticPreviewChat(ROOT,EmptyMemory()),detect,lambda a:transcribe(processor,model,a,HOTWORDS)[0],lambda a:transcribe(processor,model,a)[0],reader)
    token=secrets.token_urlsafe(32)
    with ThreadingHTTPServer(('127.0.0.1',PORT),lan_device_handler(preview,token,a.lan_ip)) as server:
        print('9.10F.5 | HTTPS LAN | RAM MOCK + GET ONLY | no real actuation',flush=True)
        print('Allowed PWA origin:',origin,flush=True)
        print('Temporary BIEN LAN token (do not share):',token,flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
if __name__=='__main__': raise SystemExit(main())
