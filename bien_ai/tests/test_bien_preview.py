import unittest
import test_bien_memory
from app.llm.bien_chat import preview_intent

class PreviewTests(unittest.TestCase):
    setUp = test_bien_memory.Tests.setUp

    def test_positive(self):
        for q in ['Trời tối quá, bật đèn giúp tôi.', 'Biển ơi, bật đèn lên nhé!', 'Mở đèn cho tôi', 'Phòng tối quá bật đèn lên giúp tôi']:
            self.assertEqual(preview_intent(q), 'ON')
            self.assertIn('Bạn muốn bật đèn.', self.chat.ask(q))
            self.assertEqual(self.chat.last_route, 'local_control_preview')
        self.assertFalse(self.opener.requests)

    def test_off(self):
        for q in ['Tắt đèn đi.', 'Biển ơi, tắt đèn giúp tôi']:
            self.assertEqual(preview_intent(q), 'OFF')
            self.assertIn('Bạn muốn tắt đèn.', self.chat.ask(q))
        self.assertFalse(self.opener.requests)

    def test_negative(self):
        for q in ['Đừng bật đèn nhé.', 'Đừng tắt đèn', 'Không được bật đèn', 'Không tắt đèn nhé']:
            self.assertEqual(preview_intent(q), 'NO_ACTION')
            self.assertIn('không gửi lệnh', self.chat.ask(q))
        self.assertFalse(self.opener.requests)

    def test_not_substring(self):
        for q in ['Tôi không muốn bật đèn', 'Nếu trời tối thì bật đèn', 'Bật đèn hay tắt đèn?', 'Tôi nói bật đèn nhé, bạn có hiểu không?', 'Bật đèn rồi tắt đèn', 'Đèn đang bật phải không?', 'Đừng bật đèn, hãy tắt đèn']:
            self.assertIsNone(preview_intent(q))

    def test_recall_uses_user(self):
        self.chat._remember_turn('Trời tối quá, bật đèn giúp tôi.', 'Được, tôi sẽ không gửi lệnh bật đèn.')
        self.assertEqual(self.chat.ask('Tôi vừa yêu cầu bạn làm gì?'), 'Bạn vừa nói: “Trời tối quá, bật đèn giúp tôi.”')
        self.assertEqual(self.chat.last_route, 'local_context')
        self.assertFalse(self.opener.requests)

    def test_device(self):
        self.chat.ask('Đừng bật đèn nhé.')
        self.assertEqual(self.chat.ask('Tôi đang nói đến thiết bị nào?'), 'Bạn đang nói đến đèn.')

    def test_reset(self):
        self.chat.ask('Bật đèn')
        self.chat.reset()
        self.assertIn('chưa có', self.chat.ask('Tôi vừa yêu cầu bạn làm gì?'))

    def test_no_device_or_memory_writes(self):
        self.chat.ask('Bật đèn')
        self.chat.ask('Tắt đèn')
        self.assertEqual(self.store.list(), {})
        self.assertFalse(self.opener.requests)
