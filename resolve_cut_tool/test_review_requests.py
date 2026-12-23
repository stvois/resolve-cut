import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from .web_catalog import Store,scan,approve
from . import review_requests as review,team_sync


def submit(store,key,number):
    """An explicit worker handoff used by positive confirmation fixtures."""
    row=next(r for r in scan(store,key)['scenes'] if r['number']==number)
    review.request(store,key,number,row['revision'],row['review_request_version'],True,row['work_revision'])
    return next(r for r in scan(store,key)['scenes'] if r['number']==number)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.library=self.root/'media';self.library.mkdir()
        self.source=self.library/'S1_2D_2K.mov';self.source.write_bytes(b'source')
        self.final=self.library/'fin/S1_2D_4K.mov';self.final.parent.mkdir();self.final.write_bytes(b'final')
        self.store=Store(self.root/'state');self.key=self.store.add_project('Review',str(self.library),1)['id']

    def row(self):return scan(self.store,self.key)['scenes'][0]
    def approve(self,value=True,**kwargs):
        row=self.row();return approve(self.store,self.key,1,row['finals'][0]['id'],row['revision'],value,expected_version=row['confirmation_version'],**kwargs)
    def cancel(self):
        row=self.row();return review.request(self.store,self.key,1,row['revision'],row['review_request_version'],False,row['work_revision'])

    def test_discovery_is_complete_and_both_confirmation_values_require_handoff(self):
        self.assertEqual(self.row()['status'],'complete')
        for value in (True,False):
            with self.assertRaisesRegex(ValueError,'컨펌 요청'):self.approve(value)
        self.assertFalse(self.store.query('SELECT * FROM approvals'))

    def test_request_approve_unapprove_cancel_and_stale_version(self):
        row=submit(self.store,self.key,1);self.assertEqual(row['status'],'review')
        with self.assertRaises(ValueError):self.approve(expected_request_version=0)
        self.approve();self.assertEqual(self.row()['status'],'approved')
        with self.assertRaises(ValueError):self.cancel()
        self.approve(False);self.assertEqual(self.row()['status'],'review')
        self.cancel();self.assertEqual(self.row()['status'],'complete')
        with self.assertRaises(ValueError):self.approve()
        with self.assertRaises(ValueError):review.request(self.store,self.key,1,row['revision'],row['review_request_version'],True)

    def test_replacement_new_file_and_preview(self):
        submit(self.store,self.key,1)
        (self.final.parent/'S1_2D_4K_preview.mp4').write_bytes(b'preview')
        self.assertEqual(self.row()['status'],'review')
        self.final.write_bytes(b'replacement');self.assertEqual(self.row()['status'],'complete')
        with self.assertRaises(ValueError):self.approve()
        submit(self.store,self.key,1);(self.final.parent/'S1_2D_4K.mp4').write_bytes(b'full')
        self.assertEqual(self.row()['status'],'complete')

    def test_new_work_invalidates_handoff_and_blocks_requests_until_ended(self):
        submit(self.store,self.key,1);job=self.store.enqueue(self.key,1,self.source,'codex',1)
        self.assertEqual(self.row()['status'],'complete');self.assertTrue(self.row()['review_busy'])
        with self.assertRaises(ValueError):submit(self.store,self.key,1)
        with self.assertRaises(ValueError):self.approve()
        self.store.update_job(job['id'],'failed');submit(self.store,self.key,1);self.approve()

    def test_shared_bidirectional_requests_cas_offline_and_disconnect(self):
        peer=Store(self.root/'peer');key=peer.add_project('Peer',str(self.library),1)['id']
        team_sync.configure(self.store,self.key,True,'Alice');team_sync.configure(peer,key,True,'Bob')
        submit(self.store,self.key,1);row=scan(peer,key)['scenes'][0]
        self.assertEqual(row['status'],'review');self.assertEqual(row['review_request']['actor'],'Alice')
        review.request(peer,key,1,row['revision'],1,False,row['work_revision'])
        self.assertEqual(self.row()['status'],'complete')
        with self.assertRaises(ValueError):review.request(self.store,self.key,1,row['revision'],1,True)
        submit(peer,key,1);team_sync.configure(self.store,self.key,False)
        self.assertEqual(self.row()['status'],'review');self.approve()

    def test_preupgrade_actual_approvals_and_revocations_preserved(self):
        row=self.row()
        for value in (1,0):
            self.store.query('INSERT OR REPLACE INTO approvals VALUES(?,?,?,?,?,?)',(self.key,1,row['finals'][0]['id'],row['revision'],value,1))
            self.store.query('INSERT INTO approval_events(project_id,scene,actor,approved,asset_id,revision,created) VALUES(?,?,?,?,?,?,?)',(self.key,1,'legacy',value,row['finals'][0]['id'],row['revision'],1+value))
            self.assertEqual(self.row()['status'],'approved' if value else 'review')

    def test_local_request_migrates_to_shared_and_offline_never_authorizes(self):
        submit(self.store,self.key,1);team_sync.configure(self.store,self.key,True,'Alice')
        self.assertEqual(self.row()['status'],'review')
        with patch.object(team_sync,'snapshot',side_effect=OSError('offline')):
            row=self.row();self.assertEqual(row['status'],'complete');self.assertFalse(row['review_available'])
        self.approve();self.assertEqual(self.row()['status'],'approved')

    def test_member_changes_do_not_invalidate_request_and_root_isolation(self):
        from . import staffing
        submit(self.store,self.key,1);staffing.save_members(self.store,self.key,[dict(name='Artist')],0)
        self.assertEqual(self.row()['status'],'review')
        self.store.edit_project(self.key,'Rename',str(self.library),1)
        self.assertEqual(self.row()['status'],'review')
        replacement=self.root/'replacement';replacement.mkdir()
        (replacement/'S1_2D_2K.mov').write_bytes(b'new');(replacement/'fin').mkdir()
        (replacement/'fin/S1_2D_4K.mov').write_bytes(b'new final')
        self.store.edit_project(self.key,'Other root',str(replacement),1)
        self.assertEqual(self.row()['status'],'complete')

    def test_shared_approval_racing_request_cannot_cancel_approved(self):
        team_sync.configure(self.store,self.key,True,'Alice');submit(self.store,self.key,1)
        original=team_sync.transaction
        from contextlib import contextmanager
        @contextmanager
        def raced(store,key):
            with original(store,key) as (data,config):
                revision=next(iter(data['review_requests'].values()))['revision']
                data['approvals']['1']=dict(approved=True,revision=revision)
                yield data,config
        row=self.row()
        with patch.object(team_sync,'transaction',raced),self.assertRaises(ValueError):
            review.request(self.store,self.key,1,row['revision'],1,False,row['work_revision'])

