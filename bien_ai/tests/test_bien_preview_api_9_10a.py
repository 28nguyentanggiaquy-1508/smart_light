import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from app.web.bien_preview_api import Preview, handler_for, ORIGIN

class Chat:
    last_route='local_fact'
    last_intent=None
    def ask(self, text): return 'Tôi tên là Biển.'

class Tests(unittest.TestCase):
    def setUp(self):
        self.count=0
        def factory():
            self.count+=1
            return Chat()
        self.preview=Preview(factory)
        self.server=ThreadingHTTPServer(('127.0.0.1',0), handler_for(self.preview,'test-token'))
        # Test with actual dynamically assigned loopback port and strict host validation.
        self.port=self.server.server_port
        self.server.RequestHandlerClass=handler_for(self.preview,'test-token',host=f'127.0.0.1:{self.port}')
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True); self.thread.start()
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
    def request(self, method='POST', path='/bien/chat', body=None, headers=None):
        h={'Origin':ORIGIN,'Authorization':'Bearer test-token','Content-Type':'application/json'}
        h.update(headers or {})
        if body is None and method=='POST': body=json.dumps({'text':'Bạn tên gì?'})
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=3)
        try:
            c.request(method,path,body=body,headers=h); r=c.getresponse(); raw=r.read()
            return r.status,dict(r.getheaders()),json.loads(raw) if raw else None
        finally: c.close()
    def test_health(self):
        s,h,d=self.request('GET','/bien/health'); self.assertEqual(s,200); self.assertTrue(d['preview_only']); self.assertEqual(h['Cache-Control'],'no-store')
    def test_chat(self):
        s,h,d=self.request(); self.assertEqual(s,200); self.assertEqual(d['reply'],'Tôi tên là Biển.'); self.assertEqual(h['Access-Control-Allow-Origin'],ORIGIN)
    def test_fresh_context(self):
        self.request(); self.request(); self.assertEqual(self.count,2)
    def test_token(self): self.assertEqual(self.request(headers={'Authorization':'Bearer wrong'})[0],401)
    def test_origin(self):
        s,h,_=self.request(headers={'Origin':'https://example.com'}); self.assertEqual(s,403); self.assertNotIn('Access-Control-Allow-Origin',h)
    def test_host(self): self.assertEqual(self.request(headers={'Host':'example.com'})[0],403)
    def test_preflight(self): self.assertEqual(self.request('OPTIONS',headers={'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'authorization,content-type'})[0],204)
    def test_bad_preflight(self): self.assertEqual(self.request('OPTIONS',headers={'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'x-other'})[0],403)
    def test_bad_json(self): self.assertEqual(self.request(body='{')[0],400)
    def test_empty(self): self.assertEqual(self.request(body='{"text":"   "}')[0],400)
    def test_extra(self): self.assertEqual(self.request(body='{"text":"ON","tool":"control"}')[0],400)
    def test_length(self): self.assertEqual(self.request(body=json.dumps({'text':'a'*601}))[0],400)
    def test_large(self): self.assertEqual(self.request(body='a'*4097)[0],400)
    def test_content_type(self): self.assertEqual(self.request(headers={'Content-Type':'text/plain'})[0],415)
    def test_device_path(self): self.assertEqual(self.request(path='/api/device/control')[0],404); self.assertEqual(self.count,0)
    def test_busy(self):
        self.preview.lock.acquire()
        try: self.assertEqual(self.request()[0],409)
        finally: self.preview.lock.release()
    def test_model_error(self):
        def broken(): raise RuntimeError('private detail')
        self.preview.factory=broken
        self.assertEqual(self.request()[2],{'error':'local_model_unavailable'})
