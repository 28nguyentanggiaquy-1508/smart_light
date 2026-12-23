import base64
import http.client
import io
import json
import threading
import unittest
import wave
from http.server import ThreadingHTTPServer
from app.web.bien_tts_api import SpeechPreview, speech_handler, validate_wav, ORIGIN, MAX_WAV


def wav_data(channels=1, width=2, frames=1600):
    out = io.BytesIO()
    with wave.open(out,'wb') as w:
        w.setnchannels(channels); w.setsampwidth(width); w.setframerate(16000)
        w.writeframes(bytes(frames*channels*width))
    return out.getvalue()

class Chat:
    last_route='local_fact'; last_intent=None
    def ask(self, text): return 'Tôi tên là Biển.'

class Tests(unittest.TestCase):
    def setUp(self):
        self.calls=[]; self.wav=wav_data()
        def synth(t): self.calls.append(t); return self.wav
        self.preview=SpeechPreview(Chat,lambda a:True,lambda a:'Xin chào',synth)
        self.server=ThreadingHTTPServer(('127.0.0.1',0),speech_handler(self.preview,'test-token'))
        self.port=self.server.server_port
        self.server.RequestHandlerClass=speech_handler(self.preview,'test-token',host=f'127.0.0.1:{self.port}')
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True); self.thread.start()
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
    def req(self,method='POST',path='/bien/tts',body=None,headers=None):
        h={'Origin':ORIGIN,'Authorization':'Bearer test-token','Content-Type':'application/json'}; h.update(headers or {})
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=3)
        try:
            c.request(method,path,body=b'{"text":"hello"}' if body is None and method=='POST' else body,headers=h)
            r=c.getresponse(); b=r.read(); return r.status,dict(r.getheaders()),json.loads(b) if b else None
        finally: c.close()
    def test_wav(self):
        s,h,d=self.req(); self.assertEqual(s,200); self.assertEqual(base64.b64decode(d['wav_base64']),self.wav); self.assertEqual(self.calls,['hello']); self.assertEqual(h['Cache-Control'],'no-store'); self.assertTrue(d['preview_only'])
    def test_health(self): self.assertEqual(self.req('GET','/bien/health')[2],{'status':'ok','phase':'9.10C','preview_only':True,'context':False,'audio':True,'tts':True})
    def test_chat(self): self.assertEqual(self.req(path='/bien/chat')[2]['reply'],'Tôi tên là Biển.'); self.assertFalse(self.calls)
    def test_asr(self): self.assertEqual(self.req(path='/bien/transcribe',body=b'\x00\x10'*96000,headers={'Content-Type':'application/octet-stream'})[2]['transcript'],'Xin chào'); self.assertFalse(self.calls)
    def test_token(self): self.assertEqual(self.req(headers={'Authorization':'Bearer bad'})[0],401); self.assertFalse(self.calls)
    def test_origin(self): self.assertEqual(self.req(headers={'Origin':'https://example.com'})[0],403); self.assertFalse(self.calls)
    def test_host(self): self.assertEqual(self.req(headers={'Host':'example.com'})[0],403); self.assertFalse(self.calls)
    def test_options(self): self.assertEqual(self.req('OPTIONS',headers={'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'authorization, content-type'})[0],204)
    def test_options_bad(self): self.assertEqual(self.req('OPTIONS',headers={'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'x-bad'})[0],403)
    def test_options_method(self): self.assertEqual(self.req('OPTIONS',headers={'Access-Control-Request-Method':'GET'})[0],405)
    def test_empty(self): self.assertEqual(self.req(body=b'{"text":" "}')[0],400); self.assertFalse(self.calls)
    def test_long(self): self.assertEqual(self.req(body=json.dumps({'text':'a'*601}).encode())[0],400); self.assertFalse(self.calls)
    def test_extra(self): self.assertEqual(self.req(body=b'{"text":"test","action":"ON"}')[0],400); self.assertFalse(self.calls)
    def test_malformed(self): self.assertEqual(self.req(body=b'{broken')[0],400); self.assertFalse(self.calls)
    def test_content_type(self): self.assertEqual(self.req(headers={'Content-Type':'text/plain'})[0],415); self.assertFalse(self.calls)
    def test_busy(self):
        self.preview.lock.acquire()
        try: self.assertEqual(self.req()[0],409); self.assertFalse(self.calls)
        finally: self.preview.lock.release()
    def test_worker_error(self):
        def fail(t): raise RuntimeError('private data')
        self.preview.synthesize=fail
        self.assertEqual(self.req()[2],{'error':'local_tts_unavailable'}); self.assertFalse(self.preview.lock.locked())
    def test_invalid_wav(self): self.wav=b'not-a-wav'; self.assertEqual(self.req()[0],503)
    def test_device_path(self): self.assertEqual(self.req(path='/api/device/control')[0],404); self.assertFalse(self.calls)
    def test_wav_format(self):
        for b in (wav_data(channels=2),wav_data(width=1),wav_data(frames=0),wav_data()[:-2],bytes(MAX_WAV+1)):
            with self.assertRaises((ValueError,wave.Error)): validate_wav(b)
