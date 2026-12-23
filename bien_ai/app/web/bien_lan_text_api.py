"""9.10F.2: separate loopback text API for the HTTPS LAN PWA. No device imports."""
import argparse
import ipaddress
import json
import secrets
from http.server import ThreadingHTTPServer
from app.web.bien_preview_api import ROOT, Preview, EmptyMemory, handler_for

PORT = 8093
PHASE = '9.10F.2'
PRIVATE_NETS = tuple(ipaddress.IPv4Network(x) for x in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))

def lan_origin(ip):
    addr = ipaddress.IPv4Address(ip)
    if not any(addr in net for net in PRIVATE_NETS):
        raise ValueError('Use a private Wi-Fi IPv4 address')
    return f'https://{addr}:8443'

def unique_object(pairs):
    result = {}
    for k,v in pairs:
        if k in result: raise ValueError('duplicate key')
        result[k] = v
    return result

def lan_handler(preview, token, ip):
    origin = lan_origin(ip)
    host = origin.removeprefix('https://')
    base = handler_for(preview, token, origin=origin, host=host)
    class Handler(base):
        def _allowed_origin(self):
            origins = self.headers.get_all('Origin') or []
            return self.headers.get_all('Host') == [host] and (
                origins == [origin] or (self.command == 'GET' and not origins))
        def do_OPTIONS(self): self._send(405, {'error':'method_denied'})
        def do_GET(self):
            if not self._auth(): return
            if self.path != '/bien/health': self._send(404, {'error':'not_found'}); return
            if self.headers.get_all('Transfer-Encoding') or (self.headers.get_all('Content-Length') or ['0']) != ['0']:
                self._send(400, {'error':'invalid_input'}); return
            self._send(200, {'status':'ok','phase':PHASE,'preview_only':True,'context':False,'audio':False,'tts':False,'wake':False,'device_control':False,'device_read_only':False,'mock_tools':False})
        def do_POST(self):
            if not self._auth(): return
            if self.path != '/bien/chat': self._send(404, {'error':'not_found'}); return
            if self.headers.get_all('Transfer-Encoding') or self.headers.get_all('Content-Type') != ['application/json']:
                self._send(415, {'error':'invalid_content_type'}); return
            try:
                lens = self.headers.get_all('Content-Length') or []
                if len(lens)!=1 or not lens[0].isascii() or not lens[0].isdigit() or len(lens[0])>4: raise ValueError()
                n=int(lens[0])
                if not 0<n<=4096: raise ValueError()
                raw=self.rfile.read(n)
                if len(raw)!=n: raise ValueError()
                data=json.loads(raw.decode('utf-8'),object_pairs_hook=unique_object)
                if type(data) is not dict or set(data)!={'text'} or type(data['text']) is not str: raise ValueError()
                question=data['text'].strip()
                if not 0<len(question)<=600: raise ValueError()
            except (ValueError,UnicodeError,OSError,RecursionError):
                self._send(400, {'error':'invalid_input'}); return
            self._send(*preview.chat(question))
    return Handler

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--lan-ip',required=True)
    a=p.parse_args()
    try: origin=lan_origin(a.lan_ip)
    except ValueError as e: p.error(str(e))
    from app.llm.bien_semantic_chat import SemanticPreviewChat
    preview=Preview(lambda: SemanticPreviewChat(ROOT,EmptyMemory()))
    token=secrets.token_urlsafe(32)
    with ThreadingHTTPServer(('127.0.0.1',PORT),lan_handler(preview,token,a.lan_ip)) as server:
        print('9.10F.2 | HTTPS LAN text preview only | no device or audio routes',flush=True)
        print('Allowed PWA origin:',origin,flush=True)
        print('Temporary BIEN LAN token (do not share):',token,flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
if __name__=='__main__': main()
