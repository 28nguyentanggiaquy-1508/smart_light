import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import Mock, patch
from app.web.bien_readonly_device_api import ReadOnlyGateway, ReadOnlyPreview, readonly_handler, is_read_question, ORIGIN, ROOT
from app.web.bien_preview_api import EmptyMemory
from app.llm.bien_semantic_chat import SemanticPreviewChat
from app.llm.bien_intent import Decision

HEALTH = {'status':'ok','phase':'4B','control_enabled':True}
STATE = {'broker_connected':True,'subscriptions_ready':True,'device_online':True,
         'state':'OFF','state_source':'live_publish','state_age_seconds':0.5}
class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.reader = ReadOnlyGateway('g'*32)
    def snapshot(self, changes=None):
        with patch.object(self.reader,'_get',side_effect=[HEALTH,{**STATE,**(changes or {})}]) as get:
            result = self.reader.snapshot()
            self.assertEqual([c.args[0] for c in get.call_args_list], ['/api/health','/api/device/state'])
            return result
    def test_off(self): self.assertEqual(self.snapshot()['state'],'OFF')
    def test_on(self): self.assertEqual(self.snapshot({'state':'ON','state_source':'sync_response'})['state'],'ON')
    def test_bad_health(self):
        with patch.object(self.reader,'_get',return_value={'phase':'other'}) as get:
            with self.assertRaises(ValueError): self.reader.snapshot()
            self.assertEqual(get.call_count,1)
    def test_bad_snapshot(self):
        for changes in ({'broker_connected':False},{'subscriptions_ready':1},{'device_online':False},{'state':'UNKNOWN'}, {'state_source':'retained'}, {'state_age_seconds':13}, {'state_age_seconds':-1}, {'state_age_seconds':True}, {'state_age_seconds':float('nan')}, {'state_age_seconds':float('inf')}, {'state_age_seconds':None}):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError): self.snapshot(changes)
    def test_control_and_sync_forbidden(self):
        with patch('app.web.bien_readonly_device_api.http.client.HTTPConnection') as c:
            for path in ('/api/device/control','/api/device/sync','http://example.org','/api/device/state?x=1'):
                with self.assertRaises(ValueError): self.reader._get(path)
            c.assert_not_called()
    def test_fixed_get_transport(self):
        with patch('app.web.bien_readonly_device_api.http.client.HTTPConnection') as c:
            conn=c.return_value; res=conn.getresponse.return_value
            res.status=200; res.getheader.return_value='application/json'; res.read.return_value=json.dumps(STATE).encode()
            self.reader._get('/api/device/state')
            c.assert_called_once_with('127.0.0.1',8090,timeout=2)
            self.assertEqual(conn.request.call_args.args,('GET','/api/device/state'))
            self.assertEqual(conn.request.call_args.kwargs['headers']['Authorization'],'Bearer '+'g'*32)
            conn.close.assert_called_once()
    def test_no_token_on_health(self):
        with patch('app.web.bien_readonly_device_api.http.client.HTTPConnection') as c:
            conn=c.return_value; res=conn.getresponse.return_value
            res.status=200; res.getheader.return_value='application/json'; res.read.return_value=json.dumps(HEALTH).encode()
            self.reader._get('/api/health')
            self.assertNotIn('Authorization',conn.request.call_args.kwargs['headers'])
    def test_no_redirect_or_retry(self):
        with patch('app.web.bien_readonly_device_api.http.client.HTTPConnection') as c:
            conn=c.return_value; conn.getresponse.return_value.status=302
            with self.assertRaises(ValueError): self.reader._get('/api/device/state')
            conn.request.assert_called_once(); conn.close.assert_called_once()
    def test_malformed_and_oversize(self):
        with patch('app.web.bien_readonly_device_api.http.client.HTTPConnection') as c:
            res=c.return_value.getresponse.return_value; res.status=200; res.getheader.return_value='application/json'
            for raw in (b'[]',b'{}xxx',b'{"state":"ON","state":"OFF"}',b'x'*16385):
                res.read.return_value=raw
                with self.assertRaises(ValueError): self.reader._get('/api/device/state')
    def test_token_validation(self):
        for token in ('short','x'*32+'\n','x'*32+'é'):
            with self.assertRaises(ValueError): ReadOnlyGateway(token)
    def test_exact_questions(self):
        self.assertTrue(is_read_question('  ĐÈN THẬT đang bật hay tắt? '))
        for text in ('Bật đèn thật','Đừng bật đèn thật','Đèn thật đang bật hay tắt rồi bật đèn','Hãy đọc câu đèn thật đang bật không'):
            self.assertFalse(is_read_question(text))

