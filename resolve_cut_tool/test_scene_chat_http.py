import json
import time
import uuid
import unittest
from pathlib import Path
from . import test_webapp as web_tests


class ChatHTTP(unittest.TestCase):
    def setUp(self):
        self.fixture=web_tests.HttpTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.media=self.fixture.root/'media';self.media.mkdir();self.source=self.media/'S1_2D_2K.mov';self.source.write_bytes(b'fixture')
        self.key=self.fixture.app.store.add_project('Chat',str(self.media),1)['id'];self.calls=[]
        def reply(engine,sid,prompt,work,cancel):
            self.calls.append((engine,sid));return sid or str(uuid.uuid4()),dict(text='기억한 응답 <script>data only</script>',action=None)
        self.fixture.app.chats.reply=reply

    def request(self,path,body=None,**kwargs):
        status,raw,_=self.fixture.request(path,body,**kwargs);return status,json.loads(raw)

    def test_chat_endpoints_require_owner_token_and_reopen_exact_scene_session(self):
        path=f'/api/projects/{self.key}/scenes/1/chat'
        self.assertEqual(self.request(path,dict(engine='claude'),auth=False)[0],403)
        status,chat=self.request(path,dict(engine='claude'));self.assertEqual(status,200);self.assertEqual(self.calls,[])
        cid=chat['id'];self.assertEqual(self.request('/api/chats/'+cid,auth=False)[0],403)
        status,reply=self.request('/api/chats/'+cid+'/send',dict(text='기억해줘'));self.assertEqual(status,202)
        for _ in range(100):
            _,state=self.request('/api/chats/'+cid)
            if state['status']=='idle':break
            time.sleep(.01)
        self.assertEqual(state['status'],'idle');self.assertIn('<script>',state['messages'][-1]['text'])
        self.assertTrue(state['provider_session']);self.assertEqual(self.request(path,dict(engine='claude'))[1]['id'],cid)
        self.assertNotEqual(self.request(path,dict(engine='codex'))[1]['id'],cid)
        self.assertEqual(self.request('/api/chats/'+cid+'/execute',dict(message_id=state['messages'][-1]['id']))[0],400)
        self.assertEqual(self.fixture.app.store.jobs(),[])

    def test_chat_asset_uses_text_nodes_and_opens_inside_app_with_host_guard(self):
        status,raw,_=self.fixture.request('/chat.js',auth=False);self.assertEqual(status,200)
        self.assertIn(b'showModal()',raw);self.assertNotIn(b'innerHTML',raw)
        self.assertEqual(self.fixture.request('/chat.js',auth=False,headers={'Host':'foreign.invalid'})[0],403)
