import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import Mock, patch
import numpy as np
from app.web.bien_led_lab_api import LedLabPreview, LabTransport, lab_handler, PROPOSE, COMMIT, CANCEL, ORIGIN, ROOT
from app.web.bien_preview_api import EmptyMemory
from app.llm.bien_semantic_chat import SemanticPreviewChat
from app.llm.bien_intent import Decision
from app.tools.gateway_adapter import SimulatedGateway

RAW = np.full(96000,3000,dtype='<i2').tobytes()

class LabTests(unittest.TestCase):
    def setUp(self):
        self.clock=Mock(return_value=100)
        self.a=Mock(return_value='Trời tối quá, bật đèn giúp tôi.')
        self.b=Mock(return_value='Trời tối quá bật đèn giúp tôi')
        self.classifier=Mock(); self.classifier.classify.return_value=Decision('ON','ON','OK',.1)
        self.reader=Mock(); self.reader.snapshot.return_value={'state':'OFF','state_source':'live_publish','state_age_seconds':.5}
        self.factory=lambda: SemanticPreviewChat(ROOT,EmptyMemory(),classifier=self.classifier)
        self.preview=LedLabPreview(self.factory,lambda a:True,self.b,self.a,self.reader,clock=self.clock)
    def proposal(self):
        code,data=self.preview.propose(RAW); self.assertEqual(code,200); self.assertEqual(data['status'],'PROPOSED'); return data['proposal_id']
    def finish(self,id,**kw): return self.preview.finish({'proposal_id':id},**kw)[1]
    def test_proposal_no_action(self):
        self.proposal(); self.assertEqual(self.preview._lab_transport.calls,[]); self.reader.snapshot.assert_not_called()
    def test_commit_and_replay(self):
        id=self.proposal(); result=self.finish(id); self.assertEqual(result['status'],'STATE_CONFIRMED'); self.assertEqual(result['state'],'ON'); self.assertEqual(self.finish(id)['status'],'NO_PROPOSAL'); self.assertEqual(self.preview._lab_transport.control_requests,1)
    def test_duplicate_target(self):
        self.finish(self.proposal()); self.assertEqual(self.finish(self.proposal())['status'],'ALREADY_IN_STATE'); self.assertEqual(self.preview._lab_transport.commands,1)
    def test_off(self):
        self.finish(self.proposal()); self.a.return_value=self.b.return_value='Tắt đèn giúp tôi'; self.classifier.classify.return_value=Decision('OFF','OFF','OK',.1); self.assertEqual(self.finish(self.proposal())['state'],'OFF')
    def test_mismatch(self):
        self.a.return_value='Tắt đèn giúp tôi'; self.assertEqual(self.preview.propose(RAW)[1]['status'],'VETO'); self.assertEqual(self.preview._lab_transport.calls,[])
    def test_negation(self):
        self.a.return_value=self.b.return_value='Đừng bật đèn nhé'; self.assertEqual(self.preview.propose(RAW)[1]['status'],'VETO')
    def test_schedule(self):
        self.a.return_value=self.b.return_value='Mười phút nữa bật đèn nhé'; self.assertEqual(self.preview.propose(RAW)[1]['status'],'VETO')
    def test_other_device(self):
        self.a.return_value=self.b.return_value='Bật quạt giúp tôi'; self.assertEqual(self.preview.propose(RAW)[1]['status'],'VETO')
    def test_model_disagree(self):
        self.classifier.classify.return_value=Decision('ON','OFF','OK',.1); self.assertEqual(self.preview.propose(RAW)[1]['status'],'VETO')
    def test_silence(self): self.assertEqual(self.preview.propose(bytes(len(RAW)))[1]['status'],'VETO')
    def test_short(self): self.assertEqual(self.preview.propose(b'abc')[0],400)
    def test_expire(self):
        id=self.proposal(); self.clock.return_value=120; self.assertEqual(self.finish(id)['status'],'EXPIRED'); self.assertEqual(self.preview._lab_transport.calls,[])
    def test_cancel(self):
        id=self.proposal(); self.assertEqual(self.finish(id,cancel=True)['status'],'CANCELLED'); self.assertEqual(self.finish(id)['status'],'NO_PROPOSAL')
    def test_replaced(self):
        id=self.proposal(); id2=self.proposal(); self.assertEqual(self.finish(id)['status'],'NO_PROPOSAL'); self.assertEqual(self.finish(id2)['status'],'STATE_CONFIRMED')
    def test_tampering(self):
        id=self.proposal(); self.assertEqual(self.preview.finish({'proposal_id':id,'target':'OFF'})[0],400); self.assertEqual(self.preview._lab_transport.calls,[])
    def test_unknown_id(self): self.proposal(); self.assertEqual(self.finish('x'*32)['status'],'NO_PROPOSAL'); self.assertEqual(self.preview._lab_transport.calls,[])
    def test_lost_response(self):
        self.preview._lab_transport.fault='lost_response'; self.assertEqual(self.finish(self.proposal())['status'],'UNCONFIRMED'); self.assertEqual(self.preview.propose(RAW)[1]['status'],'FAULT_LATCHED'); self.assertEqual(self.preview._lab_transport.control_requests,1)
    def test_offline(self):
        self.preview._lab_transport.fault='offline'; self.assertEqual(self.finish(self.proposal())['status'],'NOT_SENT'); self.assertEqual(self.preview._lab_transport.control_requests,0)
    def test_real_mode_fake_transport_postcheck(self):
        transport=SimulatedGateway(); self.preview=LedLabPreview(self.factory,lambda a:True,self.b,self.a,self.reader,lab_transport=transport,clock=self.clock)
        self.assertEqual(self.finish(self.proposal())['status'],'POSTCHECK_UNCONFIRMED'); self.assertEqual(transport.control_requests,1); self.assertEqual(self.preview.propose(RAW)[1]['status'],'FAULT_LATCHED')
    def test_real_mode_fake_transport_precheck(self):
        transport=SimulatedGateway(); self.reader.snapshot.side_effect=ValueError('stale'); self.preview=LedLabPreview(self.factory,lambda a:True,self.b,self.a,self.reader,lab_transport=transport,clock=self.clock)
        self.assertEqual(self.finish(self.proposal())['status'],'NOT_SENT'); self.assertEqual(transport.calls,[])
    def test_real_mode_fake_transport_success(self):
        transport=SimulatedGateway(); self.reader.snapshot.side_effect=lambda:{'state':transport.state}; self.preview=LedLabPreview(self.factory,lambda a:True,self.b,self.a,self.reader,lab_transport=transport,clock=self.clock)
        self.assertEqual(self.finish(self.proposal())['status'],'STATE_CONFIRMED'); self.assertEqual(transport.control_requests,1)
    def test_normal_chat_is_preview(self):
        self.assertEqual(self.preview.chat('Bật đèn giúp tôi')[1]['route'],'semantic_control_preview'); self.assertEqual(self.preview._lab_transport.calls,[])
    def test_busy_commit_consumes(self):
        id=self.proposal(); self.preview.lock.acquire()
        try: self.assertEqual(self.preview.finish({'proposal_id':id})[0],409)
        finally: self.preview.lock.release()
        self.assertEqual(self.finish(id)['status'],'NO_PROPOSAL')
    def test_transport_denies_other_paths(self):
        t=LabTransport('g'*32)
        with patch('app.web.bien_led_lab_api.http.client.HTTPConnection') as conn:
            for method,path,body in [('POST','/api/device/sync',None),('GET','/api/device/control',None),('POST','/api/device/control',{'state':'TOGGLE'}),('POST','https://example.org',{'state':'ON'})]:
                with self.assertRaises(ValueError): t.request(method,path,body)
            conn.assert_not_called()

    def test_transport_control_exact(self):
        t=LabTransport('g'*32)
        with patch('app.web.bien_led_lab_api.http.client.HTTPConnection') as conn:
            c=conn.return_value; response=c.getresponse.return_value
            response.status=200; response.getheader.return_value='application/json'; response.read.return_value=b'{"result":"state_confirmed"}'
            self.assertEqual(t.request('POST','/api/device/control',{'state':'ON'}),{'result':'state_confirmed'})
            conn.assert_called_once_with('127.0.0.1',8090,timeout=15)
            args,kw=c.request.call_args; self.assertEqual(args,('POST','/api/device/control')); self.assertEqual(json.loads(kw['body']),{'state':'ON'}); self.assertEqual(kw['headers']['Authorization'],'Bearer '+'g'*32)
            c.request.assert_called_once(); c.close.assert_called_once()
    def test_transport_no_retry_http_error(self):
        t=LabTransport('g'*32)
        with patch('app.web.bien_led_lab_api.http.client.HTTPConnection') as conn:
            c=conn.return_value; c.getresponse.return_value.status=504
            with self.assertRaises(ValueError): t.request('POST','/api/device/control',{'state':'ON'})
            c.request.assert_called_once(); c.close.assert_called_once()
    def test_transport_no_retry_redirect(self):
        t=LabTransport('g'*32)
        with patch('app.web.bien_led_lab_api.http.client.HTTPConnection') as conn:
            c=conn.return_value; c.getresponse.return_value.status=302
            with self.assertRaises(ValueError): t.request('GET','/api/mqtt/status')
            c.request.assert_called_once(); c.close.assert_called_once()
    def test_invalid_id(self):
        self.proposal()
        for invalid in ('', 'wrong', '\ud800', '!'*32): self.assertEqual(self.preview.finish({'proposal_id':invalid})[0],400)
        self.assertEqual(self.preview._lab_transport.calls,[])

