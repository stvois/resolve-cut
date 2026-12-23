from .test_review_requests import submit
import json
from pathlib import Path
from unittest.mock import patch
import unittest
from concurrent.futures import ThreadPoolExecutor

from . import test_webapp as webtests
from .web_start_lock import StartLock


class StartLockHttpTests(unittest.TestCase):
    setUp=webtests.HttpTests.setUp
    request=webtests.HttpTests.request

    def fixture(self):
        library=self.root/'library';library.mkdir()
        self.original=library/'S1_2D_2K.mov';self.original.write_bytes(b'original fixture')
        folder=library/'drt/fixture';folder.mkdir(parents=True)
        self.drt=folder/'timeline.drt';self.drt.write_bytes(b'original DRT')
        (folder/'analysis.json').write_text(json.dumps(dict(metadata=dict(source=str(self.original)))))
        self.report=folder/'resolve_result.json'
        self.report.write_text(json.dumps(dict(status='complete',project='Original project',project_id='original-id',timeline_drt=str(self.drt))))
        self.key=self.app.store.add_project('Scene',str(library),1)['id']
        self.base=f'/api/projects/{self.key}'
        self.route=self.base+'/scenes/1'
        return self.row()

    def row(self):return json.loads(self.request(self.base+'/state?refresh=1')[1])['scenes'][0]

    def change(self,row,locked=False):
        return self.request(self.route+'/ai-lock',dict(locked=locked,expected_revision=row['start_lock']['revision']))

    def run_scene(self,row):
        return self.request(self.route+'/run',dict(engine='codex',source_id=row['sources'][0]['id'],level=1,
                                                 lock_revision=row['start_lock']['revision']))

    def test_existing_project_starts_locked_in_ui_and_direct_http(self):
        row=self.fixture();self.assertEqual(row['status'],'working')
        self.assertTrue(row['start_lock']['locked']);self.assertTrue(row['start_lock']['can_toggle'])
        with patch('resolve_cut_tool.webapp.provider_command') as provider:
            self.assertEqual(self.run_scene(row)[0],400);provider.assert_not_called()
        self.assertFalse(self.app.store.jobs())

    def test_unlock_is_one_use_preserves_files_and_provider_failure_does_not_consume(self):
        row=self.fixture();before=(self.original.read_bytes(),self.drt.read_bytes())
        self.assertEqual(self.change(row)[0],200)
        unlocked=self.row();self.assertFalse(unlocked['start_lock']['locked'])
        with patch('resolve_cut_tool.webapp.provider_command',side_effect=ValueError('missing CLI')):
            self.assertEqual(self.run_scene(unlocked)[0],400)
        self.assertFalse(self.row()['start_lock']['locked'])
        with patch('resolve_cut_tool.webapp.provider_command',return_value='fixture'):
            status,body,_=self.run_scene(unlocked)
        self.assertEqual(status,202);job=json.loads(body)
        self.assertTrue(self.row()['start_lock']['locked'])
        self.app.store.update_job(job['id'],'failed',error='fixture stopped')
        self.assertTrue(self.row()['start_lock']['locked'])
        self.assertEqual(self.run_scene(self.row())[0],400)
        self.assertEqual(before,(self.original.read_bytes(),self.drt.read_bytes()))

    def test_stale_tabs_and_changed_project_or_source_revoke_permission(self):
        row=self.fixture();self.assertEqual(self.change(row)[0],200)
        self.assertEqual(self.change(row,True)[0],400)
        unlocked=self.row();self.assertEqual(self.change(unlocked,True)[0],200)
        self.assertEqual(self.change(row)[0],400)
        locked=self.row();self.change(locked);self.original.write_bytes(b'replaced original')
        self.assertTrue(self.row()['start_lock']['locked'])
        self.change(self.row());report=json.loads(self.report.read_text());report['project_id']='new-id'
        self.report.write_text(json.dumps(report))
        self.assertTrue(self.row()['start_lock']['locked'])

    def test_running_paused_and_source_replacement_cannot_unlock(self):
        row=self.fixture()
        job=self.app.store.enqueue(self.key,1,self.original,'codex',1)
        for phase in ('queued','agent','running','project_created'):
            self.app.store.update_job(job['id'],phase)
            current=self.row();self.assertTrue(current['start_lock']['active'])
            self.assertEqual(self.change(current)[0],400)
        self.original.unlink()
        self.assertTrue(self.row()['start_lock']['active'])

    def test_server_restart_restores_lock_and_other_local_sessions_stay_locked(self):
        row=self.fixture();self.change(row);unlocked=self.row()
        self.assertFalse(unlocked['start_lock']['locked'])
        self.assertTrue(StartLock().state(self.key,unlocked)['locked'])
        self.app.start_lock=StartLock()
        self.assertTrue(self.row()['start_lock']['locked'])

    def test_parallel_starts_consume_only_one_permission(self):
        row=self.fixture();self.change(row);unlocked=self.row()
        with patch('resolve_cut_tool.webapp.provider_command',return_value='fixture'),ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda _:self.run_scene(unlocked)[0],range(2)))
        self.assertEqual(sorted(results),[202,400]);self.assertEqual(len(self.app.store.jobs()),1)

    def test_local_authorization_missing_scene_and_missing_revision(self):
        row=self.fixture();body=dict(locked=False,expected_revision=row['start_lock']['revision'])
        self.assertEqual(self.request(self.route+'/ai-lock',body,auth=False)[0],403)
        self.assertEqual(self.request(self.route+'/ai-lock',body,headers={'Origin':'https://evil.example'})[0],403)
        self.assertEqual(self.request(self.base+'/scenes/99/ai-lock',body)[0],400)
        self.assertEqual(self.request(self.route+'/ai-lock',dict(locked=False))[0],400)
        self.assertEqual(self.request(self.route+'/ai-lock',dict(body,locked='false'))[0],400)

    def test_final_review_and_confirmation_keep_existing_project_protected(self):
        row=self.fixture();final=self.original.parent/'fin/S1_2D_4K.mp4'
        final.parent.mkdir();final.write_bytes(b'4K fixture')
        row=self.row();self.assertEqual(row['status'],'complete');self.assertTrue(row['start_lock']['locked'])
        submit(self.app.store,self.key,1)
        self.request(self.route+'/approve',dict(approved=True,asset_id=row['finals'][0]['id'],revision=row['revision']))
        self.assertTrue(self.row()['start_lock']['locked']);self.assertTrue(self.row()['approved'])


if __name__=='__main__':unittest.main()
