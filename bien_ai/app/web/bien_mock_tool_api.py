"""9.10E.1: authenticated loopback RAM-only Gateway simulation.
No real Gateway transport, tokens, physical device operations or persistent memory.
Existing D.2 endpoints remain preview-only. Only mock-chat can change RAM state.
"""
import argparse
import json
import secrets
import sys
from http.server import ThreadingHTTPServer
from .bien_wake_api import WakePreview, wake_handler, synthesize_local, RATE, ROOT, HOST, ORIGIN, EmptyMemory
from .bien_session_api import parse_turn, MAX_SESSION_BODY
from app.tools.gateway_adapter import GatewayAdapter, SimulatedGateway
from app.llm.bien_intent_v2 import guard_v2

CHAT_PATH = '/bien/mock-chat'
STATE_PATH = '/bien/mock-state'
FAULTS = ('normal', 'offline', 'busy', 'pre_sync_timeout', 'lost_response', 'bad_id', 'wrong_state', 'stale', 'bad_boolean', 'bad_requested', 'wrong_phase')

class MockToolPreview(WakePreview):
    def __init__(self, factory, detect, infer, baseline, synthesize=synthesize_local, fault='normal'):
        if fault not in FAULTS:
            raise ValueError('invalid simulation fault')
        super().__init__(factory, detect, infer, baseline, synthesize)
        # Deliberately construct a RAM-only transport; no HTTP/MQTT injection.
        self._mock = SimulatedGateway(fault)
        self._adapter = GatewayAdapter(self._mock)

    def mock_state(self):
        if not self.lock.acquire(blocking=False):
            return 409, {'error':'busy'}
        try:
            return 200, {'preview_only':True, 'simulated':True, 'ram_state':self._mock.state,
                         'commands':self._mock.commands, 'control_requests':self._mock.control_requests,
                         'fault_latched':self._adapter.blocked}
        finally:
            self.lock.release()

    def mock_chat(self, data):
        try:
            question, history = parse_turn(data)
            # Validate encoding even when no history was provided.
            question.encode('utf-8')
        except (ValueError, UnicodeError):
            return 400, {'error':'invalid_input'}
        if not self.lock.acquire(blocking=False):
            return 409, {'error':'busy'}
        try:
            chat = self.factory()
            for q,a in history:
                chat._remember_turn(q,a)
            answer = chat.ask(question)
            if type(answer) is not str or not 0 < len(answer.strip()) <= 600:
                raise ValueError('invalid answer')
            answer.encode('utf-8')
            route, intent = str(chat.last_route or 'unknown'), chat.last_intent
            if intent not in (None,'ON','OFF','CHAT','CLARIFY','NO_ACTION'):
                raise ValueError('invalid intent')
            tool = {'status':'NO_TOOL', 'state':None, 'command_sent':None}
            # A generated answer or client history is never execution authority.
            # Only a guarded current utterance, matching semantic preview route,
            # may reach the RAM adapter. Recheck the current text defensively.
            if intent in ('ON','OFF'):
                if (route != 'semantic_control_preview' or chat.last_intent_status != 'OK'
                        or guard_v2(question, intent) != (intent,'OK')):
                    route, intent = 'semantic_clarify', 'CLARIFY'
                    answer = 'Tôi chưa hiểu rõ yêu cầu. Bạn có thể nói lại không?'
                else:
                    result = self._adapter.set_state(intent)
                    tool = {'status':result.status, 'state':result.state, 'command_sent':result.command_sent}
                    route = 'mock_gateway_tool'
                    verb = 'bật' if intent == 'ON' else 'tắt'
                    if result.status == 'STATE_CONFIRMED':
                        answer = f'Đèn giả lập đã xác nhận {verb}. Không điều khiển thiết bị thật.'
                    elif result.status == 'ALREADY_IN_STATE':
                        answer = f'Đèn giả lập đã {verb} sẵn. Không gửi thêm lệnh.'
                    elif result.status == 'NOT_SENT':
                        answer = 'Gateway giả lập chưa sẵn sàng. Tôi không gửi lệnh. Điều khiển giả lập đã khóa.'
                    elif result.status == 'FAULT_LATCHED':
                        answer = 'Điều khiển giả lập đang bị khóa sau lỗi. Không gửi lệnh mới.'
                    else:
                        answer = 'Không xác nhận được trạng thái đèn giả lập. Tôi không thử lại.'
            return 200, {'reply':answer, 'route':route, 'intent':intent, 'preview_only':True,
                         'simulated':True, 'tool':tool, 'fault_latched':self._adapter.blocked}
        except Exception:
            return 503, {'error':'local_model_unavailable'}
        finally:
            self.lock.release()


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError('duplicate JSON key')
        obj[key] = value
    return obj


