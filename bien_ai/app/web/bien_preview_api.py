"""9.10A: loopback-only single-turn text preview. No device or audio tools."""
import argparse
import hmac
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOST = '127.0.0.1:8091'
ORIGIN = 'http://127.0.0.1:8092'
MAX_BODY = 4096
# Transport cleanup only; does not relax application input limits.
MAX_REJECT_DRAIN = 256 * 1024
REJECT_DRAIN_SECONDS = 1.0

class EmptyMemory:
    def list(self):
        return {}

class Preview:
    def __init__(self, factory):
        self.factory = factory
        self.lock = threading.Lock()

    def chat(self, question):
        if not self.lock.acquire(blocking=False):
            return 409, {'error': 'busy'}
        try:
            chat = self.factory() # fresh context every request; no shared history
            answer = chat.ask(question)
            if not isinstance(answer, str) or not answer.strip() or len(answer) > 600:
                raise ValueError('invalid answer')
            return 200, {'reply': answer, 'route': str(chat.last_route or 'unknown'),
                         'intent': chat.last_intent, 'preview_only': True}
        except Exception:
            return 503, {'error': 'local_model_unavailable'}
        finally:
            self.lock.release()


def handler_for(preview, token, origin=ORIGIN, host=HOST):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(10)
            self._body_read_started = False
        def log_message(self, *args):
            pass # no transcript, token or request logging
        def _allowed_origin(self):
            return (self.headers.get_all('Host') == [host] and
                    self.headers.get_all('Origin') == [origin])
        def _read_payload(self, length):
            self._body_read_started = True
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError('incomplete body')
            return raw

        def _discard_rejected_body(self):
            # Only drain a well-framed, bounded POST that has not been read.
            # Never parse, save or pass rejected bytes to a model.
            if self.command != 'POST' or self._body_read_started:
                return
            if self.headers.get_all('Transfer-Encoding') or self.headers.get_all('Expect'):
                return
            values = self.headers.get_all('Content-Length') or []
            if len(values) != 1 or not values[0].isascii() or not values[0].isdigit() or len(values[0]) > 9:
                return
            remaining = int(values[0])
            if not 0 < remaining <= MAX_REJECT_DRAIN:
                return
            self._body_read_started = True
            deadline = time.monotonic() + REJECT_DRAIN_SECONDS
            old_timeout = self.connection.gettimeout()
            try:
                while remaining:
                    budget = deadline - time.monotonic()
                    if budget <= 0:
                        break
                    self.connection.settimeout(budget)
                    chunk = self.rfile.read1(min(remaining, 8192))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            except (OSError, ValueError):
                pass # best effort; still reject and close
            finally:
                self.connection.settimeout(old_timeout)

        def _send(self, status, data=None):
            if status >= 400:
                self._discard_rejected_body()
            raw = json.dumps(data, ensure_ascii=False).encode('utf-8') if data is not None else b''
            self.send_response(status)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Connection', 'close')
            if self._allowed_origin():
                self.send_header('Access-Control-Allow-Origin', origin)
                self.send_header('Vary', 'Origin')
            if data is not None:
                self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.close_connection = True
            if raw:
                try: self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError): pass
        def do_OPTIONS(self):
            if not self._allowed_origin() or self.path not in ('/bien/health', '/bien/chat'):
                self._send(403); return
            if self.headers.get('Access-Control-Request-Method') != ('GET' if self.path == '/bien/health' else 'POST'):
                self._send(405); return
            headers = {h.strip().lower() for h in self.headers.get('Access-Control-Request-Headers','').split(',') if h.strip()}
            if not headers <= {'authorization','content-type'}:
                self._send(403); return
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Access-Control-Allow-Methods', 'GET, POST')
            self.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type')
            self.send_header('Vary', 'Origin')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', '0')
            self.end_headers()
        def _auth(self):
            if not self._allowed_origin():
                self._send(403, {'error':'origin_denied'}); return False
            values = self.headers.get_all('Authorization') or []
            if len(values) != 1 or not hmac.compare_digest(values[0].encode('utf-8'), ('Bearer '+token).encode('ascii')):
                self._send(401, {'error':'unauthorized'}); return False
            return True
        def do_GET(self):
            if not self._auth(): return
            if self.path != '/bien/health':
                self._send(404, {'error':'not_found'}); return
            self._send(200, {'status':'ok','phase':'9.10A','preview_only':True,'context':False})
        def do_POST(self):
            if not self._auth(): return
            if self.path != '/bien/chat':
                self._send(404, {'error':'not_found'}); return
            if self.headers.get('Transfer-Encoding') or self.headers.get_all('Content-Type') != ['application/json']:
                self._send(415, {'error':'invalid_content_type'}); return
            try:
                lengths = self.headers.get_all('Content-Length') or []
                if len(lengths) != 1 or not lengths[0].isdigit(): raise ValueError()
                length = int(lengths[0])
                if not 0 < length <= MAX_BODY: raise ValueError()
                data = json.loads(self._read_payload(length).decode('utf-8'))
                if type(data) is not dict or set(data) != {'text'} or type(data['text']) is not str: raise ValueError()
                question = data['text'].strip()
                if not 0 < len(question) <= 600: raise ValueError()
            except (ValueError, UnicodeError, OSError, RecursionError):
                self._send(400, {'error':'invalid_input'}); return
            self._send(*preview.chat(question))
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', choices=[ORIGIN, 'http://127.0.0.1:8090'], default=ORIGIN)
    args = parser.parse_args()
    from app.llm.bien_semantic_chat import SemanticPreviewChat
    token = secrets.token_urlsafe(32)
    preview = Preview(lambda: SemanticPreviewChat(ROOT, EmptyMemory()))
    with ThreadingHTTPServer(('127.0.0.1',8091), handler_for(preview,token,args.origin)) as server:
        print('9.10A | text preview only | no audio, memory, or device calls', flush=True)
        print('Allowed browser origin:', args.origin, flush=True)
        print('Temporary BIEN preview token (do not share):', token, flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass

if __name__ == '__main__': main()
