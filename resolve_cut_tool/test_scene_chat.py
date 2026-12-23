import json
import math
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from .scene_chat import Chats,authorized_job,valid_action
from .web_catalog import Store,scan,stamp
from .web_start_lock import StartLock
from .web_jobs import run_worker
from .chat_grading import apply_adjustment


def proposal(kind='run'):
    return dict(kind=kind,cuts=[],node=5 if kind=='adjust' else 0,slope=[1.05]*3,offset=[0]*3,power=[1]*3,saturation=1,level=1,recovery_method='balanced') if kind=='adjust' else dict(kind='run',cuts=[],node=0,slope=[1]*3,offset=[0]*3,power=[1]*3,saturation=1,level=1,recovery_method='balanced')


class SceneChats(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        config=patch.dict('os.environ',{'RESOLVE_CUT_CONFIG':str(self.root/'settings.json')});config.start();self.addCleanup(config.stop)
        self.media=self.root/'media';self.media.mkdir();self.source=self.media/'S83a_2D_2K.mov';self.source.write_bytes(b'fixture')
        self.store=Store(self.root/'state');self.key=self.store.add_project('Chat QA',str(self.media))['id']
        self.app=SimpleNamespace(store=self.store,lock=threading.RLock(),cache={},start_lock=StartLock())
        def catalog(key,**_):return self.app.start_lock.decorate(self.store,scan(self.store,key))
        self.app.catalog=catalog
        self.app.scene_for_start=lambda key,scene:(catalog(key),next(r for r in catalog(key)['scenes'] if r['number']==scene))
        self.action=None;self.calls=[]
        def reply(engine,sid,prompt,work,cancel):
            self.calls.append((engine,sid,prompt));return sid or str(uuid.uuid4()),dict(text='응답',action=self.action)
        self.chats=Chats(self.app,reply)

    def wait(self):
        end=time.monotonic()+3
        while self.chats.busy() and time.monotonic()<end:time.sleep(.005)
        self.assertFalse(self.chats.busy())

    def chat(self,engine='claude'):return self.chats.open(self.key,'83a',engine)['id']
    def send(self,cid,text='질문'):
        self.chats.send(cid,text,{});self.wait();return self.chats.view(cid)

    def test_open_has_no_agent_or_job_and_native_session_is_reused_after_reopen(self):
        cid=self.chat();self.assertEqual(self.calls,[]);self.assertEqual(self.store.jobs(),[])
        first=self.send(cid);sid=first['provider_session'];self.send(cid,'이어서 질문')
        self.assertIsNone(self.calls[0][1]);self.assertEqual(self.calls[1][1],sid)
        reopened=Chats(self.app,Mock());state=reopened.open(self.key,'83a','claude')
        self.assertEqual(state['id'],cid);self.assertEqual(state['provider_session'],sid);self.assertEqual(len(state['messages']),4)
        self.assertNotEqual(self.chat('codex'),cid)

    def test_reviewed_proposal_is_one_use_bound_to_job_and_worker_skips_one_shot_agent(self):
        self.action=proposal();cid=self.chat();state=self.send(cid,'시작해줘');mid=state['messages'][-1]['id']
        self.assertEqual(self.store.jobs(),[])
        job=self.chats.execute(cid,mid,None);self.assertEqual(self.chats.execute(cid,mid,None)['id'],job['id'])
        self.assertEqual(len(self.store.jobs()),1);self.assertEqual(authorized_job(self.store,job)['action'],self.action)
        changed=dict(job,details=dict(job['details'],recovery_method='current'))
        with self.assertRaises(ValueError):authorized_job(self.store,changed)
        self.store.claim();drt=self.root/'result.drt';drt.write_bytes(b'fixture');agent=Mock(side_effect=AssertionError('one-shot agent must not run'))
        grade=Mock(return_value=(self.root,dict(status='complete',project_id='qa',project='QA',timeline_drt=str(drt),clips=[])))
        self.assertEqual(run_worker(job['id'],self.store.directory,agent=agent,grade=grade),0);agent.assert_not_called();grade.assert_called_once()

    def test_changed_source_and_root_cannot_reuse_proposal_or_conversation(self):
        self.action=proposal();cid=self.chat();mid=self.send(cid)['messages'][-1]['id'];self.source.write_bytes(b'changed source')
        with self.assertRaises(ValueError):self.chats.execute(cid,mid,None)
        self.assertEqual(self.store.jobs(),[])
        other=self.root/'other';other.mkdir();(other/self.source.name).write_bytes(b'fixture')
        self.store.edit_project(self.key,'Moved',str(other),0)
        with self.assertRaises(ValueError):self.chats.view(cid)
        self.assertNotEqual(self.chat(),cid)

    def test_cancel_keeps_history_and_never_exposes_late_proposal(self):
        def delayed(engine,sid,prompt,work,cancel):
            cancel.wait(2);return str(uuid.uuid4()),dict(text='late',action=proposal())
        self.chats.reply=delayed;cid=self.chat();self.chats.send(cid,'시작',{})
        with self.assertRaises(ValueError):self.chats.send(cid,'중복',{})
        self.chats.cancel(cid);self.wait();state=self.chats.view(cid)
        self.assertEqual(state['messages'][-1]['status'],'cancelled');self.assertIsNone(state['messages'][-1]['action']);self.assertEqual(self.store.jobs(),[])

    def test_existing_work_lock_blocks_execution_but_never_chat(self):
        old=self.store.enqueue(self.key,'83a',self.source,'local',1);self.store.claim()
        drt=self.media/'old.drt';drt.write_bytes(b'fixture')
        self.store.update_job(old['id'],'complete',project=dict(id='owned',name='QA',evidence='api'),drt=str(drt))
        self.action=proposal();cid=self.chat();state=self.send(cid,'새로 작업');mid=state['messages'][-1]['id']
        self.assertTrue(state['start_lock']['locked'])
        with self.assertRaises(ValueError):self.chats.execute(cid,mid,state['start_lock']['revision'])
        catalog,row=self.app.scene_for_start(self.key,'83a');lock=row['start_lock']
        self.app.start_lock.change(self.key,row,lock,False,lock['revision']);state=self.chats.view(cid)
        self.chats.execute(cid,mid,state['start_lock']['revision'])
        self.assertEqual(len(self.store.jobs()),2)

    def test_invalid_proposal_and_automatic_nodes_are_rejected(self):
        for node in (1,2,3,11):
            action=proposal('adjust');action['node']=node
            with self.assertRaises(ValueError):valid_action(action)
        action=proposal('adjust');action['offset'][0]=math.nan
        with self.assertRaises(ValueError):valid_action(action)
        action=proposal();action['offset']=[.01]*3
        with self.assertRaises(ValueError):valid_action(action)


class ChatGrading(unittest.TestCase):
    def test_wrong_project_never_imports_and_owned_clone_receives_relative_cdl(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'S1_2D_2K.mov';source.write_bytes(b'input');drt=root/'original.drt';drt.write_bytes(b'original DRT')
            result=dict(project_id='owned',project_name='QA',drt=str(drt),drt_stamp=stamp(drt),recovery_method='balanced')
            reviewed=dict(action=proposal('adjust'),context=dict(result=result,source_stamp=stamp(source)))
            resolve=Mock();pm=resolve.GetProjectManager.return_value;p=pm.GetCurrentProject.return_value;p.GetUniqueId.return_value='other'
            with self.assertRaisesRegex(RuntimeError,'직접 열어'):apply_adjustment(resolve,source,reviewed,Mock())
            p.GetMediaPool.assert_not_called();pm.SaveProject.assert_not_called()
            p.GetUniqueId.return_value='owned';p.GetName.return_value='QA';pm.SaveProject.return_value=True
            t=p.GetMediaPool.return_value.ImportTimelineFromFile.return_value;t.GetUniqueId.return_value='clone';t.GetName.return_value='Clone'
            p.GetCurrentTimeline.return_value=t
            clip=Mock();clip.GetNodeGraph.return_value.GetNumNodes.return_value=10
            values=dict(Slope='1 1 1',Offset='0 0 0',Power='1 1 1',Saturation='1')
            clip.GetCDL.side_effect=lambda node:values.copy()
            def set_cdl(value):values.update(value);return True
            clip.SetCDL.side_effect=set_cdl;t.GetItemListInTrack.return_value=[clip]
            def export(path,*_):Path(path).write_bytes(b'new DRT');return True
            t.Export.side_effect=export
            folder,report=apply_adjustment(resolve,source,reviewed,Mock(),log=lambda _:None)
            self.assertEqual(report['status'],'complete');self.assertEqual(report['changed_count'],1)
            self.assertEqual(values['Slope'],'1.05000000 1.05000000 1.05000000');self.assertEqual(values['NodeIndex'],'5')
            self.assertEqual(drt.read_bytes(),b'original DRT');self.assertNotEqual(Path(report['timeline_drt']),drt)
