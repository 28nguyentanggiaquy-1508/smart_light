import json
import unittest
import test_bien_memory
from app.llm.bien_chat import safe_answer, FALLBACK, HISTORY_BYTES

# Use the existing fixture without re-registering the old tests.
class QualityTests(unittest.TestCase):
    setUp = test_bien_memory.Tests.setUp

    def test_identity_and_user_color(self):
        self.store.set('favorite_color','Xanh Navy')
        self.assertIn('chưa được thiết lập',self.chat.ask('Biển thích màu gì?'))
        self.assertEqual(self.chat.ask('Biển ơi, tôi thích màu gì?'),'Bạn thích màu Xanh Navy.')
        self.assertEqual(self.opener.requests,[])

    def test_identity_color_config(self):
        self.chat.identity['favorite_color']='Xanh lá'
        self.store.set('favorite_color','Xanh Navy')
        self.assertIn('Xanh lá',self.chat.ask('Biển thích màu gì?'))

    def test_age(self):
        self.assertIn('không có tuổi sinh học',self.chat.ask('Biển bao nhiêu tuổi?'))

    def test_negation(self):
        self.assertIn('không gửi lệnh',self.chat.ask('Đừng bật đèn nhé.'))
        self.assertEqual(self.opener.requests,[])

    def test_negation_no_substring_match(self):
        self.chat.ask('Tôi nói đừng bật đèn nhé, bạn có hiểu không?')
        self.assertEqual(self.chat.last_route,'llm')

    def test_separate_prompt_and_history(self):
        self.store.set('favorite_color','Xanh Navy')
        for i in range(4): self.chat.ask('Câu hỏi '+str(i))
        self.chat.ask('Hỏi thêm')
        data=json.loads(self.opener.requests[-1].data)
        self.assertIn('Hồ sơ BIỂN AI',data['messages'][0]['content'])
        self.assertIn('Hồ sơ NGƯỜI DÙNG',data['messages'][0]['content'])
        self.assertEqual(data['messages'][1]['content'],'Câu hỏi 0')

    def test_truncated_rejected(self):
        self.assertIsNone(safe_answer({'finish_reason':'length','message':{'content':'Tôi nghĩ'}}))

    def test_reasoning_rejected(self):
        for s in ['Okay, user said "Đừng bật đèn"','<think>Phân tích</think> Được rồi.','First, I need to understand the context.','I should make sure my response']:
            self.assertIsNone(safe_answer({'finish_reason':'stop','message':{'content':s}}))

    def test_english_rejected(self):
        self.assertIsNone(safe_answer({'finish_reason':'stop','message':{'content':'Okay, have a great day!'}}))

    def test_valid_vietnamese(self):
        self.assertEqual(safe_answer({'finish_reason':'stop','message':{'content':'Được rồi.'}}),'Được rồi.')

    def test_budget(self):
        for i in range(8): self.chat.ask('đ'*600)
        self.assertLessEqual(sum(len((q+a).encode('utf-8')) for q,a in self.chat.history),HISTORY_BYTES)

    def test_rejected_not_stored(self):
        class BadResponse:
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def read(self): return b'{"choices":[{"finish_reason":"length","message":{"content":"bad"}}]}'
        self.opener.open=lambda *args,**kwargs:BadResponse()
        self.assertEqual(self.chat.ask('Xin chào'),FALLBACK)
        self.assertEqual(self.chat.last_route,'rejected')
        self.assertFalse(self.chat.history)
        self.assertFalse(self.store.list())
