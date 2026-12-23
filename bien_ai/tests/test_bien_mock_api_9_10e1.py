import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import Mock, patch

from app.llm.bien_chat import BienChat
from app.llm.bien_intent import Decision
from app.llm.bien_semantic_chat import SemanticPreviewChat
from app.web.bien_mock_tool_api import MockToolPreview, mock_handler, CHAT_PATH, STATE_PATH, ROOT, ORIGIN
from app.web.bien_audio_api import MAX_BYTES
from app.web.bien_preview_api import EmptyMemory


class MockApiTests(unittest.TestCase):
    def setUp(self):
        self.label = 'ON'
        self.classifier = Mock()
        self.classifier.classify.side_effect = lambda text: Decision(self.label,self.label,'OK',0.1)
        self.preview = MockToolPreview(lambda: SemanticPreviewChat(ROOT, EmptyMemory(), classifier=self.classifier),
                                       lambda audio: True, lambda audio:'Biển ơi', lambda audio:'Biển ơi')
        self.server = ThreadingHTTPServer(('127.0.0.1',0),mock_handler(self.preview,'test'))
        self.port = self.server.server_port
        self.server.RequestHandlerClass = mock_handler(self.preview,'test',host=f'127.0.0.1:{self.port}')
        self.thread = threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True)
        self.thread.start()
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
    def req(self, method, path, data=None, headers=None):
        h = {'Origin':ORIGIN,'Authorization':'Bearer test','Content-Type':'application/json'}
        h.update(headers or {})
        body = data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode('utf-8') if data is not None else None
        c = http.client.HTTPConnection('127.0.0.1',self.port,timeout=4)
        try:
            c.request(method,path,body=body,headers=h)
            r=c.getresponse(); raw=r.read()
            return r.status,json.loads(raw) if raw else None,dict(r.getheaders())
        finally: c.close()
    def chat(self,text,history=None):
        return self.req('POST',CHAT_PATH,{'text':text,'history':history or []})
    def state(self): return self.req('GET',STATE_PATH)[1]
    def test_initial(self):
        self.assertEqual(self.state(),{'preview_only':True,'simulated':True,'ram_state':'OFF','commands':0,'control_requests':0,'fault_latched':False})
    def test_on_off_duplicate(self):
        r=self.chat('Trời tối quá, bật đèn giúp tôi.')[1]
        self.assertEqual(r['tool'],{'status':'STATE_CONFIRMED','state':'ON','command_sent':True}); self.assertIn('giả lập',r['reply'])
        self.assertEqual(self.chat('Bật đèn đi.')[1]['tool']['status'],'ALREADY_IN_STATE'); self.assertEqual(self.state()['commands'],1)
        self.label='OFF'; self.assertEqual(self.chat('Tôi chuẩn bị đi ngủ, tắt hết đèn giúp tôi.')[1]['tool']['state'],'OFF')
        self.assertEqual(self.state()['commands'],2)
    def test_negation(self):
        self.label='NO_ACTION'; r=self.chat('Đừng bật đèn nhé.')[1]; self.assertEqual(r['tool']['status'],'NO_TOOL'); self.assertEqual(self.state()['commands'],0)
    def test_identity(self):
        r=self.chat('Bạn tên gì?')[1]; self.assertEqual(r['route'],'local_fact'); self.assertEqual(r['tool']['status'],'NO_TOOL'); self.classifier.classify.assert_not_called()
    def test_chat(self):
        self.label='CHAT'
        with patch.object(BienChat,'ask',return_value='MQTT là giao thức truyền tin.'):
            r=self.chat('MQTT là gì?')[1]
        self.assertEqual(r['intent'],'CHAT'); self.assertEqual(r['tool']['status'],'NO_TOOL'); self.assertEqual(self.state()['commands'],0)
    def test_direction_disagreement(self):
        self.assertEqual(self.chat('Tắt đèn đi.')[1]['intent'],'CLARIFY'); self.assertEqual(self.state()['commands'],0)
    def test_defensive_guard(self):
        # Even an injected classifier returning OK + ON cannot bypass text guard.
        for text in ('Đừng bật đèn nhé.','Ngày mai bật đèn nhé.','Bật quạt đi.','Hãy đọc câu bật đèn đi.','Bật đèn rồi tắt đèn.'):
            self.assertEqual(self.chat(text)[1]['tool']['status'],'NO_TOOL')
        self.assertEqual(self.state()['control_requests'],0)
    def test_history_not_action(self):
        r=self.chat('Bạn tên gì?',[{'user':'Bật đèn đi','assistant':'ON'}])[1]
        self.assertEqual(r['tool']['status'],'NO_TOOL'); self.assertEqual(self.state()['commands'],0)
    def test_offline(self):
        self.preview._mock.fault='offline'; r=self.chat('Bật đèn đi.')[1]
        self.assertEqual(r['tool']['status'],'NOT_SENT'); self.assertTrue(r['fault_latched']); self.assertEqual(self.state()['control_requests'],0)
        self.assertEqual(self.chat('Bật đèn đi.')[1]['tool']['status'],'FAULT_LATCHED')
    def test_lost_response(self):
        self.preview._mock.fault='lost_response'; r=self.chat('Bật đèn đi.')[1]
        self.assertEqual(r['tool']['status'],'UNCONFIRMED'); self.assertIsNone(r['tool']['state']); self.assertTrue(r['fault_latched']); self.assertEqual(self.state()['ram_state'],'ON')
        self.assertEqual(self.chat('Bật đèn đi.')[1]['tool']['status'],'FAULT_LATCHED'); self.assertEqual(self.state()['control_requests'],1)
    def test_wrong_state(self):
        self.preview._mock.fault='wrong_state'; self.assertEqual(self.chat('Bật đèn đi.')[1]['tool']['status'],'UNCONFIRMED')
    def test_old_chat_no_tool(self):
        self.assertEqual(self.req('POST','/bien/chat',{'text':'Bật đèn đi.'})[1]['route'],'semantic_control_preview')
        self.assertEqual(self.req('POST','/bien/session-chat',{'text':'Bật đèn đi.','history':[]})[1]['route'],'semantic_control_preview')
        self.assertEqual(self.state()['commands'],0)
    def test_wake_no_tool(self):
        r=self.req('POST','/bien/wake',b'\x00\x10'*(MAX_BYTES//2),{'Content-Type':'application/octet-stream'})
        self.assertTrue(r[1]['wake_detected']); self.assertEqual(self.state()['commands'],0); self.classifier.classify.assert_not_called()
    def test_health(self):
        d=self.req('GET','/bien/health')[1]; self.assertEqual(d['phase'],'9.10D.2'); self.assertEqual(d['mock_phase'],'9.10E.1'); self.assertFalse(d['device_control'])
    def test_auth(self):
        self.assertEqual(self.req('POST',CHAT_PATH,{'text':'Bật đèn đi','history':[]},{'Authorization':'Bearer wrong'})[0],401)
        self.assertEqual(self.req('GET',STATE_PATH,headers={'Authorization':'Bearer wrong'})[0],401); self.assertEqual(self.state()['commands'],0)
    def test_origin_host(self):
        for headers in ({'Origin':'http://example.test'},{'Host':'example.test'}):
            self.assertEqual(self.req('GET',STATE_PATH,headers=headers)[0],403)
    def test_bad_payload(self):
        for d in ({'text':'Bật đèn đi','history':[],'state':'ON'},{'text':'','history':[]},{'text':'x','history':[{'user':'a','assistant':'b'}]*7},'{"text":"Bật đèn đi","text":"x","history":[]}'.encode("utf-8")):
            self.assertEqual(self.req('POST',CHAT_PATH,d)[0],400)
        self.assertEqual(self.state()['commands'],0)
    def test_content_type(self):
        self.assertEqual(self.req('POST',CHAT_PATH,b'{}',{'Content-Type':'text/plain'})[0],415)
    def test_no_real_endpoint(self):
        self.assertEqual(self.req('POST','/api/device/control',{'state':'ON'})[0],404); self.assertEqual(self.state()['commands'],0)
    def test_busy(self):
        with self.preview.lock:
            self.assertEqual(self.chat('Bật đèn đi')[0],409); self.assertEqual(self.req('GET',STATE_PATH)[0],409)
        self.assertEqual(self.state()['commands'],0)
    def test_options(self):
        for p,m in ((CHAT_PATH,'POST'),(STATE_PATH,'GET')):
            self.assertEqual(self.req('OPTIONS',p,headers={'Access-Control-Request-Method':m,'Access-Control-Request-Headers':'authorization,content-type'})[0],204)
            self.assertEqual(self.req('OPTIONS',p,headers={'Access-Control-Request-Method':'DELETE'})[0],405)
    def test_no_store(self): self.assertEqual(self.chat('Bạn tên gì?')[2]['Cache-Control'],'no-store')
    def test_classifier_error(self):
        self.classifier.classify.side_effect=RuntimeError('test'); self.assertEqual(self.chat('Bật đèn đi')[1]['tool']['status'],'NO_TOOL'); self.assertEqual(self.state()['commands'],0)
    def test_no_persistence_new_instance(self):
        self.chat('Bật đèn đi'); other=MockToolPreview(self.preview.factory,lambda a:True,lambda a:'x',lambda a:'x'); self.assertEqual(other.mock_state()[1]['ram_state'],'OFF')

if __name__=='__main__': unittest.main()
