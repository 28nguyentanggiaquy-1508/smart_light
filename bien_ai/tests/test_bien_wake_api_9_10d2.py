import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from app.web.bien_wake_api import WakePreview, wake_handler, exact_wake, ORIGIN, MAX_BYTES

class Tests(unittest.TestCase):
    def setUp(self):
        self.a = self.b = 'Biển ơi'
        self.calls = []
        def baseline(audio):
            self.calls.append('a'); return self.a
        def hotwords(audio):
            self.calls.append('b'); return self.b
        def no_chat():
            raise AssertionError('wake must not call LLM')
        self.preview = WakePreview(no_chat, lambda a: True, hotwords, baseline)
        self.server = ThreadingHTTPServer(('127.0.0.1',0),wake_handler(self.preview,'test'))
        self.port = self.server.server_port
        self.server.RequestHandlerClass = wake_handler(self.preview,'test',host=f'127.0.0.1:{self.port}')
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True)
        self.thread.start()
        self.raw = b'\x00\x10' * (MAX_BYTES//2)
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
    def req(self, body=None, method='POST', path='/bien/wake', headers=None):
        h={'Origin':ORIGIN,'Authorization':'Bearer test','Content-Type':'application/octet-stream'}; h.update(headers or {})
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=4)
        try:
            c.request(method,path,body=self.raw if body is None and method=='POST' else body,headers=h)
            r=c.getresponse(); raw=r.read(); return r.status,json.loads(raw) if raw else None,dict(r.getheaders())
        finally: c.close()
    def test_exact(self):
        self.assertTrue(exact_wake('  BIỂN  ƠI! ')); self.assertTrue(exact_wake('Bie\u0302\u0309n ơi'))
        for text in ('Biến ơi','Biển ai','Nói Biển ơi','Biển ơi bật đèn','Biển ơi? bật đèn', None, 'Biển. ơi'):
            self.assertFalse(exact_wake(text))
    def test_hit(self):
        status,data,h=self.req(); self.assertEqual(status,200); self.assertEqual(data,{'wake_detected':True,'preview_only':True,'reason':'accepted'}); self.assertEqual(self.calls,['a','b']); self.assertEqual(h['Cache-Control'],'no-store')
    def test_disagreement(self):
        self.a='Biến ơi'; self.assertFalse(self.req()[1]['wake_detected'])
        self.a='Biển ơi'; self.b='Biển ai'; self.assertFalse(self.req()[1]['wake_detected'])
    def test_suffix(self):
        self.a=self.b='Biển ơi bật đèn'; self.assertFalse(self.req()[1]['wake_detected'])
    def test_nonwake(self):
        self.a=self.b='Bật đèn đi'; self.assertFalse(self.req()[1]['wake_detected'])
    def test_silence(self):
        self.assertEqual(self.req(body=bytes(MAX_BYTES))[1]['reason'],'no_speech'); self.assertEqual(self.calls,[])
    def test_clipping(self):
        self.assertEqual(self.req(body=b'\xff\x7f'*(MAX_BYTES//2))[1]['reason'],'clipping'); self.assertEqual(self.calls,[])
    def test_invalid_length(self): self.assertEqual(self.req(body=b'x'*10)[0],400)
    def test_auth(self): self.assertEqual(self.req(headers={'Authorization':'Bearer wrong'})[0],401); self.assertEqual(self.calls,[])
    def test_origin(self): self.assertEqual(self.req(headers={'Origin':'http://example.com'})[0],403)
    def test_host(self): self.assertEqual(self.req(headers={'Host':'example.com'})[0],403)
    def test_content_type(self): self.assertEqual(self.req(headers={'Content-Type':'text/plain'})[0],415)
    def test_busy(self):
        with self.preview.lock: self.assertEqual(self.req()[0],409)
        self.assertEqual(self.calls,[])
    def test_health(self): self.assertEqual(self.req(method='GET',path='/bien/health')[1]['phase'],'9.10D.2')
    def test_preflight(self): self.assertEqual(self.req(method='OPTIONS',headers={'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'authorization, content-type'})[0],204)
    def test_bad_preflight(self): self.assertEqual(self.req(method='OPTIONS',headers={'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'x-other'})[0],403)
    def test_no_control(self): self.assertEqual(self.req(path='/api/device/control',body=b'{}')[0],404)
    def test_error(self):
        def fail(audio): raise RuntimeError('private')
        self.preview._probe.infer=fail
        self.assertEqual(self.req()[1],{'error':'local_asr_unavailable'}); self.assertFalse(self.preview.lock.locked())
