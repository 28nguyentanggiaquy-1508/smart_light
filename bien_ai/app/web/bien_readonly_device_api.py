"""9.10E.4.2: local, GET-only controller state reader. No actuation transport."""
import getpass
import http.client
import json
import math
import secrets
import sys
import time
import unicodedata
from datetime import datetime
from http.server import ThreadingHTTPServer
from .bien_mock_tool_api import (MockToolPreview, mock_handler, unique_object,
    ROOT, HOST, ORIGIN, EmptyMemory, RATE, synthesize_local)
from .bien_session_api import parse_turn

STATE_PATH = '/bien/device-state'
ALLOWED = frozenset(('/api/health', '/api/device/state'))
QUESTIONS = frozenset(('đèn thật đang bật hay tắt', 'trạng thái đèn thật',
    'đèn thật đang ở trạng thái nào', 'kiểm tra trạng thái đèn thật',
    'đèn thật đang bật không', 'đèn thật đang tắt không'))


def is_read_question(text):
    if type(text) is not str:
        return False
    norm = ' '.join(unicodedata.normalize('NFC', text).casefold().strip().rstrip('?.!').split())
    return norm in QUESTIONS


class ReadOnlyGateway:
    def __init__(self, token):
        if (type(token) is not str or len(token) < 32 or not token.isascii()
                or not all(33 <= ord(c) <= 126 for c in token)):
            raise ValueError('Invalid Gateway token format')
        self._token = token

    def _get(self, path):
        if path not in ALLOWED:
            raise ValueError('Read endpoint not allowed')
        # Fixed loopback, direct connection (no proxy, no redirect), GET only.
        conn = http.client.HTTPConnection('127.0.0.1', 8090, timeout=2)
        try:
            headers = {'Accept':'application/json','Cache-Control':'no-cache'}
            if path == '/api/device/state':
                headers['Authorization'] = 'Bearer ' + self._token
            conn.request('GET', path, headers=headers)
            res = conn.getresponse()
            if res.status != 200 or (res.getheader('Content-Type') or '').split(';')[0].strip().lower() != 'application/json':
                raise ValueError('Unexpected response')
            raw = res.read(16385)
            if len(raw) > 16384:
                raise ValueError('Oversized response')
            data = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object)
            if type(data) is not dict:
                raise ValueError('Invalid response')
            return data
        finally:
            conn.close()

    def snapshot(self):
        health = self._get('/api/health')
        if health.get('status') != 'ok' or health.get('phase') != '4B':
            raise ValueError('Invalid Gateway contract')
        start = time.monotonic()
        data = self._get('/api/device/state')
        age = data.get('state_age_seconds')
        state = data.get('state')
        source = data.get('state_source')
        if (data.get('broker_connected') is not True or data.get('subscriptions_ready') is not True
                or data.get('device_online') is not True or state not in ('ON','OFF')
                or source not in ('live_publish','sync_response')
                or type(age) not in (float,int) or not math.isfinite(age) or age < 0):
            raise ValueError('Unconfirmed controller state')
        # Conservative age: include elapsed read time, never present stale data as current.
        age += time.monotonic() - start
        if age > 12:
            raise ValueError('Stale controller state')
        return {'state':state,'state_source':source,'state_age_seconds':round(age,3)}


