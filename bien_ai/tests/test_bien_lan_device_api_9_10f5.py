import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import Mock, patch
from app.web.bien_lan_device_api import lan_device_handler, ReadOnlyPreview
from app.web.bien_preview_api import ROOT, EmptyMemory
from app.llm.bien_semantic_chat import SemanticPreviewChat
from app.llm.bien_intent import Decision
from test_bien_lan_speech_api_9_10f3 import wav, PCM, HOST, ORIGIN, IP

class LanDeviceTests(unittest.TestCase):
    def setUp(self):
        self.label='ON'
        classifier=Mock()
        classifier.classify.side_effect=lambda text: Decision(self.label,self.label,'OK',0.1)
        self.reader=Mock()
        self.reader.snapshot.return_value={'state':'OFF','state_source':'live_publish','state_age_seconds':.2}
        self.preview=ReadOnlyPreview(lambda:SemanticPreviewChat(ROOT,EmptyMemory(),classifier=classifier),lambda a:True,lambda a:'Biển ơi',lambda a:'Biển ơi',self.reader,lambda t:wav())
        self.server=ThreadingHTTPServer(('127.0.0.1',0),lan_device_handler(self.preview,'test-token',IP))
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);self.thread.start()
    def tearDown(self):self.server.shutdown();self.server.server_close();self.thread.join()
    def req(self,method,path,body=None,**headers):
        h={'Host':HOST,'Origin':ORIGIN,'Authorization':'Bearer test-token','Content-Type':'application/json'};h.update(headers)
        if isinstance(body,dict):body=json.dumps(body,ensure_ascii=False).encode()
        c=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=3)
        try:
            c.request(method,path,body,{k:v for k,v in h.items() if v is not None});r=c.getresponse();return r.status,json.loads(r.read()),dict(r.getheaders())
        finally:c.close()
    def chat(self,text,path='/bien/mock-chat'):return self.req('POST',path,{'text':text,**({} if path=='/bien/chat' else {'history':[]})})
    def state(self):return self.req('GET','/bien/mock-state')[1]
    def test_health(self):
        s,d,h=self.req('GET','/bien/health',Origin=None);self.assertEqual(s,200);self.assertEqual(d['phase'],'9.10F.5');self.assertTrue(d['mock_tools'] and d['device_read_only'] and d['wake']);self.assertFalse(d['device_control']);self.assertNotIn('led_lab_mode',d);self.assertEqual(h['Cache-Control'],'no-store')
    def test_ram_on_off(self):
        self.assertEqual(self.chat('Bật đèn đi.')[1]['tool']['status'],'STATE_CONFIRMED');self.assertEqual(self.state()['ram_state'],'ON');self.assertEqual(self.chat('Bật đèn đi.')[1]['tool']['status'],'ALREADY_IN_STATE');self.label='OFF';self.assertEqual(self.chat('Tắt đèn đi.')[1]['tool']['state'],'OFF');self.assertEqual(self.state()['commands'],2);self.reader.snapshot.assert_not_called()
    def test_negation(self):self.assertEqual(self.chat('Đừng bật đèn nhé.')[1]['tool']['status'],'NO_TOOL');self.assertEqual(self.state()['commands'],0)
    def test_wrong_target(self):self.assertEqual(self.chat('Bật quạt đi.')[1]['tool']['status'],'NO_TOOL')
    def test_preview_no_action(self):
        for path in ['/bien/chat','/bien/session-chat']:self.assertEqual(self.chat('Bật đèn đi.',path)[1]['route'],'semantic_control_preview')
        self.assertEqual(self.state()['commands'],0);self.reader.snapshot.assert_not_called()
    def test_read_question(self):
        for path in ['/bien/chat','/bien/session-chat']:self.assertEqual(self.chat('Đèn thật đang bật hay tắt?',path)[1]['device_read']['state'],'OFF')
        self.assertEqual(self.state()['commands'],0)
    def test_read_direct(self):
        s,d,h=self.req('GET','/bien/device-state',Origin=None);self.assertEqual(s,200);self.assertEqual(d['status'],'READ_CONFIRMED');self.assertTrue(d['read_only']);self.assertFalse(d['device_control']);self.assertEqual(h['Cache-Control'],'no-store')
    def test_read_error(self):self.reader.snapshot.side_effect=ValueError();self.assertEqual(self.req('GET','/bien/device-state')[1]['status'],'UNKNOWN')
    def test_mock_read_separation(self):self.assertEqual(self.chat('Trạng thái đèn thật')[1]['route'],'mock_read_only_notice');self.reader.snapshot.assert_not_called()
    def test_fault(self):self.preview._mock.fault='lost_response';self.assertEqual(self.chat('Bật đèn đi.')[1]['tool']['status'],'UNCONFIRMED');self.assertEqual(self.chat('Bật đèn đi.')[1]['tool']['status'],'FAULT_LATCHED');self.assertEqual(self.state()['control_requests'],1)
    def test_auth(self):
        for path in ['/bien/device-state','/bien/mock-state']:self.assertEqual(self.req('GET',path,Authorization=None)[0],401)
        self.assertEqual(self.req('POST','/bien/mock-chat',{},Authorization='Bearer bad')[0],401);self.reader.snapshot.assert_not_called()
    def test_origin(self):
        self.assertEqual(self.req('GET','/bien/device-state',Origin='https://example.org')[0],403);self.assertEqual(self.req('POST','/bien/mock-chat',{},Origin=None)[0],403)
    def test_host(self):self.assertEqual(self.req('GET','/bien/mock-state',Host='example.org')[0],403)
    def test_denied(self):
        for path in ['/bien/led-lab/propose','/bien/led-lab/commit','/bien/led-lab/cancel','/api/device/control','/api/device/sync','/bien/mock-chat?x=1']:self.assertEqual(self.req('POST',path,{})[0],404)
    def test_methods(self):self.assertEqual(self.req('GET','/bien/mock-chat')[0],404);self.assertEqual(self.req('POST','/bien/device-state',{})[0],404);self.assertEqual(self.req('OPTIONS','/bien/mock-chat')[0],405)
    def test_input(self):
        for body in [b'{"text":"a","text":"b","history":[]}',b' '*32769,{'text':'hi','history':None}]:self.assertEqual(self.req('POST','/bien/mock-chat',body)[0],400)
        self.assertEqual(self.req('POST','/bien/mock-chat',{},**{'Content-Type':'text/plain'})[0],415)
    def test_busy(self):
        self.preview.lock.acquire()
        try:self.assertEqual(self.req('GET','/bien/device-state')[0],409);self.assertEqual(self.req('GET','/bien/mock-state')[0],409)
        finally:self.preview.lock.release()
    def test_audio_regression(self):
        self.assertEqual(self.req('POST','/bien/transcribe',PCM,**{'Content-Type':'application/octet-stream'})[1]['transcript'],'Biển ơi');self.assertEqual(self.req('POST','/bien/wake',PCM,**{'Content-Type':'application/octet-stream'})[1]['wake_detected'],True);self.assertEqual(self.req('POST','/bien/tts',{'text':'hi'})[0],200);self.assertEqual(self.state()['commands'],0)
if __name__=='__main__':unittest.main()
