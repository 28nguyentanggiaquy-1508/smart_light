import unittest
from pathlib import Path
from app.llm.bien_intent import Decision
from app.tools.gateway_adapter import SimulatedGateway
from app.tools.voice_gateway import VoiceGatewayChat

ROOT = Path(__file__).resolve().parents[1]
class EmptyMemory:
    def list(self): return {}
class Classifier:
    label = 'ON'
    def classify(self, text): return Decision(self.label,self.label,'OK',0.)
class Transport(SimulatedGateway):
    def request(self, method,path,body=None):
        if path == '/api/device/state':
            return {'state': self.state}
        return super().request(method,path,body)

def verify(data,target):
    if data['state'] != target: raise ValueError('mismatch')

class Tests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.t = Transport()
        self.cl = Classifier()
        self.c = VoiceGatewayChat(ROOT, EmptyMemory(), self.t, verify, classifier=self.cl, clock=lambda:self.now)
    def arm(self): self.c.arm(30)
    def pair(self,a='Bật đèn đi',b='Bật đèn đi'): return self.c.ask_pair(a,b)
    def test_unarmed(self):
        self.pair(); self.assertEqual(self.t.control_requests,0)
    def test_on(self):
        self.arm(); self.pair(); self.assertEqual(self.c.last_result.status,'STATE_CONFIRMED'); self.assertEqual(self.t.state,'ON')
    def test_off(self):
        self.t.state='ON'; self.cl.label='OFF'; self.arm(); self.pair('Tắt đèn đi','Tắt đèn đi'); self.assertEqual(self.t.state,'OFF')
    def test_one_action(self):
        self.arm(); self.pair(); self.pair(); self.assertEqual(self.t.control_requests,1)
    def test_already(self):
        self.t.state='ON'; self.arm(); self.pair(); self.assertEqual(self.c.last_result.status,'ALREADY_IN_STATE'); self.assertEqual(self.t.commands,0)
    def test_disagreement(self):
        self.arm(); self.pair('Đừng bật đèn đi'); self.assertEqual(self.t.control_requests,0)
    def test_quote(self):
        self.arm(); self.pair('“Bật đèn đi”'); self.assertEqual(self.t.control_requests,0)
    def test_negation(self):
        self.arm(); self.cl.label='NO_ACTION'; self.pair('Đừng bật đèn nhé','Đừng bật đèn nhé'); self.assertEqual(self.t.control_requests,0)
    def test_no_reuse(self):
        self.arm(); self.pair('Bật quạt đi'); self.c.ask('Bật đèn đi'); self.assertEqual(self.t.control_requests,0)
    def test_expired(self):
        self.arm(); self.now=30; self.pair(); self.assertEqual(self.t.control_requests,0)
    def test_classifier_expiry(self):
        self.arm(); old=self.cl.classify
        def late(text): self.now=31; return old(text)
        self.cl.classify=late; self.pair(); self.assertEqual(self.t.control_requests,0)
    def test_expiry_before_control(self):
        self.arm(); old=self.t.request
        def late(method,path,body=None):
            r=old(method,path,body)
            if path=='/api/mqtt/status': self.now=31
            return r
        self.t.request=late; self.pair(); self.assertEqual(self.t.control_requests,0); self.assertTrue(self.c.fault)
    def test_lost_response(self):
        self.t.fault='lost_response'; self.arm(); self.pair(); self.assertEqual(self.c.last_result.status,'UNCONFIRMED'); self.assertTrue(self.c.fault); self.c.reset()
        with self.assertRaises(RuntimeError): self.arm()
        self.assertEqual(self.t.control_requests,1)
    def test_postcheck(self):
        self.c.verify_snapshot=lambda *_: (_ for _ in ()).throw(ValueError())
        self.arm(); self.pair(); self.assertEqual(self.c.last_result.status,'POSTCHECK_UNCONFIRMED'); self.assertTrue(self.c.fault)
    def test_reset_disarms(self):
        self.arm(); self.c.reset(); self.pair(); self.assertEqual(self.t.control_requests,0)