class HttpTests(unittest.TestCase):
    def setUp(self):
        self.lab=LabTests(); self.lab.setUp(); self.preview=self.lab.preview
        self.server=ThreadingHTTPServer(('127.0.0.1',0),lab_handler(self.preview,'test'))
        self.port=self.server.server_port; self.server.RequestHandlerClass=lab_handler(self.preview,'test',host=f'127.0.0.1:{self.port}')
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True); self.thread.start()
    def tearDown(self): self.server.shutdown(); self.server.server_close(); self.thread.join()
    def call(self,path,body=None,*,method='POST',origin=ORIGIN,token='test',mime='application/json'):
        conn=http.client.HTTPConnection('127.0.0.1',self.port,timeout=5)
        try:
            if type(body) is dict: body=json.dumps(body).encode()
            conn.request(method,path,body=body,headers={'Origin':origin,'Authorization':'Bearer '+token,'Content-Type':mime})
            res=conn.getresponse(); raw=res.read(); return res.status,json.loads(raw) if raw else {}
        finally: conn.close()
    def test_health(self):
        code,data=self.call('/bien/health',method='GET'); self.assertEqual(code,200); self.assertEqual(data['led_lab_mode'],'simulation'); self.assertFalse(data['device_control'])
    def test_propose_commit_replay(self):
        code,p=self.call(PROPOSE,RAW,mime='application/octet-stream'); self.assertEqual(code,200); self.assertEqual(p['status'],'PROPOSED'); self.assertEqual(self.call(COMMIT,{'proposal_id':p['proposal_id']})[1]['status'],'STATE_CONFIRMED'); self.assertEqual(self.call(COMMIT,{'proposal_id':p['proposal_id']})[1]['status'],'NO_PROPOSAL')
    def test_wrong_token(self): self.assertEqual(self.call(PROPOSE,RAW,token='bad',mime='application/octet-stream')[0],401)
    def test_wrong_origin(self): self.assertEqual(self.call(COMMIT,{'proposal_id':'x'},origin='http://example.org')[0],403)
    def test_wrong_mime(self): self.assertEqual(self.call(PROPOSE,RAW)[0],415)
    def test_duplicate_json_key(self): self.assertEqual(self.call(COMMIT,b'{"proposal_id":"a","proposal_id":"b"}')[0],400)
    def test_get_cannot_commit(self): self.assertEqual(self.call(COMMIT,method='GET')[0],404)
    def test_cancel(self):
        _,p=self.call(PROPOSE,RAW,mime='application/octet-stream'); self.assertEqual(self.call(CANCEL,{'proposal_id':p['proposal_id']})[1]['status'],'CANCELLED'); self.assertEqual(self.preview._lab_transport.calls,[])

if __name__=='__main__': unittest.main()
