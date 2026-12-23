import json
import unittest
from app.llm.bien_intent import BienIntent, parse_result, guard

def response(label='ON', finish='stop'):
    return {'choices':[{'finish_reason':finish,'message':{'content':json.dumps({'intent':label})}}]}

class IntentTests(unittest.TestCase):
    def test_valid_labels(self):
        for label in ['ON','OFF','NO_ACTION','CHAT','CLARIFY']:
            with self.subTest(label=label): self.assertEqual(parse_result(response(label)),label)
    def test_unknown(self):
        with self.assertRaises(ValueError): parse_result(response('TOGGLE'))
    def test_truncated(self):
        with self.assertRaises(ValueError): parse_result(response(finish='length'))
    def test_extra_key(self):
        r=response(); r['choices'][0]['message']['content']='{"intent":"ON","tool":"send"}'
        with self.assertRaises(ValueError): parse_result(r)
    def test_duplicate_key(self):
        r=response(); r['choices'][0]['message']['content']='{"intent":"ON","intent":"OFF"}'
        with self.assertRaises(ValueError): parse_result(r)
    def test_bad_json(self):
        r=response(); r['choices'][0]['message']['content']='```json\n{"intent":"ON"}\n```'
        with self.assertRaises(ValueError): parse_result(r)
    def test_negation_veto(self):
        self.assertEqual(guard('Đừng có bật đèn nha','ON'),('CLARIFY','GUARD_VETO'))
    def test_question_veto(self):
        self.assertEqual(guard('Bật đèn có tốn điện không?','ON')[0],'CLARIFY')
    def test_quote_veto(self):
        self.assertEqual(guard('Hãy đọc câu “tắt đèn đi”.','OFF')[0],'CLARIFY')
    def test_target_veto(self):
        self.assertEqual(guard('Bật quạt đi','ON')[0],'CLARIFY')
    def test_valid_preview(self):
        self.assertEqual(BienIntent('.',lambda p:response()).classify('Bật đèn đi').intent,'ON')
    def test_no_action(self):
        self.assertEqual(BienIntent('.',lambda p:response('NO_ACTION')).classify('Đừng bật đèn').intent,'NO_ACTION')
    def test_fail_closed(self):
        def fail(payload): raise OSError('mock')
        d=BienIntent('.',fail).classify('Bật đèn đi'); self.assertEqual((d.intent,d.status),('CLARIFY','MODEL_ERROR'))
    def test_invalid_no_request(self):
        def fail(payload): self.fail('must not call transport')
        self.assertEqual(BienIntent('.',fail).classify(' ').status,'INVALID_INPUT')
    def test_payload_is_stateless(self):
        seen=[]
        e=BienIntent('.',lambda p:(seen.append(p),response('CHAT'))[1]);e.classify('MQTT là gì?');e.classify('Con gà có mấy chân?')
        self.assertEqual(len(seen[1]['messages']),2);self.assertNotIn('MQTT',seen[1]['messages'][1]['content'])

if __name__=='__main__': unittest.main()
