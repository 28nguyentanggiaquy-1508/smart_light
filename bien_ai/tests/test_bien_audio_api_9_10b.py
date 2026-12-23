import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
import numpy as np
from app.web.bien_audio_api import AudioPreview, audio_handler, ORIGIN, MIN_BYTES, MAX_BYTES

class Chat:
    last_route='local_fact'; last_intent=None
    def ask(self,text): return 'Tôi tên là Biển.'

class Tests(unittest.TestCase):
    def setUp(self):
        self.calls=0
        def infer(audio):
            self.calls+=1
            self.assertEqual(audio.dtype, np.float32)
            return 'Bật đèn giúp tôi.'
        self.preview=AudioPreview(Chat,lambda a: True,infer)
        self.server=ThreadingHTTPServer(('127.0.0.1',0),audio_handler(self.preview,'test-token'))
        self.port=self.server.server_port
        self.server.RequestHandlerClass=audio_handler(self.preview,'test-token',host=f'127.0.0.1:{self.port}')
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True); self.thread.start()
        self.raw=(np.full(96000,2000,dtype='<i2')).tobytes()
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
    def req(self,method='POST',path='/bien/transcribe',raw=None,headers=None):
        h={'Origin':ORIGIN,'Authorization':'Bearer test-token','Content-Type':'application/octet-stream'}
        h.update(headers or {})
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=3)
        try:
            c.request(method,path,body=self.raw if raw is None and method=='POST' else raw,headers=h)
            r=c.getresponse(); data=r.read(); return r.status,dict(r.getheaders()),json.loads(data) if data else None
        finally: c.close()
    def test_audio(self):
        s,h,d=self.req(); self.assertEqual(s,200); self.assertEqual(d['transcript'],'Bật đèn giúp tôi.'); self.assertEqual(self.calls,1); self.assertTrue(d['preview_only']); self.assertEqual(h['Cache-Control'],'no-store')
    def test_health(self):
        s,_,d=self.req('GET','/bien/health'); self.assertEqual(s,200); self.assertEqual(d['phase'],'9.10B'); self.assertTrue(d['audio'])
    def test_text_compatibility(self):
        s,_,d=self.req(path='/bien/chat',raw=b'{"text":"test"}',headers={'Content-Type':'application/json'}); self.assertEqual(s,200); self.assertEqual(d['route'],'local_fact'); self.assertEqual(self.calls,0)
    def test_token(self): self.assertEqual(self.req(headers={'Authorization':'Bearer bad'})[0],401); self.assertEqual(self.calls,0)
    def test_origin(self):
        s,h,_=self.req(headers={'Origin':'https://example.com'}); self.assertEqual(s,403); self.assertNotIn('Access-Control-Allow-Origin',h); self.assertEqual(self.calls,0)
    def test_host(self): self.assertEqual(self.req(headers={'Host':'example.com'})[0],403)
    def test_options(self): self.assertEqual(self.req('OPTIONS',headers={'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'authorization,content-type'})[0],204)
    def test_options_bad_header(self): self.assertEqual(self.req('OPTIONS',headers={'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'x-other'})[0],403)
    def test_options_bad_origin(self): self.assertEqual(self.req('OPTIONS',headers={'Origin':'https://example.com','Access-Control-Request-Method':'POST'})[0],403)
    def test_content_type(self): self.assertEqual(self.req(headers={'Content-Type':'audio/wav'})[0],415)
    def test_short(self): self.assertEqual(self.req(raw=b'0'*(MIN_BYTES-2))[0],400)
    def test_large(self): self.assertEqual(self.req(raw=b'0'*(MAX_BYTES+2))[0],400)
    def test_odd(self): self.assertEqual(self.req(raw=b'0'*(MIN_BYTES+1))[0],400)
    def test_silence(self): self.assertEqual(self.req(raw=bytes(MAX_BYTES))[2],{'error':'no_speech'}); self.assertEqual(self.calls,0)
    def test_vad(self): self.preview.detect=lambda a:False; self.assertEqual(self.req()[2],{'error':'no_speech'}); self.assertEqual(self.calls,0)
    def test_clipping(self): self.assertEqual(self.req(raw=(np.full(96000,32767,dtype='<i2')).tobytes())[2],{'error':'clipping'}); self.assertEqual(self.calls,0)
    def test_busy(self):
        self.preview.lock.acquire()
        try: self.assertEqual(self.req()[0],409)
        finally: self.preview.lock.release()
    def test_asr_error(self):
        def broken(a): raise RuntimeError('private detail')
        self.preview.infer=broken; self.assertEqual(self.req()[2],{'error':'local_asr_unavailable'})
    def test_empty_transcript(self): self.preview.infer=lambda a:' '; self.assertEqual(self.req()[2],{'error':'invalid_transcript'})
    def test_no_device_path(self): self.assertEqual(self.req(path='/api/device/control')[0],404); self.assertEqual(self.calls,0)
