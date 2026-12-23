import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from app.web.bien_lan_session_api import lan_session_handler
from app.web.bien_wake_api import WakePreview
from test_bien_lan_speech_api_9_10f3 import wav, PCM, HOST, ORIGIN, IP

class Chat:
    last_route='local_context'; last_intent=None
    def __init__(self): self.history=[]
    def _remember_turn(self,q,a): self.history.append((q,a))
    def ask(self,q): return self.history[-1][0] if self.history else 'new session'

class Tests(unittest.TestCase):
    def setUp(self):
        self.calls=[]
        self.a=self.b='Biển ơi'
        def baseline(audio): self.calls.append('A'); return self.a
        def hotwords(audio): self.calls.append('B'); return self.b
        self.preview=WakePreview(Chat,lambda a:True,hotwords,baseline,lambda t:wav())
        self.s=ThreadingHTTPServer(('127.0.0.1',0),lan_session_handler(self.preview,'test-token',IP))
        self.t=threading.Thread(target=self.s.serve_forever,kwargs={'poll_interval':.01},daemon=True); self.t.start()
    def tearDown(self): self.s.shutdown(); self.s.server_close(); self.t.join()
    def req(self,path='/bien/session-chat',body=None,method='POST',**kw):
        if body is None: body={'text':'Câu trước?','history':[]}
        if isinstance(body,dict): body=json.dumps(body,ensure_ascii=False).encode('utf-8')
        h={'Host':HOST,'Origin':ORIGIN,'Authorization':'Bearer test-token','Content-Type':'application/json'};h.update(kw)
        c=http.client.HTTPConnection('127.0.0.1',self.s.server_port,timeout=3)
        try:
            c.request(method,path,body if method=='POST' else None,{k:v for k,v in h.items() if v is not None});r=c.getresponse();return r.status,dict(r.getheaders()),json.loads(r.read())
        finally:c.close()
    def wake(self,body=PCM,**kw): return self.req('/bien/wake',body,**{'Content-Type':'application/octet-stream',**kw})
    def test_health(self):
        s,h,d=self.req('/bien/health',method='GET',Origin=None);self.assertEqual(s,200);self.assertEqual(d['phase'],'9.10F.4');self.assertTrue(d['context'] and d['wake'] and d['audio'] and d['tts']);self.assertFalse(any(d[k] for k in ['device_control','device_read_only','mock_tools']));self.assertEqual(h['Cache-Control'],'no-store')
    def test_context(self):
        d=self.req(body={'text':'Câu trước?','history':[{'user':'MQTT là gì?','assistant':'giao thức'}]})[2]; self.assertEqual(d['reply'],'MQTT là gì?')
    def test_no_cross_session(self):
        self.test_context();self.assertEqual(self.req()[2]['reply'],'new session')
    def test_chat_remains_stateless(self):
        self.test_context();self.assertEqual(self.req('/bien/chat',{'text':'hi'})[2]['reply'],'new session')
    def test_history_limit(self):self.assertEqual(self.req(body={'text':'hi','history':[{'user':'u','assistant':'a'}]*7})[0],400)
    def test_history_bytes(self):self.assertEqual(self.req(body={'text':'hi','history':[{'user':'ế'*600,'assistant':'ế'*600}]*2})[0],400)
    def test_history_shape(self):
        for history in (None,{},[{'user':'a'}],[{'user':'','assistant':'b'}],[{'user':2,'assistant':'a'}]):
            with self.subTest(history=history):self.assertEqual(self.req(body={'text':'hi','history':history})[0],400)
    def test_duplicate_json(self): self.assertEqual(self.req(body=b'{"text":"a","text":"b","history":[]}')[0],400)
    def test_large_body(self):self.assertEqual(self.req(body=b' '*32769)[0],400)
    def test_wake_accept(self):
        s,h,d=self.wake();self.assertEqual(s,200);self.assertTrue(d['wake_detected']);self.assertEqual(self.calls,['A','B']);self.assertNotIn('transcript',d);self.assertEqual(h['Cache-Control'],'no-store')
    def test_wake_disagreement(self):self.a='Biến ơi';self.assertFalse(self.wake()[2]['wake_detected'])
    def test_wake_suffix(self):self.a=self.b='Biển ơi bật đèn';self.assertFalse(self.wake()[2]['wake_detected'])
    def test_wake_silence(self):self.assertFalse(self.wake(b'\0'*192000)[2]['wake_detected']);self.assertEqual(self.calls,[])
    def test_wake_short(self):self.assertEqual(self.wake(b'12')[0],400)
    def test_wake_clipping(self):self.assertFalse(self.wake(b'\xff\x7f'*96000)[2]['wake_detected']);self.assertEqual(self.calls,[])
    def test_auth(self):self.assertEqual(self.req(Authorization='Bearer wrong')[0],401);self.assertEqual(self.wake(Authorization=None)[0],401);self.assertEqual(self.calls,[])
    def test_origin(self):self.assertEqual(self.req(Origin='https://example.com')[0],403);self.assertEqual(self.wake(Origin=None)[0],403)
    def test_host(self):self.assertEqual(self.req(Host='example.com')[0],403)
    def test_mime(self):self.assertEqual(self.req(**{'Content-Type':'text/plain'})[0],415);self.assertEqual(self.wake(**{'Content-Type':'application/json'})[0],415)
    def test_busy(self):
        self.preview.lock.acquire()
        try:self.assertEqual(self.req()[0],409);self.assertEqual(self.wake()[0],409)
        finally:self.preview.lock.release()
    def test_denied(self):
        for path in ['/bien/mock-chat','/bien/mock-state','/bien/led-lab/commit','/api/device/control','/bien/session-chat?x=1','/bien/wake?x=1']:
            with self.subTest(path=path):self.assertEqual(self.req(path)[0],404)
    def test_method(self):self.assertEqual(self.req(method='GET')[0],404);self.assertEqual(self.req(method='OPTIONS')[0],405)
    def test_speech_regression(self):self.assertEqual(self.req('/bien/transcribe',PCM,**{'Content-Type':'application/octet-stream'})[2]['transcript'],'Biển ơi');self.assertEqual(self.req('/bien/tts',{'text':'hi'})[0],200)
