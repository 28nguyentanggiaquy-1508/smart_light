import tempfile
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from app.llm.bien_chat import BienChat
from app.llm.bien_intent import Decision
from app.llm.bien_semantic_chat import SemanticPreviewChat


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root/'config').mkdir()
        (root/'config/assistant_profile.json').write_text(json.dumps({'name':'Biển','style':'Tiếng Việt'},ensure_ascii=False),encoding='utf8')
        self.classifier = Mock()
        self.store = Mock()
        self.store.list.return_value = {}
        self.chat = SemanticPreviewChat(root,self.store,classifier=self.classifier)
    def decision(self,label,status='OK',raw=None):
        self.classifier.classify.return_value=Decision(label,raw if raw is not None else label,status,0.4)
    def test_on(self):
        self.decision('ON')
        self.assertIn('chưa gửi lệnh',self.chat.ask('Bật đèn đi'))
        self.assertEqual(self.chat.last_route,'semantic_control_preview')
    def test_off(self):
        self.decision('OFF')
        self.assertIn('tắt đèn',self.chat.ask('Đèn sáng quá, làm ơn tắt đi'))
    def test_veto_legacy(self):
        self.decision('CLARIFY','DIRECTION_DISAGREEMENT','OFF')
        self.assertIn('nói lại',self.chat.ask('Bật đèn đi'))
    def test_negation(self):
        self.decision('NO_ACTION','NO_ACTION_GUARD','ON')
        self.assertIn('không gửi lệnh',self.chat.ask('Đừng có bật đèn nha'))
    def test_failed_model(self):
        self.decision('CLARIFY','MODEL_ERROR')
        with patch.object(BienChat,'ask',side_effect=AssertionError('no fallback')):
            self.assertIn('nói lại',self.chat.ask('Bật đèn đi'))
    def test_exception(self):
        self.classifier.classify.side_effect=OSError()
        self.assertIn('nói lại',self.chat.ask('Bật đèn đi'))
    def test_invalid_label(self):
        self.decision('UNKNOWN')
        self.assertIn('nói lại',self.chat.ask('Bật đèn đi'))
    def test_action_not_agreed(self):
        self.decision('ON','OK','OFF')
        self.assertIn('nói lại',self.chat.ask('Bật đèn đi'))
    def test_action_bad_status(self):
        self.decision('OFF','TARGET_VETO')
        self.assertIn('nói lại',self.chat.ask('Tắt đèn đi'))
    def test_chat(self):
        self.decision('CHAT')
        with patch.object(BienChat,'ask',return_value='MQTT là giao thức nhắn tin.') as base:
            self.assertIn('MQTT',self.chat.ask('MQTT là gì?'))
            base.assert_called_once_with('MQTT là gì?')
        self.assertEqual(self.chat.last_intent,'CHAT')
    def test_chat_no_legacy_control(self):
        self.decision('CHAT')
        with patch.object(BienChat,'ask',side_effect=AssertionError('legacy bypass')):
            self.assertIn('nói lại',self.chat.ask('Bật đèn đi'))
    def test_local_fact(self):
        self.assertEqual(self.chat.ask('Bạn tên gì?'),'Tôi tên là Biển.')
        self.classifier.classify.assert_not_called()
    def test_recall_and_reset(self):
        self.decision('OFF')
        q='Tôi chuẩn bị đi ngủ, tắt hết đèn giúp tôi.'
        self.chat.ask(q)
        self.assertIn(q,self.chat.ask('Tôi vừa yêu cầu bạn làm gì?'))
        self.assertEqual(self.classifier.classify.call_count,1)
        self.chat.reset()
        self.assertIsNone(self.chat.last_intent)
        self.assertIn('chưa có',self.chat.ask('Tôi vừa yêu cầu bạn làm gì?'))
    def test_no_memory_writes(self):
        self.decision('ON')
        self.chat.ask('Bật đèn đi')
        self.assertTrue(all(c[0]=='list' for c in self.store.mock_calls))
    def test_empty(self):
        with self.assertRaises(ValueError): self.chat.ask(' ')
        self.classifier.classify.assert_not_called()

if __name__=='__main__': unittest.main()
