import base64
import http.client
import io
import json
import threading
import unittest
import wave
from http.server import ThreadingHTTPServer
from app.web.bien_lan_speech_api import lan_speech_handler, SpeechPreview

IP='192.168.1.229'; HOST=IP+':8443'; ORIGIN='https://'+HOST
PCM=b'\x00\x20'*96000

def wav():
    b=io.BytesIO()
    with wave.open(b,'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050); w.writeframes(b'\x00\x10'*2205)
    return b.getvalue()
class Chat:
    last_route='local_fact'; last_intent=None
    def ask(self,text): return 'Tôi tên là Biển.'
class Tests(unittest.TestCase):
    def setUp(self):
        self.calls=[]
        def infer(a): self.calls.append('asr'); return 'Bạn tên gì?'
        def synth(t): self.calls.append('tts'); return wav()
        self.preview=SpeechPreview(Chat,lambda a:True,infer,synth)
        self.s=ThreadingHTTPServer(('127.0.0.1',0),lan_speech_handler(self.preview,'test-token',IP))
        self.t=threading.Thread(target=self.s.serve_forever,kwargs={'poll_interval':.01},daemon=True); self.t.start()
    def tearDown(self): self.s.shutdown(); self.s.server_close(); self.t.join()
    def req(self,path='/bien/transcribe',body=PCM,method='POST',**kw):
        h={'Host':HOST,'Origin':ORIGIN,'Authorization':'Bearer test-token','Content-Type':'application/octet-stream'}; h.update(kw)
        if isinstance(body,str): body=body.encode("utf-8")
        c=http.client.HTTPConnection('127.0.0.1',self.s.server_port,timeout=3)
        try:
            c.request(method,path,body if method=='POST' else None,{k:v for k,v in h.items() if v is not None}); r=c.getresponse(); return r.status,dict(r.getheaders()),json.loads(r.read())
        finally:c.close()
    def tts(self,body='{"text":"Tôi tên là Biển."}',**kw): return self.req('/bien/tts',body,**{'Content-Type':'application/json',**kw})
    def test_health(self):
        s,h,d=self.req('/bien/health',method='GET',Origin=None); self.assertEqual(s,200); self.assertEqual(d['phase'],'9.10F.3'); self.assertTrue(d['audio'] and d['tts']); self.assertFalse(any(d[k] for k in ['context','wake','device_control','device_read_only','mock_tools'])); self.assertEqual(h['Cache-Control'],'no-store')
    def test_chat(self): self.assertEqual(self.req('/bien/chat','{"text":"hello"}',**{'Content-Type':'application/json'})[2]['reply'],'Tôi tên là Biển.')
    def test_pcm(self):
        s,h,d=self.req(); self.assertEqual(s,200); self.assertEqual(d['transcript'],'Bạn tên gì?'); self.assertEqual(h['Cache-Control'],'no-store'); self.assertEqual(self.calls,['asr'])
    def test_tts(self):
        s,h,d=self.tts(); self.assertEqual(s,200); self.assertEqual(base64.b64decode(d['wav_base64']),wav()); self.assertEqual(h['Cache-Control'],'no-store'); self.assertEqual(self.calls,['tts'])
    def test_silence(self): self.assertEqual(self.req(body=b'\0'*192000)[2]['error'],'no_speech'); self.assertEqual(self.calls,[])
    def test_vad(self): self.preview.detect=lambda a:False; self.assertEqual(self.req()[0],422)
    def test_clip(self): self.assertEqual(self.req(body=b'\xff\x7f'*96000)[2]['error'],'clipping')
    def test_peak(self): self.assertEqual(self.req(body=b'\xff\x7f'+PCM[2:])[0],200)
    def test_short(self): self.assertEqual(self.req(body=b'12')[0],400)
    def test_odd(self): self.assertEqual(self.req(body=PCM[:-1])[0],400)
    def test_large(self): self.assertEqual(self.req(body=PCM+b'12')[0],400)
    def test_mime(self): self.assertEqual(self.req(**{'Content-Type':'text/plain'})[0],415)
    def test_auth(self): self.assertEqual(self.req(Authorization='Bearer wrong')[0],401); self.assertEqual(self.tts(Authorization=None)[0],401); self.assertEqual(self.calls,[])
    def test_origin(self): self.assertEqual(self.req(Origin='https://example.com')[0],403); self.assertEqual(self.tts(Origin=None)[0],403)
    def test_host(self): self.assertEqual(self.req(Host='example.com')[0],403)
    def test_tts_bad(self):
        for body in ('{','{"text":"x","text":"y"}','{"text":" "}','{"text":12}','{"text":"x","extra":true}',json.dumps({'text':'a'*601})):
            with self.subTest(body=body): self.assertEqual(self.tts(body)[0],400)
        self.assertEqual(self.calls,[])
    def test_tts_invalid_wav(self): self.preview.synthesize=lambda t:b'bad'; self.assertEqual(self.tts()[0],503)
    def test_infer_failure(self):
        def fail(a): raise RuntimeError()
        self.preview.infer=fail; self.assertEqual(self.req()[0],503)
    def test_busy(self):
        self.preview.lock.acquire()
        try: self.assertEqual(self.req()[0],409); self.assertEqual(self.tts()[0],409)
        finally: self.preview.lock.release()
    def test_denied(self):
        for path in ['/bien/wake','/bien/session-chat','/bien/mock-chat','/bien/led-lab/commit','/api/device/control','/bien/transcribe?x=1']:
            with self.subTest(path=path): self.assertEqual(self.req(path)[0],404)
        self.assertEqual(self.calls,[])
    def test_options(self): self.assertEqual(self.req(method='OPTIONS')[0],405)
    def test_get_tts(self): self.assertEqual(self.req('/bien/tts',method='GET')[0],404)
