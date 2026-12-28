import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
from .web_catalog import Store,scan,approve
from . import review_requests as review,scene_actions as actions,team_sync,preview
from . import test_webapp as web_tests
from .test_review_requests import submit


class SceneStages(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.library=self.root/'media';self.library.mkdir();self.source=self.library/'S1_2D_2K.mov';self.source.write_bytes(b'source')
        self.final=self.library/'fin/S1_2D_4K.mov';self.final.parent.mkdir();self.final.write_bytes(b'old grade')
        self.drt=self.library/'old.drt';self.drt.write_bytes(b'old timeline')
        self.store=Store(self.root/'state');preview.init(self.store);self.key=self.store.add_project('QA',str(self.library),1)['id']
    def row(self):return scan(self.store,self.key)['scenes'][0]
    def back(self):
        r=self.row();return review.return_to_work(self.store,self.key,1,r['revision'],r['review_request_version'],r['work_revision'])
    def cancel(self):
        r=self.row();return review.cancel_rework(self.store,self.key,1,r['revision'],r['review_request_version'],r['work_revision'])

    def test_cancel_rework_keeps_files_and_requires_explicit_new_review_request(self):
        submit(self.store,self.key,1);self.back();before=self.row();self.cancel();r=self.row()
        self.assertEqual(r['status'],'complete');self.assertFalse(r['reworking']);self.assertFalse(r['review_requested'])
        self.assertGreater(r['review_request_version'],before['review_request_version'])
        self.assertEqual(self.final.read_bytes(),b'old grade');self.assertEqual(self.drt.read_bytes(),b'old timeline');self.assertEqual(self.source.read_bytes(),b'source')
        self.assertEqual({k for k,v in r['actions'].items() if v},{'preview'})
        with self.assertRaises(ValueError):approve(self.store,self.key,1,r['finals'][0]['id'],r['revision'],True,expected_version=r['confirmation_version'])
        with self.assertRaises(ValueError):self.cancel()
        submit(self.store,self.key,1);self.assertEqual(self.row()['status'],'review')

    def test_cancel_rework_rejects_stale_busy_and_missing_results(self):
        self.back();r=self.row()
        with self.assertRaises(ValueError):review.cancel_rework(self.store,self.key,1,r['revision'],r['review_request_version']-1,r['work_revision'])
        job=self.store.enqueue(self.key,1,self.source,'local',1)
        with self.assertRaises(ValueError):self.cancel()
        self.store.update_job(job['id'],'failed');r=self.row()
        job=preview.enqueue(self.store,scan(self.store,self.key),1,dict(asset_id=r['fin_movies'][0]['id'],revision=r['fin_movies'][0]['revision']))
        with self.assertRaises(ValueError):self.cancel()
        preview.cancel_job(self.store,job['id']);self.final.unlink()
        with self.assertRaises(ValueError):self.cancel()
        self.assertTrue(self.row()['reworking'])

    def test_shared_cancel_rework_is_visible_and_conflicting_requests_fail(self):
        peer=Store(self.root/'peer');key=peer.add_project('Peer',str(self.library),1)['id']
        team_sync.configure(self.store,self.key,True,'Alice');team_sync.configure(peer,key,True,'Bob')
        self.back();old=scan(peer,key)['scenes'][0];self.cancel();r=scan(peer,key)['scenes'][0]
        self.assertEqual(r['status'],'complete');self.assertFalse(r['review_requested']);self.assertFalse(r['reworking'])
        with self.assertRaises(ValueError):review.cancel_rework(peer,key,1,old['revision'],old['review_request_version'],old['work_revision'])
        team_sync.configure(peer,key,False);self.assertEqual(scan(peer,key)['scenes'][0]['status'],'complete')

    def test_complete_preview_only_review_compare_only_and_confirmation_controls(self):
        r=self.row();self.assertEqual(r['status'],'complete')
        for action in ('grade','chat','compare','reset','monitor'):
            with self.assertRaises(ValueError):actions.require(r,action)
        actions.require(r,'preview');r=submit(self.store,self.key,1);actions.require(r,'compare')
        for action in ('grade','chat','preview','reset','monitor'):
            with self.assertRaises(ValueError):actions.require(r,action)
        approve(self.store,self.key,1,r['finals'][0]['id'],r['revision'],True,expected_version=r['confirmation_version'],expected_request_version=r['review_request_version'])
        self.assertEqual(self.row()['status'],'approved')
        actions.require(self.row(),'compare')
        for action in ('grade','chat','preview','reset','monitor'):
            with self.assertRaises(ValueError):actions.require(self.row(),action)
        with self.assertRaises(ValueError):self.back()
        r=self.row();approve(self.store,self.key,1,r['finals'][0]['id'],r['revision'],False,expected_version=r['confirmation_version'])
        self.assertEqual(self.row()['status'],'review');r=self.row()
        review.request(self.store,self.key,1,r['revision'],r['review_request_version'],False,r['work_revision']);self.assertEqual(self.row()['status'],'complete')

    def test_return_from_review_preserves_media_invalidates_request_and_waits_for_new_mov(self):
        old=submit(self.store,self.key,1);self.back();r=self.row()
        self.assertEqual(r['status'],'working');self.assertTrue(r['reworking']);self.assertFalse(r['review_requested']);self.assertTrue(r['actions']['grade'])
        self.assertEqual(self.final.read_bytes(),b'old grade');self.assertEqual(self.drt.read_bytes(),b'old timeline')
        (self.final.parent/'S1_2D_4K_preview.mp4').write_bytes(b'preview')
        (self.final.parent/'S1_2D_4K.mp4').write_bytes(b'converted old mov')
        self.assertEqual(self.row()['status'],'working')
        with self.assertRaises(ValueError):submit(self.store,self.key,1)
        with self.assertRaises(ValueError):review.return_to_work(self.store,self.key,1,r['revision'],old['review_request_version'],r['work_revision'])
        self.final.write_bytes(b'new graded output');r=self.row();self.assertEqual(r['status'],'complete');self.assertFalse(r['reworking'])
        submit(self.store,self.key,1);self.assertEqual(self.row()['status'],'review')

    def test_removal_does_not_finish_rework_and_mp4_only_scene_can_finish_with_new_mp4(self):
        self.back();self.final.unlink();self.assertEqual(self.row()['status'],'working')
        self.final.write_bytes(b'new mov');self.assertEqual(self.row()['status'],'complete')
        r=submit(self.store,self.key,1);review.request(self.store,self.key,1,r['revision'],r['review_request_version'],False,r['work_revision'])
        self.final.unlink();mp4=self.final.with_suffix('.mp4');mp4.write_bytes(b'original mp4');self.back()
        self.assertEqual(self.row()['status'],'working');mp4.write_bytes(b'new graded mp4');self.assertEqual(self.row()['status'],'complete')

    def test_shared_rework_version_and_detach_are_consistent(self):
        peer=Store(self.root/'peer');key=peer.add_project('Peer',str(self.library),1)['id']
        team_sync.configure(self.store,self.key,True,'Alice');team_sync.configure(peer,key,True,'Bob')
        submit(self.store,self.key,1);before=scan(peer,key)['scenes'][0];self.back()
        row=scan(peer,key)['scenes'][0];self.assertEqual(row['status'],'working');self.assertTrue(row['actions']['grade'])
        with self.assertRaises(ValueError):review.return_to_work(peer,key,1,before['revision'],before['review_request_version'],before['work_revision'])
        team_sync.configure(peer,key,False);self.assertTrue(scan(peer,key)['scenes'][0]['reworking'])
        self.final.write_bytes(b'updated mov');self.assertEqual(scan(peer,key)['scenes'][0]['status'],'complete')

    def test_preview_or_queue_blocks_return_and_review_request(self):
        r=self.row();job=preview.enqueue(self.store,scan(self.store,self.key),1,dict(asset_id=r['fin_movies'][0]['id'],revision=r['fin_movies'][0]['revision']))
        with self.assertRaises(ValueError):self.back()
        with self.assertRaises(ValueError):submit(self.store,self.key,1)
        preview.cancel_job(self.store,job['id']);grade=self.store.enqueue(self.key,1,self.source,'local',1)
        with self.assertRaises(ValueError):self.back()
        self.store.update_job(grade['id'],'failed');self.back();self.assertEqual(self.row()['status'],'working')


class StageHTTP(unittest.TestCase):
    def setUp(self):
        self.f=web_tests.HttpTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        root=self.f.root/'media';root.mkdir();(root/'S1_2D_2K.mov').write_bytes(b'source');fin=root/'fin';fin.mkdir();(fin/'S1_2D_4K.mov').write_bytes(b'final')
        self.key=self.f.app.store.add_project('QA',str(root),1)['id'];self.base=f'/api/projects/{self.key}/scenes/1'
    def row(self):return self.f.app.catalog(self.key,True)['scenes'][0]
    def test_cancel_rework_authentication_and_explicit_review_request(self):
        def transition(action,auth=True):
            r=self.row();return self.f.request(self.base+'/'+action,dict(revision=r['revision'],expected_version=r['review_request_version'],work_revision=r['work_revision']),auth=auth)[0]
        self.assertEqual(transition('cancel-rework'),400);self.assertEqual(transition('rework'),200)
        self.assertEqual(transition('cancel-rework',auth=False),403);self.assertEqual(self.row()['status'],'working')
        self.assertEqual(transition('cancel-rework'),200);r=self.row();self.assertEqual(r['status'],'complete');self.assertFalse(r['review_requested'])
        self.assertEqual(self.f.request(self.base+'/chat',dict(engine='claude'))[0],400)
        self.assertEqual(self.f.request(self.base+'/approve',dict(approved=True,asset_id=r['finals'][0]['id'],revision=r['revision'],expected_version=r['confirmation_version'],review_version=r['review_request_version']))[0],400)
        self.assertEqual(self.f.request(self.base+'/review-request',dict(requested=True,revision=r['revision'],expected_version=r['review_request_version'],work_revision=r['work_revision']))[0],200)
        self.assertEqual(self.row()['status'],'review')
    def test_approved_only_compares_and_requires_cancellation_then_rework(self):
        submit(self.f.app.store,self.key,1);r=self.row()
        def confirm(value):
            r=self.row()
            return self.f.request(self.base+'/approve',dict(asset_id=r['finals'][0]['id'],revision=r['revision'],approved=value,expected_version=r['confirmation_version'],review_version=r['review_request_version']))[0]
        self.assertEqual(confirm(True),200);r=self.row();self.assertEqual(r['status'],'approved')
        self.assertEqual({k for k,v in r['actions'].items() if v},{'compare'})
        movie=r['fin_movies'][0]
        for action,body in [('run',dict(engine='local')),('chat',dict(engine='codex')),('preview',dict(asset_id=movie['id'],revision=movie['revision'])),('reset',dict(expected_version=r['work_revision'])),('ai-lock',dict(locked=False))]:
            self.assertEqual(self.f.request(self.base+'/'+action,body)[0],400,action)
        def rework():
            r=self.row();return self.f.request(self.base+'/rework',dict(revision=r['revision'],expected_version=r['review_request_version'],work_revision=r['work_revision']))[0]
        self.assertEqual(rework(),400)
        with patch('resolve_cut_tool.comparison.open_scene',return_value=dict(accepted=True)) as launch:
            self.assertEqual(self.f.request(self.base+'/compare',{})[0],202);launch.assert_called_once()
        self.assertEqual(confirm(False),200);self.assertEqual(self.row()['status'],'review')
        self.assertEqual(self.f.request(self.base+'/chat',dict(engine='codex'))[0],400)
        self.assertEqual(rework(),200);self.assertEqual(self.row()['status'],'working')
        self.assertEqual(self.f.request(self.base+'/chat',dict(engine='codex'))[0],200)
    def test_direct_requests_cannot_bypass_state_or_project_start_unlock(self):
        r=self.row();f=self.f
        with patch('resolve_cut_tool.webapp.provider_command',side_effect=AssertionError('must reject before provider')):
            self.assertEqual(f.request(self.base+'/run',dict(engine='codex'))[0],400)
        self.assertEqual(f.request(self.base+'/chat',dict(engine='claude'))[0],400)
        self.assertEqual(f.request(self.base+'/compare',{})[0],400)
        self.assertEqual(f.request(self.base+'/reset',dict(expected_version=r['work_revision']))[0],400)
        body=dict(revision=r['revision'],expected_version=r['review_request_version'],work_revision=r['work_revision'])
        self.assertEqual(f.request(self.base+'/rework',body,auth=False)[0],403);self.assertEqual(f.request(self.base+'/rework',body)[0],200)
        self.assertEqual(self.row()['status'],'working');self.assertEqual(f.request(self.base+'/chat',dict(engine='claude'))[0],200)

    def test_review_preserves_approve_cancel_routes_and_rejects_conversion(self):
        r=self.row();f=self.f
        self.assertEqual(f.request(self.base+'/review-request',dict(revision=r['revision'],expected_version=r['review_request_version'],work_revision=r['work_revision'],requested=True))[0],200)
        r=self.row();movie=r['fin_movies'][0]
        self.assertEqual(f.request(self.base+'/preview',dict(asset_id=movie['id'],revision=movie['revision']))[0],400)
        with patch('resolve_cut_tool.comparison.open_scene',return_value=dict(accepted=True)) as launch:
            self.assertEqual(f.request(self.base+'/compare',{})[0],202);launch.assert_called_once()
