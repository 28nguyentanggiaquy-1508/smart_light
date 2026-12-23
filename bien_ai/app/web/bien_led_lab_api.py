"""9.10E.4.3B: separate, explicitly confirmed one-shot USB LED lab.
Default simulation; ordinary chat, wake and read-only routes unchanged.
"""
import argparse
import getpass
import http.client
import json
import re
import secrets
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from .bien_readonly_device_api import (ReadOnlyPreview, ReadOnlyGateway, readonly_handler,
    unique_object, ROOT, HOST, ORIGIN, EmptyMemory, RATE, synthesize_local)
from .bien_audio_api import AudioPreview, MAX_BYTES
from app.llm.bien_intent_v2 import norm, guard_v2
from app.tools.gateway_adapter import GatewayAdapter, SimulatedGateway

PROPOSE = '/bien/led-lab/propose'
COMMIT = '/bien/led-lab/commit'
CANCEL = '/bien/led-lab/cancel'
TTL = 20

class LabTransport:
    """Fixed loopback only; no arbitrary method, destination, payload or retry."""
    def __init__(self, token):
        self._reader = ReadOnlyGateway(token)
        self._token = token

    def request(self, method, path, body=None):
        if method == 'GET' and path in ('/api/health','/api/device/state') and body is None:
            return self._reader._get(path)
        is_status = method == 'GET' and path == '/api/mqtt/status' and body is None
        is_control = (method == 'POST' and path == '/api/device/control' and type(body) is dict
                      and set(body) == {'state'} and body['state'] in ('ON','OFF'))
        if not (is_status or is_control):
            raise ValueError('Endpoint not permitted')
        conn = http.client.HTTPConnection('127.0.0.1',8090,timeout=15 if is_control else 2)
        try:
            headers = {'Accept':'application/json','Authorization':'Bearer '+self._token,'Cache-Control':'no-cache'}
            payload = None
            if is_control:
                headers['Content-Type'] = 'application/json'
                payload = json.dumps(body).encode('ascii')
            conn.request(method,path,body=payload,headers=headers)
            res = conn.getresponse()
            if res.status != 200 or (res.getheader('Content-Type') or '').split(';')[0].strip().lower() != 'application/json':
                raise ValueError('Unexpected response')
            raw = res.read(16385)
            if len(raw) > 16384: raise ValueError('Response too large')
            data = json.loads(raw.decode('utf-8'),object_pairs_hook=unique_object)
            if type(data) is not dict: raise ValueError('Invalid response')
            return data
        finally:
            conn.close()