class ReadOnlyPreview(MockToolPreview):
    def __init__(self, factory, detect, infer, baseline, reader, synthesize=synthesize_local):
        super().__init__(factory, detect, infer, baseline, synthesize)
        self._reader = reader

    def device_state(self):
        if not self.lock.acquire(blocking=False):
            return 409, {'error':'busy'}
        try:
            try:
                snapshot = self._reader.snapshot()
                result = {'status':'READ_CONFIRMED', **snapshot}
            except Exception:
                result = {'status':'UNKNOWN','state':None,'state_source':None,'state_age_seconds':None}
            return 200, {'preview_only':True,'read_only':True,'device_control':False,
                         'observed_at':datetime.now().astimezone().isoformat(timespec='seconds'), **result}
        finally:
            self.lock.release()

    def _read_reply(self):
        status, data = self.device_state()
        if status != 200:
            return status, data
        stamp = data['observed_at'][11:19]
        if data['status'] == 'READ_CONFIRMED':
            verb = 'bật' if data['state'] == 'ON' else 'tắt'
            reply = f'Bộ điều khiển đèn thật báo đang {verb} tại {stamp} (giờ máy chủ). Đây là trạng thái đọc được, không phải kiểm tra ánh sáng thực tế. Tôi không gửi lệnh điều khiển.'
        else:
            reply = 'Tôi chưa xác nhận được trạng thái đèn thật. Gateway có thể mất kết nối hoặc dữ liệu đã cũ. Tôi không gửi lệnh điều khiển.'
        return 200, {'reply':reply,'route':'device_read_only','intent':'CHAT',
                     'preview_only':True,'device_read':data}

    def chat(self, question):
        if is_read_question(question):
            return self._read_reply()
        return super().chat(question)

    def session_chat(self, data):
        try:
            question, _ = parse_turn(data)
        except (ValueError, UnicodeError):
            return 400, {'error':'invalid_input'}
        if is_read_question(question):
            return self._read_reply()
        return super().session_chat(data)

    def mock_chat(self, data):
        try:
            question, _ = parse_turn(data)
        except (ValueError, UnicodeError):
            return 400, {'error':'invalid_input'}
        if is_read_question(question):
            if not self.lock.acquire(blocking=False):
                return 409, {'error':'busy'}
            try:
                return 200, {'reply':'Hãy tắt chế độ giả lập để đọc trạng thái đèn thật.',
                    'route':'mock_read_only_notice','intent':'CHAT','preview_only':True,
                    'simulated':True,'tool':{'status':'NO_TOOL','state':None,'command_sent':None},
                    'fault_latched':self._adapter.blocked}
            finally:
                self.lock.release()
        return super().mock_chat(data)


def readonly_handler(preview, token, host=HOST):
    base = mock_handler(preview, token, host)
    class Handler(base):
        def do_GET(self):
            if self.path == '/bien/health':
                if self._auth():
                    self._send(200, {'status':'ok','phase':'9.10D.2','preview_only':True,
                         'context':True,'audio':True,'tts':True,'wake':True,
                         'mock_tools':True,'mock_phase':'9.10E.1','device_control':False,
                         'device_read_only':True,'device_read_phase':'9.10E.4.2'})
                return
            if self.path == STATE_PATH:
                if self._auth():
                    self._send(*preview.device_state())
                return
            return super().do_GET()
        def do_OPTIONS(self):
            if self.path != STATE_PATH:
                return super().do_OPTIONS()
            if not self._allowed_origin():
                self._send(403); return
            if self.headers.get_all('Access-Control-Request-Method') != ['GET']:
                self._send(405); return
            headers = {h.strip().lower() for h in self.headers.get('Access-Control-Request-Headers','').split(',') if h.strip()}
            if not headers <= {'authorization','content-type'}:
                self._send(403); return
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin',ORIGIN)
            self.send_header('Access-Control-Allow-Methods','GET')
            self.send_header('Access-Control-Allow-Headers','Authorization, Content-Type')
            self.send_header('Cache-Control','no-store')
            self.send_header('Vary','Origin')
            self.send_header('Content-Length','0')
            self.end_headers()
    return Handler


def main():
    try:
        reader = ReadOnlyGateway(getpass.getpass('Gateway token (not displayed): '))
    except (ValueError, EOFError, KeyboardInterrupt):
        print('STOP: invalid or cancelled Gateway token'); return 1
    # Same local model initialization as 9.10E.1.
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
    vad = load_silero_vad(onnx=False)
    def detect(audio):
        return get_speech_timestamps(torch.from_numpy(audio),vad,sampling_rate=RATE,threshold=.5,min_speech_duration_ms=150,speech_pad_ms=200,return_seconds=False)
    if detect(np.zeros(RATE,dtype=np.float32)):
        raise RuntimeError('VAD silence check failed')
    processor = AutoProcessor.from_pretrained(str(MODEL_PATH),local_files_only=True)
    model = AutoModelForMultimodalLM.from_pretrained(str(MODEL_PATH),dtype=torch.float32,local_files_only=True).to('cpu').eval()
    preview = ReadOnlyPreview(lambda:SemanticPreviewChat(ROOT,EmptyMemory()),detect,lambda a:transcribe(processor,model,a,HOTWORDS)[0],lambda a:transcribe(processor,model,a)[0],reader)
    token = secrets.token_urlsafe(32)
    with ThreadingHTTPServer(('127.0.0.1',8091),readonly_handler(preview,token)) as server:
        print('9.10E.4.2 | READ ONLY + RAM MOCK | no real device control',flush=True)
        print('Allowed browser origin:',ORIGIN,flush=True)
        print('Temporary BIEN preview token (do not share):',token,flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
    return 0

if __name__ == '__main__': sys.exit(main())
