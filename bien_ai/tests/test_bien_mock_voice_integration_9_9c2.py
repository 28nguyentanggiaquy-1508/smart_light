import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from app.llm.bien_intent import Decision
from app.tools.voice_mock import VoiceMockChat
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'benchmarks'))
from test_bien_voice_tool_9_9c2 import Session, handle_mock_turn, EmptyMemory
sys.path.remove(str(ROOT/"benchmarks"))

class Classifier:
    def __init__(self): self.label='ON'; self.calls=0
    def classify(self, text):
        self.calls += 1
        return Decision(self.label, self.label, 'OK', 0.)

class VoiceMockTests(unittest.TestCase):
    def setUp(self):
        self.now=0.; self.classifier=Classifier()
        self.chat=VoiceMockChat(ROOT, EmptyMemory(), classifier=self.classifier, clock=lambda:self.now)
        self.session=Session(self.chat, lambda:self.now)
        self.session.start()
    def ask(self, text): return self.chat.ask(text)
    def propose(self): return self.ask('Bật đèn đi.')
    def test_pending(self):
        self.propose(); self.assertEqual(self.chat.last_tool_status,'PENDING_SIM_CONFIRM'); self.assertEqual(self.chat.device.calls,0); self.assertEqual(self.classifier.calls,1)
    def test_confirm_on(self):
        self.propose(); self.ask('Xác nhận bật đèn.'); self.assertEqual(self.chat.last_tool_status,'SIM_CONFIRMED'); self.assertEqual(self.chat.device.state,'ON'); self.assertEqual(self.classifier.calls,1)
    def test_confirm_off(self):
        self.propose(); self.ask('xác nhận bật đèn'); self.classifier.label='OFF'; self.ask('Tắt đèn đi'); self.ask('Xác nhận tắt đèn'); self.assertEqual(self.chat.device.state,'OFF'); self.assertEqual(self.chat.device.revision,2)
    def test_wrong_direction(self):
        self.propose(); self.ask('xác nhận tắt đèn'); self.assertEqual(self.chat.last_tool_status,'CANCELLED'); self.assertEqual(self.chat.device.calls,0)
    def test_quoted_confirmation(self):
        self.propose(); self.ask('“xác nhận bật đèn”'); self.assertEqual(self.chat.device.calls,0)
    def test_generic_yes(self):
        self.propose(); self.ask('ừ'); self.assertEqual(self.chat.device.calls,0); self.assertIsNone(self.chat.tool.pending)
    def test_negation(self):
        self.propose(); self.ask('đừng xác nhận bật đèn'); self.assertEqual(self.chat.device.calls,0); self.assertIsNone(self.chat.tool.pending)
    def test_no_action(self):
        self.classifier.label='NO_ACTION'; self.ask('Đừng bật đèn nhé'); self.assertEqual(self.chat.device.calls,0); self.assertIsNone(self.chat.tool.pending)
    def test_no_pending(self):
        self.ask('xác nhận bật đèn'); self.assertEqual(self.chat.last_tool_status,'NO_PENDING'); self.assertEqual(self.chat.device.calls,0)
    def test_duplicate(self):
        self.propose(); self.ask('xác nhận bật đèn'); self.ask('xác nhận bật đèn'); self.assertEqual(self.chat.device.calls,1)
    def test_expiry(self):
        self.propose(); self.now=10; self.ask('xác nhận bật đèn'); self.assertEqual(self.chat.last_tool_status,'CONFIRM_EXPIRED'); self.assertEqual(self.chat.device.calls,0)
    def test_closed(self):
        self.propose(); self.session.close(); self.ask('xác nhận bật đèn'); self.assertEqual(self.chat.device.calls,0)
    def test_restart(self):
        self.propose(); self.session.start(); self.ask('xác nhận bật đèn'); self.assertEqual(self.chat.device.calls,0)
    def test_timeout(self):
        self.propose(); self.now=30; self.ask('xác nhận bật đèn'); self.assertEqual(self.chat.device.calls,0)
    def test_guard(self):
        self.ask('Đừng bật đèn nhé'); self.assertIsNone(self.chat.tool.pending); self.assertEqual(self.chat.device.calls,0)
    def test_fault(self):
        for mode in ['offline','timeout','wrong_id','wrong_state','reject']:
            with self.subTest(mode=mode):
                self.setUp(); self.chat.device.mode=mode; self.propose(); self.ask('xác nhận bật đèn'); self.assertEqual(self.chat.last_tool_status,'SIM_UNCONFIRMED'); self.assertTrue(self.chat.tool.blocked); self.session.start(); self.propose(); self.assertIsNone(self.chat.tool.pending); self.assertEqual(self.chat.device.calls,1)
    def test_state(self):
        self.assertIn('tắt',self.ask('trạng thái đèn giả lập')); self.assertEqual(self.chat.device.calls,0)
    def test_fact(self):
        self.assertEqual(self.ask('Bạn tên gì?'),'Tôi tên là Biển.'); self.assertEqual(self.classifier.calls,0)
    def test_invalid_turn(self):
        self.propose(); self.assertEqual(handle_mock_turn(self.session,None,' '),'RETRY'); self.assertIsNone(self.chat.tool.pending)
    def test_session_end_cancels(self):
        self.propose()
        with patch('test_bien_voice_session_9_9b.spoken_reply'):
            self.assertEqual(handle_mock_turn(self.session,None,'Kết thúc cuộc trò chuyện'),'END')
        self.assertIsNone(self.chat.tool.pending); self.assertEqual(self.chat.device.calls,0)
    def test_touch_does_not_extend_confirmation(self):
        self.propose(); expires=self.chat.tool.pending[2]; self.now=5; self.session.touch(); self.assertEqual(self.chat.tool.pending[2],expires)