def mock_handler(preview, token, host=HOST):
    base = wake_handler(preview, token, host)
    class Handler(base):
        def _read_payload(self, size):
            # Also compatible with D.2 releases whose base handler lacks this helper.
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError('incomplete body')
            return raw
        def do_GET(self):
            if self.path == '/bien/health':
                if self._auth():
                    # Keep D.2 wire compatibility with current Flutter health check.
                    self._send(200, {'status':'ok','phase':'9.10D.2','preview_only':True,
                                     'context':True,'audio':True,'tts':True,'wake':True,
                                     'mock_tools':True,'mock_phase':'9.10E.1','device_control':False})
                return
            if self.path == STATE_PATH:
                if self._auth(): self._send(*preview.mock_state())
                return
            return super().do_GET()
        def do_OPTIONS(self):
            if self.path not in (CHAT_PATH, STATE_PATH):
                return super().do_OPTIONS()
            if not self._allowed_origin():
                self._send(403); return
            method = 'POST' if self.path == CHAT_PATH else 'GET'
            if self.headers.get_all('Access-Control-Request-Method') != [method]:
                self._send(405); return
            headers = {h.strip().lower() for h in self.headers.get('Access-Control-Request-Headers','').split(',') if h.strip()}
            if not headers <= {'authorization','content-type'}:
                self._send(403); return
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin', ORIGIN)
            self.send_header('Access-Control-Allow-Methods', method)
            self.send_header('Access-Control-Allow-Headers','Authorization, Content-Type')
            self.send_header('Vary','Origin')
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Length','0')
            self.end_headers()
        def do_POST(self):
            if self.path != CHAT_PATH:
                return super().do_POST()
            if not self._auth(): return
            if self.headers.get_all('Transfer-Encoding') or self.headers.get_all('Content-Type') != ['application/json']:
                self._send(415, {'error':'invalid_content_type'}); return
            try:
                lengths = self.headers.get_all('Content-Length') or []
                if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit() or len(lengths[0]) > 6:
                    raise ValueError('invalid length')
                size = int(lengths[0])
                if not 0 < size <= MAX_SESSION_BODY: raise ValueError('invalid length')
                data = json.loads(self._read_payload(size).decode('utf-8'), object_pairs_hook=unique_object)
            except (ValueError, UnicodeError, OSError, RecursionError):
                self._send(400, {'error':'invalid_input'}); return
            self._send(*preview.mock_chat(data))
    return Handler

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fault", choices=FAULTS, default="normal")
    args = parser.parse_args()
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
    preview = MockToolPreview(lambda: SemanticPreviewChat(ROOT, EmptyMemory()), detect, lambda audio: transcribe(processor, model, audio, HOTWORDS)[0], lambda audio: transcribe(processor, model, audio)[0], fault=args.fault)
    token = secrets.token_urlsafe(32)
    with ThreadingHTTPServer(('127.0.0.1',8091), mock_handler(preview,token)) as server:
        print('9.10E.1 | RAM MOCK TOOLS | existing D.2 routes preview-only | no real device calls', flush=True)
        print('Simulation fault:', args.fault, flush=True)
        print('Allowed browser origin:', ORIGIN, flush=True)
        print('Temporary BIEN preview token (do not share):',token,flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
if __name__ == '__main__': main()