class LedLabPreview(ReadOnlyPreview):
    def __init__(self, factory, detect, infer, baseline, reader, *, lab_transport=None, clock=time.monotonic, synthesize=synthesize_local):
        super().__init__(factory,detect,infer,baseline,reader,synthesize)
        self._lab_mode = 'simulation' if lab_transport is None else 'usb_led'
        self._lab_transport = SimulatedGateway() if lab_transport is None else lab_transport
        self._lab_adapter = GatewayAdapter(self._lab_transport)
        self._lab_lock = threading.Lock()
        self._pending = None
        self._lab_fault = False
        self._clock = clock
        self._pair_detect, self._pair_infer, self._pair_baseline = detect,infer,baseline

    def _result(self,status,**fields):
        return {'lab_mode':self._lab_mode,'status':status,'fault_latched':self._lab_fault,**fields}

    def propose(self, raw):
        if not self._lab_lock.acquire(blocking=False): return 409, {'error':'busy'}
        try:
            self._pending = None
            if self._lab_fault: return 200,self._result('FAULT_LATCHED')
            if len(raw) != MAX_BYTES: return 400,{'error':'invalid_audio_length'}
            captured = {}
            def infer_pair(audio):
                a,b = self._pair_baseline(audio), self._pair_infer(audio)
                if (type(a) is not str or type(b) is not str or not 0 < len(a.strip()) <= 600 or not 0 < len(b.strip()) <= 600
                    or not norm(a) or norm(a) != norm(b)):
                    return 'VETO'
                captured['text'] = b.strip()
                d = self.factory().classifier.classify(b.strip())
                target = d.intent
                if (target in ('ON','OFF') and d.status == 'OK' and d.raw_intent == target
                    and guard_v2(a,target) == (target,'OK') and guard_v2(b,target) == (target,'OK')):
                    return target
                return 'VETO'
            probe = AudioPreview(self.factory,self._pair_detect,infer_pair)
            probe.lock = self.lock
            status,data = probe.transcribe(raw)
            if status == 422: return 200,self._result('VETO',reason=data.get('error','audio_rejected'))
            if status != 200: return status,data
            target = data['transcript']
            if target not in ('ON','OFF'): return 200,self._result('VETO',reason='dual_asr_or_intent')
            proposal_id = secrets.token_urlsafe(24)
            self._pending = (proposal_id,target,self._clock()+TTL)
            return 200,self._result('PROPOSED',proposal_id=proposal_id,target=target,transcript=captured['text'],expires_in=TTL)
        finally:
            self._lab_lock.release()

    def _snapshot(self):
        if self._lab_mode == 'simulation': return self._lab_transport.state
        return self._reader.snapshot()['state']

    def finish(self, data, *, cancel=False):
        if (type(data) is not dict or set(data) != {'proposal_id'} or type(data['proposal_id']) is not str
                or re.fullmatch(r'[A-Za-z0-9_-]{32}',data['proposal_id']) is None): return 400,{'error':'invalid_input'}
        if not self._lab_lock.acquire(blocking=False): return 409,{'error':'busy'}
        try:
            if self._lab_fault: return 200,self._result('FAULT_LATCHED')
            pending = self._pending
            if not pending or not secrets.compare_digest(data['proposal_id'].encode('utf8'),pending[0].encode('ascii')):
                return 200,self._result('NO_PROPOSAL')
            self._pending = None  # consumed even for expired/busy/cancelled requests
            if cancel: return 200,self._result('CANCELLED')
            if self._clock() >= pending[2]: return 200,self._result('EXPIRED')
            if not self.lock.acquire(blocking=False): return 409,{'error':'busy'}
            try:
                target = pending[1]
                try:
                    if self._snapshot() not in ('ON','OFF'): raise ValueError('state unavailable')
                except Exception:
                    self._lab_fault = True
                    return 200,self._result('NOT_SENT',state=None,command_sent=False)
                if self._clock() >= pending[2]: return 200,self._result('EXPIRED')
                result = self._lab_adapter.set_state(target)
                if result.status in ('STATE_CONFIRMED','ALREADY_IN_STATE'):
                    try:
                        if self._snapshot() != target: raise ValueError('readback mismatch')
                    except Exception:
                        self._lab_fault = True
                        return 200,self._result('POSTCHECK_UNCONFIRMED',state=None,command_sent=result.command_sent)
                    return 200,self._result(result.status,state=result.state,command_sent=result.command_sent)
                self._lab_fault = True
                return 200,self._result(result.status,state=None,command_sent=False if result.status=='NOT_SENT' else None)
            finally:
                self.lock.release()
        finally:
            self._lab_lock.release()


