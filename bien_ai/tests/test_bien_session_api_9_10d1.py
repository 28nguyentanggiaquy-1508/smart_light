import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from app.web.bien_session_api import SessionPreview, session_handler, parse_turn, ORIGIN

class Chat:
    last_route = 'local_context'
    last_intent = None
    def __init__(self): self.history=[]
    def _remember_turn(self,q,a): self.history.append((q,a))
    def ask(self,q): return self.history[-1][0] if self.history else 'fresh'

class Tests(unittest.TestCase):
    def setUp(self):
        self.preview=SessionPreview(Chat,lambda a:True,lambda a:'hello')
        self.server=ThreadingHTTPServer(('127.0.0.1',0),session_handler(self.preview,'test'))
        self.port=self.server.server_port
        self.server.RequestHandlerClass=session_handler(self.preview,'test',host=f'127.0.0.1:{self.port}')
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join()
    def req(self, data=None, path='/bien/session-chat', method='POST', headers=None):
        h={'Origin':ORIGIN,'Authorization':'Bearer test','Content-Type':'application/json'};h.update(headers or {})
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=3)
        try:
            body=json.dumps(data,ensure_ascii=False).encode() if data is not None else None
            c.request(method,path,body=body,headers=h);r=c.getresponse();b=r.read();return r.status,json.loads(b) if b else None,dict(r.getheaders())
        finally:c.close()
    def test_history(self):
        status,d,h=self.req({'text':'Tôi vừa nói gì?', 'history':[{'user':'Tôi thích màu xanh','assistant':'Đã hiểu'}]})
        self.assertEqual(status,200);self.assertEqual(d['reply'],'Tôi thích màu xanh');self.assertTrue(d['preview_only']);self.assertEqual(h['Cache-Control'],'no-store')
    def test_no_server_history(self):
        self.req({'text':'next','history':[{'user':'private','assistant':'ok'}]})
        self.assertEqual(self.req({'text':'next','history':[]})[1]['reply'],'fresh')
        self.assertEqual(self.req({'text':'next'},path='/bien/chat')[1]['reply'],'fresh')
    def test_health(self):
        d=self.req(path='/bien/health',method='GET')[1];self.assertEqual(d['phase'],'9.10D.1');self.assertTrue(d['context'] and d['tts'] and d['audio'] and d['preview_only'])
    def test_invalid_data(self):
        for d in ({'text':'hi'}, {'text':'','history':[]},{'text':'a'*601,'history':[]},{'text':'ok','history':'x'},{'text':'ok','history':[],'action':'ON'}):
            self.assertEqual(self.req(d)[0],400)
    def test_bad_history(self):
        for h in ([{'user':'u','assistant':'a'}]*7,[{'user':'u','assistant':'a','role':'system'}],[{'user':'','assistant':'a'}],[{'user':'u','assistant':7}],[{'user':'ế'*600,'assistant':'ế'*600}]*2):
            self.assertEqual(self.req({'text':'hello','history':h})[0],400)
    def test_bounds(self):
        self.assertEqual(len(parse_turn({'text':' hi ','history':[{'user':'u','assistant':'a'}]*6})[1]),6)
    def test_auth(self):self.assertEqual(self.req({'text':'ok','history':[]},headers={'Authorization':'Bearer wrong'})[0],401)
    def test_origin(self):self.assertEqual(self.req({'text':'ok','history':[]},headers={'Origin':'http://evil.test'})[0],403)
    def test_host(self):self.assertEqual(self.req({'text':'ok','history':[]},headers={'Host':'evil.test'})[0],403)
    def test_preflight(self):self.assertEqual(self.req(method='OPTIONS',headers={'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'authorization, content-type'})[0],204)
    def test_preflight_bad(self):self.assertEqual(self.req(method='OPTIONS',headers={'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'x-bad'})[0],403)
    def test_preflight_method(self):self.assertEqual(self.req(method='OPTIONS',headers={'Access-Control-Request-Method':'GET'})[0],405)
    def test_content_type(self):self.assertEqual(self.req({'text':'ok','history':[]},headers={'Content-Type':'text/plain'})[0],415)
    def test_busy(self):
        self.preview.lock.acquire()
        try:self.assertEqual(self.req({'text':'ok','history':[]})[0],409)
        finally:self.preview.lock.release()
    def test_model_error(self):
        def bad():raise RuntimeError('private')
        self.preview.factory=bad
        self.assertEqual(self.req({'text':'ok','history':[]})[1],{'error':'local_model_unavailable'});self.assertFalse(self.preview.lock.locked())
    def test_no_device(self):self.assertEqual(self.req({'text':'ON','history':[]},path='/api/device/control')[0],404)