class ApiTests(unittest.TestCase):
    def setUp(self):
        self.reader=Mock(); self.reader.snapshot.return_value={'state':'OFF','state_source':'live_publish','state_age_seconds':0.5}
        classifier=Mock(); classifier.classify.return_value=Decision('ON','ON','OK',0.1)
        self.preview=ReadOnlyPreview(lambda:SemanticPreviewChat(ROOT,EmptyMemory(),classifier=classifier),lambda a:True,lambda a:'x',lambda a:'x',self.reader)
        self.server=ThreadingHTTPServer(('127.0.0.1',0),readonly_handler(self.preview,'test'))
        self.port=self.server.server_port
        self.server.RequestHandlerClass=readonly_handler(self.preview,'test',host=f'127.0.0.1:{self.port}')
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True); self.thread.start()
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
    def req(self,method,path,data=None,headers=None):
        h={'Origin':ORIGIN,'Authorization':'Bearer test','Content-Type':'application/json'}; h.update(headers or {})
        conn=http.client.HTTPConnection('127.0.0.1',self.port,timeout=4)
        try:
            conn.request(method,path,body=json.dumps(data,ensure_ascii=False).encode() if data is not None else None,headers=h)
            r=conn.getresponse(); raw=r.read(); return r.status,json.loads(raw) if raw else None,dict(r.getheaders())
        finally: conn.close()
    def test_health(self):
        d=self.req('GET','/bien/health')[1]; self.assertTrue(d['device_read_only']); self.assertFalse(d['device_control']); self.assertTrue(d['mock_tools']); self.reader.snapshot.assert_not_called()
    def test_read(self):
        code,d,h=self.req('GET','/bien/device-state'); self.assertEqual(code,200); self.assertEqual(d['state'],'OFF'); self.assertEqual(d['status'],'READ_CONFIRMED'); self.assertEqual(h['Cache-Control'],'no-store'); self.assertFalse(d['device_control']); self.reader.snapshot.assert_called_once()
    def test_unknown_after_success(self):
        self.req('GET','/bien/device-state'); self.reader.snapshot.side_effect=TimeoutError('private detail'); d=self.req('GET','/bien/device-state')[1]; self.assertEqual(d['status'],'UNKNOWN'); self.assertIsNone(d['state']); self.assertNotIn('private detail',json.dumps(d))
    def test_text_read(self):
        d=self.req('POST','/bien/chat',{'text':'Đèn thật đang bật hay tắt?'})[1]; self.assertEqual(d['route'],'device_read_only'); self.assertIn('tắt',d['reply']); self.reader.snapshot.assert_called_once()
    def test_session_read(self):
        d=self.req('POST','/bien/session-chat',{'text':'Trạng thái đèn thật','history':[]})[1]; self.assertEqual(d['route'],'device_read_only'); self.reader.snapshot.assert_called_once()
    def test_mock_isolation(self):
        d=self.req('POST','/bien/mock-chat',{'text':'Trạng thái đèn thật','history':[]})[1]; self.assertEqual(d['tool']['status'],'NO_TOOL'); self.reader.snapshot.assert_not_called()
        d=self.req('POST','/bien/mock-chat',{'text':'Bật đèn đi','history':[]})[1]; self.assertEqual(d['tool']['state'],'ON'); self.reader.snapshot.assert_not_called()
    def test_control_preview_only(self):
        d=self.req('POST','/bien/chat',{'text':'Bật đèn đi'})[1]; self.assertEqual(d['route'],'semantic_control_preview'); self.reader.snapshot.assert_not_called()
    def test_auth_origin(self):
        for h,expected in (({'Authorization':'Bearer bad'},401),({'Origin':'http://example.test'},403),({'Host':'example.test'},403)):
            self.assertEqual(self.req('GET','/bien/device-state',headers=h)[0],expected)
        self.reader.snapshot.assert_not_called()
    def test_busy(self):
        with self.preview.lock: self.assertEqual(self.req('GET','/bien/device-state')[0],409)
        self.reader.snapshot.assert_not_called()
    def test_no_post_or_control(self):
        for p in ('/bien/device-state','/api/device/control','/api/device/sync'):
            self.assertEqual(self.req('POST',p,{'state':'ON'})[0],404)
        self.reader.snapshot.assert_not_called()
    def test_options(self):
        self.assertEqual(self.req('OPTIONS','/bien/device-state',headers={'Access-Control-Request-Method':'GET','Access-Control-Request-Headers':'authorization'})[0],204)
        self.assertEqual(self.req('OPTIONS','/bien/device-state',headers={'Access-Control-Request-Method':'POST'})[0],405)
        self.reader.snapshot.assert_not_called()

if __name__ == '__main__': unittest.main()