def lab_handler(preview,token,host=HOST):
    base = readonly_handler(preview,token,host)
    class Handler(base):
        def do_GET(self):
            if self.path != '/bien/health': return super().do_GET()
            if self._auth():
                self._send(200,{'status':'ok','phase':'9.10D.2','preview_only':True,'context':True,'audio':True,'tts':True,'wake':True,
                    'mock_tools':True,'mock_phase':'9.10E.1','device_control':False,'device_read_only':True,'device_read_phase':'9.10E.4.2',
                    'led_lab_phase':'9.10E.4.3B','led_lab_mode':preview._lab_mode})
        def do_OPTIONS(self):
            if self.path not in (PROPOSE,COMMIT,CANCEL): return super().do_OPTIONS()
            if not self._allowed_origin(): self._send(403); return
            if self.headers.get_all('Access-Control-Request-Method') != ['POST']: self._send(405); return
            headers = {h.strip().lower() for h in self.headers.get('Access-Control-Request-Headers','').split(',') if h.strip()}
            if not headers <= {'authorization','content-type'}: self._send(403); return
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin',ORIGIN)
            self.send_header('Access-Control-Allow-Methods','POST')
            self.send_header('Access-Control-Allow-Headers','Authorization, Content-Type')
            self.send_header('Cache-Control','no-store')
            self.send_header('Vary','Origin')
            self.send_header('Content-Length','0')
            self.end_headers()
        def do_POST(self):
            if self.path not in (PROPOSE,COMMIT,CANCEL): return super().do_POST()
            if not self._auth(): return
            mime = 'application/octet-stream' if self.path == PROPOSE else 'application/json'
            if self.headers.get_all('Transfer-Encoding') or self.headers.get_all('Content-Type') != [mime]:
                self._send(415,{'error':'invalid_content_type'}); return
            try:
                lengths = self.headers.get_all('Content-Length') or []
                if len(lengths)!=1 or not lengths[0].isascii() or not lengths[0].isdigit() or len(lengths[0])>6: raise ValueError()
                n = int(lengths[0]); maximum = MAX_BYTES if self.path==PROPOSE else 512
                if not 0<n<=maximum or (self.path==PROPOSE and n!=MAX_BYTES): raise ValueError()
                raw = self._read_payload(n)
                if len(raw)!=n: raise ValueError()
                if self.path!=PROPOSE: data = json.loads(raw.decode('utf8'),object_pairs_hook=unique_object)
            except (ValueError,UnicodeError,OSError,RecursionError): self._send(400,{'error':'invalid_input'}); return
            if self.path==PROPOSE: self._send(*preview.propose(raw))
            else: self._send(*preview.finish(data,cancel=self.path==CANCEL))
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--usb-led',action='store_true',help='Enable supervised preassembled low-voltage USB LED lab only')
    args = parser.parse_args()
    if args.usb_led:
        if input('Only preassembled low-voltage USB LED, no mains/load. Type USB-LED to enable lab: ') != 'USB-LED':
            print('STOP: lab not enabled'); return 1
    try:
        gateway_token = getpass.getpass('Gateway token (not displayed): ')
        reader = ReadOnlyGateway(gateway_token)
        transport = LabTransport(gateway_token) if args.usb_led else None
    except (ValueError,EOFError,KeyboardInterrupt):
        print('STOP: invalid or cancelled Gateway token'); return 1
    import numpy as np
    import torch
    from transformers import AutoProcessor, AutoModelForMultimodalLM
    from silero_vad import load_silero_vad,get_speech_timestamps
    from app.llm.bien_semantic_chat import SemanticPreviewChat
    sys.path.insert(0,str(ROOT/'benchmarks'))
    from test_qwen_asr_context import MODEL_PATH,HOTWORDS,transcribe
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
    preview=LedLabPreview(lambda:SemanticPreviewChat(ROOT,EmptyMemory()),detect,lambda a:transcribe(processor,model,a,HOTWORDS)[0],lambda a:transcribe(processor,model,a)[0],reader,lab_transport=transport)
    token=secrets.token_urlsafe(32)
    with ThreadingHTTPServer(('127.0.0.1',8091),lab_handler(preview,token)) as server:
        print('9.10E.4.3B | LED LAB | '+preview._lab_mode,flush=True)
        print('Normal chat and wake routes remain preview-only.',flush=True)
        print('Allowed browser origin:',ORIGIN,flush=True)
        print('Temporary BIEN preview token (do not share):',token,flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
    return 0
if __name__=='__main__': sys.exit(main())
