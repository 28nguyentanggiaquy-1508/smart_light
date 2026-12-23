import unittest
from app.llm.bien_intent import Decision
from app.tools.mock_light import MockLight, PreviewToolSession

class FakeClassifier:
    label = 'ON'
    status = 'OK'
    raw = 'ON'
    def classify(self, text):
        return Decision(self.label, self.raw, self.status, 0.0)

class ToolTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.c = FakeClassifier()
        self.d = MockLight()
        self.s = PreviewToolSession(self.c, self.d, lambda: self.now)
        self.s.start()
    def propose(self):
        return self.s.propose('Bật đèn đi.')
    def test_pending_no_call(self):
        self.assertEqual(self.propose().status, 'PENDING_SIM_CONFIRM'); self.assertEqual(self.d.calls, 0)
    def test_on(self):
        self.propose(); r=self.s.confirm('/confirm'); self.assertEqual((r.status,r.state,r.revision),('SIM_CONFIRMED','ON',1))
    def test_off(self):
        self.propose(); self.s.confirm('/confirm'); self.c.label=self.c.raw='OFF'
        self.s.propose('Tắt đèn đi.'); self.assertEqual(self.s.confirm('/confirm').state,'OFF')
    def test_idempotent(self):
        self.propose(); self.s.confirm('/confirm'); self.propose(); r=self.s.confirm('/confirm'); self.assertEqual(r.revision,1)
    def test_duplicate(self):
        self.propose(); self.s.confirm('/confirm'); self.assertEqual(self.s.confirm('/confirm').status,'NO_PENDING'); self.assertEqual(self.d.calls,1)
    def test_cancel(self):
        self.propose(); self.assertEqual(self.s.confirm('/cancel').status,'CANCELLED'); self.assertEqual(self.d.calls,0)
    def test_expired_confirmation(self):
        self.propose(); self.now=10; self.assertEqual(self.s.confirm('/confirm').status,'CONFIRM_EXPIRED'); self.assertEqual(self.d.calls,0)
    def test_session_timeout(self):
        self.now=30; self.assertEqual(self.propose().status,'SESSION_CLOSED'); self.assertEqual(self.d.calls,0)
    def test_closed(self):
        self.propose(); self.s.close(); self.assertEqual(self.s.confirm('/confirm').status,'SESSION_CLOSED'); self.assertEqual(self.d.calls,0)
    def test_new_turn_cancels(self):
        self.propose(); self.c.label=self.c.raw='CHAT'; self.s.propose('MQTT là gì?'); self.assertEqual(self.s.confirm('/confirm').status,'NO_PENDING')
    def test_negation_veto(self):
        self.assertEqual(self.s.propose('Đừng bật đèn nhé.').status,'CLARIFY'); self.assertEqual(self.d.calls,0)
    def test_disagreement(self):
        self.c.raw='OFF'; self.assertEqual(self.propose().status,'CLARIFY')
    def test_no_action(self):
        self.c.label=self.c.raw='NO_ACTION'; self.assertEqual(self.s.propose('Đừng bật đèn nhé').status,'NO_ACTION'); self.assertEqual(self.d.calls,0)
    def test_schedule_veto(self):
        self.assertEqual(self.s.propose('Mười phút nữa bật đèn.').status,'CLARIFY')
    def test_faults(self):
        for mode in ('offline','timeout','reject','wrong_id','wrong_state'):
            with self.subTest(mode=mode):
                self.setUp(); self.d.mode=mode; self.propose(); r=self.s.confirm('/confirm')
                self.assertEqual(r.status,'SIM_UNCONFIRMED'); self.assertIsNone(r.state)
                self.s.start(); self.assertEqual(self.propose().status,'SIM_FAULT_LATCHED'); self.assertEqual(self.d.calls,1)
    def test_lost_ack_can_change_state(self):
        self.d.mode='timeout'; self.propose(); self.assertEqual(self.s.confirm('/confirm').status,'SIM_UNCONFIRMED'); self.assertEqual(self.d.state,'ON')
    def test_new_session_cancels(self):
        self.propose(); self.s.start(); self.assertEqual(self.s.confirm('/confirm').status,'NO_PENDING')

if __name__ == '__main__': unittest.main()
