import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from .web_catalog import Store,scan
from .webapp import Application
from . import web_progress as progress,web_control as control,web_state,team_sync as team


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.library=self.root/'library';self.library.mkdir()
        self.source=self.library/'S1_2D_2K.mov';self.source.write_bytes(b'fixture')
        self.store=Store(self.root/'a');self.key=self.store.add_project('A',str(self.library),1)['id']

    def job(self):return self.store.enqueue(self.key,1,self.source,'codex',1)

    def peer(self):
        peer=Store(self.root/'b');key=peer.add_project('B',str(self.library),1)['id']
        team.configure(self.store,self.key,True,'Alice');team.configure(peer,key,True,'Bob')
        return peer,key

    def test_shared_failure_is_allowlisted_and_never_contains_secrets_or_paths(self):
        peer,key=self.peer();job=self.job()
        secret='secret-key-DO-NOT-SHARE';message='3~9번 노드 오류 C:\\Users\\Private\\clip.mov Bearer '+secret
        self.store.update_job(job['id'],'failed',error=message,log=secret,progress=dict(stage='grading',done=3,total=25))
        raw=(self.library/team.FOLDER/'state.json').read_text(encoding='utf-8')
        self.assertNotIn(secret,raw);self.assertNotIn('Private',raw);self.assertNotIn('Bearer',raw)
        row=progress.decorate(scan(peer,key))['scenes'][0]
        self.assertTrue(row['failed']);self.assertIn('중립',row['job']['failure_summary'])
        self.assertEqual(row['job']['progress']['done'],3)
        self.assertEqual(self.store.job(job['id'])['details']['error'],message)

    def test_unknown_error_and_ai_compatibility_are_safe_and_specific(self):
        self.assertEqual(progress.failure_code('arbitrary path /home/user/token password=secret'),'unknown')
        self.assertEqual(progress.failure_code('codex 요청 확인 실패: unexpected argument --private'), 'ai_cli_compat')
        self.assertEqual(progress.failure_code('invalid api key sk-secret'),'ai_auth')
        self.assertEqual(progress.failure_code('Rate limit exceeded'),'ai_limit')

    def test_elapsed_terminal_freezes_and_progress_rejects_invalid_counts(self):
        job=dict(phase='running',created=10,updated=20,details={},control=dict(paused=True,requested=True))
        with patch.object(progress.time,'time',return_value=100):self.assertEqual(progress.metrics(job)['elapsed_seconds'],90)
        job['phase']='complete';job['details']['cuts']=25
        value=progress.metrics(job);self.assertEqual(value['elapsed_seconds'],10);self.assertFalse(value['paused'])
        self.assertEqual(value['progress'],dict(stage='complete',done=25,total=25))
        self.assertIsNone(progress.clean_progress(dict(stage='grading',done=26,total=25)))
        self.assertIsNone(progress.clean_progress(dict(stage='Bearer secret',done=1,total=2)))
        self.assertNotIn('percent',progress.clean_progress(dict(stage='grading',percent=float('nan'))))

    def test_historical_failures_enrich_only_owner_records_and_keep_hidden_jobs_hidden(self):
        peer,key=self.peer();job=self.job();self.store.update_job(job['id'],'failed',error='unexpected argument --x')
        with team.transaction(self.store,self.key) as (data,_):data['jobs'][job['id']].pop('failure_code',None)
        team.enrich_history(peer)
        self.assertNotIn('failure_code',team.snapshot(self.store,self.key)['jobs'][job['id']])
        team.enrich_history(self.store)
        self.assertEqual(team.snapshot(peer,key)['jobs'][job['id']]['failure_code'],'ai_cli_compat')
        web_state.reset(peer,key,1,scan(peer,key)['scenes'][0]['work_revision'])
        team.enrich_history(self.store)
        self.assertTrue(team.snapshot(self.store,self.key)['jobs'][job['id']]['hidden'])
        with self.assertRaises(ValueError):team.publish(self.store,self.store.job(job['id']))

    def test_result_folder_opens_only_verified_registered_scene_directory(self):
        folder=self.library/'drt/one';folder.mkdir(parents=True)
        (folder/'analysis.json').write_text(json.dumps(dict(metadata=dict(source=str(self.source)))))
        self.assertEqual(web_state.result_folder(scan(self.store,self.key),1),folder)
        with patch('os.startfile',create=True) as start:
            web_state.open_result(self.store,self.key,1)
        start.assert_called_once_with(str(folder),'explore')
        with patch('os.startfile',create=True) as start:
            with self.assertRaises(ValueError):web_state.open_result(self.store,self.key,99)
        start.assert_not_called()
        self.assertFalse(web_state.allowed(self.root/'outside',self.library))

    def fixture_api(self):
        r=Mock();p=Mock();p.GetUniqueId.return_value='p-id';t=Mock();t.GetUniqueId.return_value='t-id'
        p.GetName.return_value='Work';t.GetName.return_value='Timeline'
        t.GetItemListInTrack.return_value=[]
        r.GetProjectManager.return_value.GetCurrentProject.return_value=p;p.GetCurrentTimeline.return_value=t
        return r,p,t

    def await_paused(self,job):
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            if control.get(self.store,job['id'])['paused']:return
            time.sleep(.02)
        self.fail('pause checkpoint not acknowledged')

    def test_pause_is_acknowledged_at_checkpoint_and_resume_preserves_job(self):
        job=self.job();self.store.update_job(job['id'],'project_created')
        r,p,t=self.fixture_api();control.request(self.store,self.key,1,job['id'],True)
        errors=[]
        def run():
            try:control.checkpoint(self.store,job['id'],r,p,t)
            except Exception as exc:errors.append(exc)
        thread=threading.Thread(target=run,daemon=True);thread.start()
        try:
            self.await_paused(job);self.assertTrue(thread.is_alive())
            self.assertTrue(progress.metrics(self.store.job(job['id']))['paused'])
            control.request(self.store,self.key,1,job['id'],False);thread.join(3)
            self.assertFalse(thread.is_alive());self.assertFalse(errors)
            self.assertEqual(self.store.job(job['id'])['phase'],'project_created')
            self.assertFalse(control.get(self.store,job['id'])['paused'])
        finally:
            control.request(self.store,self.key,1,job['id'],False);thread.join(3)

    def test_changed_target_pauses_and_cannot_resume_until_restored(self):
        job=self.job();self.store.update_job(job['id'],'project_created')
        r,p,t=self.fixture_api();other=Mock();other.GetUniqueId.return_value='other'
        r.GetProjectManager.return_value.GetCurrentProject.return_value=other
        thread=threading.Thread(target=control.checkpoint,args=(self.store,job['id'],r,p,t),daemon=True);thread.start()
        try:
            self.await_paused(job)
            control.request(self.store,self.key,1,job['id'],False);time.sleep(.65)
            self.assertTrue(control.get(self.store,job['id'])['requested']);self.assertTrue(thread.is_alive())
            r.GetProjectManager.return_value.GetCurrentProject.return_value=p
            control.request(self.store,self.key,1,job['id'],False);thread.join(3);self.assertFalse(thread.is_alive())
        finally:
            r.GetProjectManager.return_value.GetCurrentProject.return_value=p
            control.request(self.store,self.key,1,job['id'],False);thread.join(3)

    def test_pause_cannot_control_other_scene_or_finished_job(self):
        job=self.job()
        with self.assertRaises(ValueError):control.request(self.store,self.key,2,job['id'],True)
        self.store.update_job(job['id'],'complete')
        with self.assertRaises(ValueError):control.request(self.store,self.key,1,job['id'],True)

    def test_shared_pause_metrics_have_no_remote_control_privileges(self):
        peer,key=self.peer();job=self.job();self.store.update_job(job['id'],'project_created',progress=dict(stage='grading',done=1,total=25))
        control.request(self.store,self.key,1,job['id'],True)
        self.store.query('UPDATE job_controls SET paused=1 WHERE job_id=?',(job['id'],));self.store.update_job(job['id'])
        row=progress.decorate(scan(peer,key))['scenes'][0]
        self.assertTrue(row['job']['shared']);self.assertTrue(row['job']['paused'])
        with self.assertRaises(ValueError):control.request(peer,key,1,job['id'],False)
