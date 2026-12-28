import json
import unittest
from unittest.mock import patch
from .project_delete_lock import DeleteLock
from . import test_webapp as web_tests


class DeleteGrants(unittest.TestCase):
    def test_default_one_use_project_scoping_change_and_expiry(self):
        project=dict(id='one',name='QA',root='synthetic',scene_count=1);lock=DeleteLock()
        with self.assertRaises(ValueError):lock.consume(project,None)
        grant=lock.change(project,False);lock.consume(project,grant['token'])
        with self.assertRaises(ValueError):lock.consume(project,grant['token'])
        for changed in (dict(project,id='two'),dict(project,name='Renamed')):
            grant=lock.change(project,False)
            with self.assertRaises(ValueError):lock.consume(changed,grant['token'])
        grant=lock.change(project,False)
        with patch('resolve_cut_tool.project_delete_lock.time.time',return_value=grant['expires']+1):
            with self.assertRaises(ValueError):lock.consume(project,grant['token'])
        grant=lock.change(project,False)
        with self.assertRaises(ValueError):DeleteLock().consume(project,grant['token'])


class DeleteHTTP(unittest.TestCase):
    def setUp(self):
        self.f=web_tests.HttpTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.root=self.f.root/'library';self.root.mkdir();self.source=self.root/'S1_2D_2K.mov';self.source.write_bytes(b'original')
        self.drt=self.root/'saved.drt';self.drt.write_bytes(b'preserved DRT')
        self.key=self.f.app.store.add_project('QA',str(self.root),1)['id'];self.base=f'/api/projects/{self.key}'

    def test_explicit_unlock_and_relock_and_registration_only_delete(self):
        f=self.f;self.assertEqual(f.request(self.base+'/delete',{})[0],400)
        self.assertEqual(f.request(self.base+'/delete-lock',dict(locked=False),auth=False)[0],403)
        status,raw,_=f.request(self.base+'/delete-lock',dict(locked=False));self.assertEqual(status,200);token=json.loads(raw)['token']
        self.assertEqual(f.request(self.base+'/delete-lock',dict(locked=True,unlock_token=token))[0],200)
        self.assertEqual(f.request(self.base+'/delete',dict(unlock_token=token))[0],400)
        _,raw,_=f.request(self.base+'/delete-lock',dict(locked=False));token=json.loads(raw)['token']
        self.assertEqual(f.request(self.base+'/delete',dict(unlock_token=token))[0],200)
        self.assertEqual(self.source.read_bytes(),b'original');self.assertEqual(self.drt.read_bytes(),b'preserved DRT')

    def test_queue_or_response_blocks_unlock_and_new_work_consumes_delete_attempt(self):
        store=self.f.app.store;_,raw,_=self.f.request(self.base+'/delete-lock',dict(locked=False));token=json.loads(raw)['token']
        job=store.enqueue(self.key,1,self.source,'local',1)
        self.assertEqual(self.f.request(self.base+'/delete-lock',dict(locked=False))[0],400)
        self.assertEqual(self.f.request(self.base+'/delete',dict(unlock_token=token))[0],400)
        store.update_job(job['id'],'failed',error='synthetic')
        self.assertEqual(self.f.request(self.base+'/delete',dict(unlock_token=token))[0],400)
        chat=self.f.app.chats.open(self.key,1,'claude');store.query("UPDATE scene_chats SET status='thinking' WHERE id=?",(chat['id'],))
        self.assertEqual(self.f.request(self.base+'/delete-lock',dict(locked=False))[0],400)
        self.assertEqual(store.project(self.key)['name'],'QA')
