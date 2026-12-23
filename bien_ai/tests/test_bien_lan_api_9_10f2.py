import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from app.web.bien_preview_api import Preview
from app.web.bien_lan_text_api import lan_origin,lan_handler

IP='192.168.1.229'; HOST=IP+':8443'; ORIGIN='https://'+HOST
class Chat:
    last_route='local_fact'; last_intent=None
    def ask(self,text): return 'Tôi tên là Biển.'
class Tests(unittest.TestCase):
    def setUp(self):
        self.calls=0
        def factory(): self.calls+=1; return Chat()
        self.preview=Preview(factory)
        self.s=ThreadingHTTPServer(('127.0.0.1',0),lan_handler(self.preview,'test-token',IP))
        self.t=threading.Thread(target=self.s.serve_forever,kwargs={'poll_interval':.01},daemon=True); self.t.start()
    def tearDown(self): self.s.shutdown(); self.s.server_close(); self.t.join()
    def req(self,method='POST',path='/bien/chat',body='{"text":"hello"}',**kw):
        h={'Host':HOST,'Origin':ORIGIN,'Authorization':'Bearer test-token','Content-Type':'application/json'}; h.update(kw)
        h={k:v for k,v in h.items() if v is not None}
        c=http.client.HTTPConnection('127.0.0.1',self.s.server_port,timeout=3)
        try:
            c.request(method,path,body if method=='POST' else None,h); r=c.getresponse(); return r.status,dict(r.getheaders()),json.loads(r.read())
        finally:c.close()
    def test_health(self):
        s,h,d=self.req('GET','/bien/health',Origin=None); self.assertEqual(s,200); self.assertEqual(d['phase'],'9.10F.2'); self.assertFalse(d['device_control']); self.assertFalse(d['audio']); self.assertEqual(h['Cache-Control'],'no-store')
    def test_chat(self): self.assertEqual(self.req()[2]['reply'],'Tôi tên là Biển.'); self.assertEqual(self.calls,1)
    def test_fresh(self): self.req(); self.req(); self.assertEqual(self.calls,2)
    def test_auth(self): self.assertEqual(self.req(Authorization='Bearer wrong')[0],401)
    def test_host(self): self.assertEqual(self.req(Host='example.com')[0],403)
    def test_origin(self): self.assertEqual(self.req(Origin='https://example.com')[0],403)
    def test_no_post_origin(self): self.assertEqual(self.req(Origin=None)[0],403)
    def test_wrong_health_origin(self): self.assertEqual(self.req('GET','/bien/health',Origin='null')[0],403)
    def test_bad_json(self): self.assertEqual(self.req(body='{')[0],400)
    def test_duplicate(self): self.assertEqual(self.req(body='{"text":"x","text":"y"}')[0],400)
    def test_extra(self): self.assertEqual(self.req(body='{"text":"x","tool":"ON"}')[0],400)
    def test_empty(self): self.assertEqual(self.req(body='{"text":" "}')[0],400)
    def test_long(self): self.assertEqual(self.req(body=json.dumps({'text':'a'*601}))[0],400)
    def test_large(self): self.assertEqual(self.req(body='a'*4097)[0],400)
    def test_mime(self): self.assertEqual(self.req(**{'Content-Type':'text/plain'})[0],415)
    def test_denied_paths(self):
        for p in ('/bien/tts','/bien/transcribe','/bien/wake','/bien/mock-chat','/bien/led-lab/commit','/api/device/control','/bien/chat?x=1'):
            with self.subTest(p=p): self.assertEqual(self.req(path=p)[0],404)
        self.assertEqual(self.calls,0)
    def test_options(self): self.assertEqual(self.req('OPTIONS')[0],405)
    def test_busy(self):
        self.preview.lock.acquire()
        try:self.assertEqual(self.req()[0],409)
        finally:self.preview.lock.release()
    def test_ip(self):
        for ip in ('127.0.0.1','8.8.8.8','169.254.1.1','192.168.1.229:8443','example.com'):
            with self.subTest(ip=ip),self.assertRaises(ValueError):lan_origin(ip)
        self.assertEqual(lan_origin(IP),ORIGIN)
