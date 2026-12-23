import unittest
from pathlib import Path
from app.llm.bien_intent import Decision
from app.tools.voice_auto_mock import AutoMockChat
from app.tools.mock_light import MockLight

ROOT=Path(__file__).resolve().parents[1]
class EmptyMemory:
    def list(self): return {}
class Classifier:
    def __init__(self): self.label='ON'; self.calls=0
    def classify(self, text):
        self.calls+=1
        return Decision(self.label,self.label,'OK',0.)
class AutoMockTests(unittest.TestCase):
    def setUp(self):
        self.now=0.; self.cl=Classifier()
        self.chat=AutoMockChat(ROOT,EmptyMemory(),classifier=self.cl,clock=lambda:self.now)
        self.chat.start_tool()
    def pair(self,a,b):
        self.chat.baseline=a
        return self.chat.ask(b)
    def test_on(self):
        self.pair('Bật đèn đi.','bật đèn đi')
        self.assertEqual(self.chat.last_tool_status,'SIM_CONFIRMED'); self.assertEqual(self.chat.device.state,'ON'); self.assertEqual(self.chat.device.calls,1); self.assertEqual(self.cl.calls,1); self.assertIsNone(self.chat.tool.pending)
    def test_off(self):
        self.pair('Bật đèn đi','Bật đèn đi'); self.cl.label='OFF'; self.pair('Tắt đèn đi','Tắt đèn đi'); self.assertEqual(self.chat.device.revision,2); self.assertEqual(self.chat.device.state,'OFF')
    def test_disagreement(self):
        self.pair('Đừng bật đèn đi','Bật đèn đi'); self.assertEqual(self.chat.last_tool_status,'ASR_DISAGREEMENT'); self.assertEqual(self.chat.device.calls,0)
    def test_no_baseline(self):
        self.chat.ask('Bật đèn đi'); self.assertEqual(self.chat.device.calls,0)
    def test_no_reuse(self):
        self.pair('Bật đèn đi','Bật đèn đi'); self.chat.ask('Bật đèn đi'); self.assertEqual(self.chat.device.calls,1)
    def test_quote(self):
        self.pair('“Bật đèn đi”','Bật đèn đi'); self.assertEqual(self.chat.device.calls,0)
    def test_negation(self):
        self.cl.label='NO_ACTION'; self.pair('Đừng bật đèn nhé','Đừng bật đèn nhé'); self.assertEqual(self.chat.device.calls,0)
    def test_guard(self):
        self.pair('Đừng bật đèn nhé','Đừng bật đèn nhé'); self.assertEqual(self.chat.device.calls,0)
    def test_expired(self):
        self.now=30; self.pair('Bật đèn đi','Bật đèn đi'); self.assertEqual(self.chat.device.calls,0)
    def test_invalid_adapter(self):
        class Other(MockLight): pass
        self.chat.device=Other(); self.chat.tool.device=self.chat.device
        self.pair('Bật đèn đi','Bật đèn đi'); self.assertEqual(self.chat.device.calls,0)
    def test_fault(self):
        for fault in ['offline','timeout','wrong_id','wrong_state','reject']:
            with self.subTest(fault=fault):
                self.setUp(); self.chat.device.mode=fault; self.pair('Bật đèn đi','Bật đèn đi'); self.assertEqual(self.chat.last_tool_status,'SIM_UNCONFIRMED'); self.assertTrue(self.chat.tool.blocked); self.chat.start_tool(); self.pair('Bật đèn đi','Bật đèn đi'); self.assertEqual(self.chat.device.calls,1)
    def test_confirmation_not_needed(self):
        self.pair('Bật đèn đi','Bật đèn đi'); self.pair('Xác nhận bật đèn','Xác nhận bật đèn'); self.assertEqual(self.chat.device.calls,1); self.assertEqual(self.chat.last_tool_status,'NO_PENDING')
