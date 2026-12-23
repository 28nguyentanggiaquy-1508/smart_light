import json
import tempfile
import unittest
from pathlib import Path
from app.memory.bien_memory import MemoryStore
from app.llm.bien_chat import BienChat, URL

class Response:
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self):return json.dumps({'choices':[{'finish_reason':'stop','message':{'content':'Được rồi.'}}]}).encode('utf-8')

class FakeOpener:
    def __init__(self): self.requests=[]
    def open(self,req,timeout):self.requests.append(req);return Response()

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.db=self.root/'data'/'memory.sqlite3'
        self.store=MemoryStore(self.db)
        (self.root/'runtime').mkdir();(self.root/'runtime/llama_api.key').write_text('fake-test-key')
        (self.root/'config').mkdir();(self.root/'config/assistant_profile.json').write_text(json.dumps({'name':'Biển','style':'short'}),encoding='utf-8')
        self.opener=FakeOpener();self.chat=BienChat(self.root,self.store,self.opener)
    def test_empty(self): self.assertEqual(self.store.list(),{})
    def test_persistent(self):
        self.store.set('color','xanh dương');self.assertEqual(MemoryStore(self.db).list(),{'color':'xanh dương'})
    def test_edit(self):
        self.store.set('color','blue');self.store.set('color','green');self.assertEqual(self.store.list(),{'color':'green'})
    def test_delete(self):
        self.store.set('color','blue');self.assertTrue(self.store.delete('color'));self.assertFalse(self.store.delete('color'));self.assertEqual(MemoryStore(self.db).list(),{})
    def test_clear(self):
        self.store.set('color','blue');self.store.clear();self.assertEqual(self.store.list(),{})
    def test_validation(self):
        for key,value in [('bad key','v'),('valid',''),('valid','x'*161),('valid','a\nb')]:
            with self.assertRaises(ValueError):self.store.set(key,value)
        self.assertEqual(self.store.list(),{})
    def test_capacity(self):
        for i in range(8):self.store.set('k'+str(i),'v')
        with self.assertRaises(ValueError):self.store.set('extra','v')
        self.store.set('k0','new');self.assertEqual(len(self.store.list()),8)
    def test_chat_no_auto_write(self):
        self.chat.ask('Remember this');self.assertEqual(self.store.list(),{})
    def test_chat_request_and_memory(self):
        self.store.set('color','blue');self.chat.ask('Color?');req=self.opener.requests[-1];data=json.loads(req.data)
        self.assertEqual(req.full_url,URL);self.assertEqual(req.get_header('Authorization'),'Bearer fake-test-key');self.assertIn('blue',data['messages'][0]['content']);self.assertFalse(data['chat_template_kwargs']['enable_thinking'])
    def test_reset_and_limit(self):
        for i in range(8):self.chat.ask(str(i))
        self.assertEqual(len(self.chat.history),6);self.chat.reset();self.assertEqual(len(self.chat.history),0)
        self.chat.ask('new');self.assertEqual(len(json.loads(self.opener.requests[-1].data)['messages']),2)
    def test_memory_delete_reflected(self):
        self.store.set('color','unique_color');self.chat.ask('Color?');self.store.delete('color');self.chat.reset();self.chat.ask('Color?');self.assertNotIn('unique_color',json.loads(self.opener.requests[-1].data)['messages'][0]['content'])
    def test_no_redirect(self):
        from app.llm.bien_chat import NoRedirect
        self.assertIsNone(NoRedirect().redirect_request(None,None,302,'',{},'https://example.com'))

if __name__=='__main__':unittest.main()
