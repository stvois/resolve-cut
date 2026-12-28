from .test_review_requests import submit
import json
import multiprocessing
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from .web_catalog import Store, scan, approve
from . import team_sync as team
from .web_jobs import run_worker
from unittest.mock import Mock


def competing_confirmation(directory,key,barrier,queue):
    store=Store(directory);row=scan(store,key)['scenes'][0];barrier.wait()
    try:
        approve(store,key,1,row['finals'][0]['id'],row['revision'],True,expected_version=0)
        queue.put('saved')
    except ValueError: queue.put('conflict')


class TeamSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.library=self.root/'shared';self.library.mkdir()
        self.source=self.library/'S1_2D_2K.mov';self.source.write_bytes(b'fixture')
        self.final=self.library/'fin/S1_2D_4K.mov';self.final.parent.mkdir();self.final.write_bytes(b'final fixture')
        self.a=Store(self.root/'pc-a');self.b=Store(self.root/'pc-b')
        self.ka=self.a.add_project('Team',str(self.library),1)['id']
        self.kb=self.b.add_project('Other local name',str(self.library),1)['id']

    def connect(self):
        team.configure(self.a,self.ka,True,'Alice');team.configure(self.b,self.kb,True,'Bob')

    def row(self,store=None,key=None):return scan(store or self.a,key or self.ka)['scenes'][0]

    def confirm(self,store,key,value=True,version=None):
        if value and not self.row(store,key)['review_requested']:submit(store,key,1)
        row=self.row(store,key)
        approve(store,key,1,row['finals'][0]['id'],row['revision'],value,
                expected_version=row['confirmation_version'] if version is None else version)

    def test_opt_in_two_local_databases_and_shared_confirmation(self):
        self.assertFalse(scan(self.a,self.ka)['team']['enabled'])
        self.assertFalse((self.library/team.FOLDER).exists())
        self.connect();self.assertNotEqual(self.ka,self.kb)
        self.confirm(self.a,self.ka)
        row=self.row(self.b,self.kb);self.assertTrue(row['approved']);self.assertEqual(row['last_confirmation']['actor'],'Alice')
        self.assertNotEqual(self.a.path,self.b.path)
        self.assertFalse(list((self.library/team.FOLDER).glob('*.sqlite3')))
        self.confirm(self.b,self.kb,False);self.assertFalse(self.row()['approved'])
        self.assertEqual(team.audit(self.a,self.ka)[0]['actor'],'Bob')

    def test_revision_stale_confirmation_conflict_and_source_preserved(self):
        self.connect();self.confirm(self.a,self.ka)
        with self.assertRaises(ValueError):self.confirm(self.b,self.kb,False,version=0)
        old=self.row(self.b,self.kb);self.final.write_bytes(b'a replacement final')
        self.assertFalse(self.row()['approved'])
        with self.assertRaises(ValueError):approve(self.b,self.kb,1,old['finals'][0]['id'],old['revision'],True,expected_version=1)
        self.assertEqual(self.source.read_bytes(),b'fixture')

    def test_existing_confirmation_migrates_once_and_disconnect_preserves_snapshot(self):
        self.confirm(self.a,self.ka);self.connect()
        self.assertTrue(self.row(self.b,self.kb)['approved'])
        self.confirm(self.b,self.kb,False)
        team.configure(self.a,self.ka,False)
        self.assertFalse(self.row()['approved']);self.assertFalse(scan(self.a,self.ka)['team']['enabled'])
        self.confirm(self.b,self.kb,True)
        self.assertFalse(self.row()['approved'])
        self.assertTrue((self.library/team.FOLDER/'state.json').is_file())

    def test_jobs_progress_ownership_duplicate_and_missing_network(self):
        self.connect();job=self.a.enqueue(self.ka,1,self.source,'codex',1)
        with self.assertRaises(ValueError):self.b.enqueue(self.kb,1,self.source,'claude',1)
        self.assertEqual(self.b.jobs(self.kb),[])
        self.a.update_job(job['id'],'project_created',project=dict(id='unique-api-project-id',name='Created locally'))
        row=self.row(self.b,self.kb)
        self.assertTrue(row['job']['shared']);self.assertEqual(row['team_job']['actor'],'Alice')
        self.assertEqual(row['project']['id'],'unique-api-project-id')
        self.a.update_job(job['id'],'complete')
        next_job=self.b.enqueue(self.kb,1,self.source,'claude',1)
        self.assertEqual(self.row()['team_job']['id'],next_job['id'])
        with patch.object(team,'read',side_effect=OSError('network unavailable')):
            self.assertFalse(scan(self.a,self.ka)['team']['connected'])
            with self.assertRaises(OSError):self.confirm(self.a,self.ka)

    def test_failed_or_corrupt_shared_state_never_resets_or_becomes_local_success(self):
        self.connect();self.confirm(self.a,self.ka)
        target=self.library/team.FOLDER/'state.json';target.write_text('{broken',encoding='utf-8')
        self.assertFalse(self.row()['approved'])
        with self.assertRaises(ValueError):self.confirm(self.a,self.ka)
        with self.assertRaises(ValueError):team.configure(self.b,self.kb,True,'Bob')
        self.assertEqual(target.read_text(),'{broken')

    def test_abandoned_reservation_requires_explicit_release_and_running_guard_blocks_it(self):
        self.connect();job=self.a.enqueue(self.ka,1,self.source,'codex',1)
        with self.assertRaises(ValueError):team.release(self.b,self.kb,job['id'])
        with team.transaction(self.a,self.ka) as (data,_):data['jobs'][job['id']]['updated']=time.time()-180
        with team.worker_guard(self.a,job):
            with team.transaction(self.a,self.ka) as (data,_):data['jobs'][job['id']]['updated']=time.time()-180
            with self.assertRaises(ValueError):team.release(self.b,self.kb,job['id'])
        team.release(self.b,self.kb,job['id'])
        with self.assertRaises(ValueError):
            with team.worker_guard(self.a,job):pass
        self.b.enqueue(self.kb,1,self.source,'claude',1)

    def test_shared_record_has_relative_paths_and_identity_is_root_independent(self):
        self.connect();job=self.a.enqueue(self.ka,1,self.source,'codex',1);self.a.update_job(job['id'],'complete');self.confirm(self.a,self.ka)
        text=(self.library/team.FOLDER/'state.json').read_text(encoding='utf-8')
        self.assertNotIn(str(self.root),text);self.assertNotIn('catalog.sqlite3',text)
        copy=self.root/'other-mapped-root';copy.mkdir();(copy/'fin').mkdir()
        shutil.copy2(self.final,copy/'fin'/self.final.name)
        row=self.row();_,revision=team.final_identity(row,self.library)
        other=dict(finals=[dict(id='different-local-id',path=str(copy/'fin'/self.final.name))])
        self.assertEqual(team.final_identity(other,copy)[1],revision)

    def test_two_process_confirmation_race_keeps_exactly_one_and_one_event(self):
        self.connect();submit(self.a,self.ka,1);context=multiprocessing.get_context('spawn');barrier=context.Barrier(2);queue=context.Queue()
        children=[context.Process(target=competing_confirmation,args=(str(s.directory),k,barrier,queue))
                  for s,k in ((self.a,self.ka),(self.b,self.kb))]
        for process in children:process.start()
        try:
            self.assertEqual(sorted([queue.get(timeout=20),queue.get(timeout=20)]),['conflict','saved'])
            for process in children:process.join(10);self.assertEqual(process.exitcode,0)
            self.assertEqual(len(team.audit(self.a,self.ka)),1)
        finally:
            for process in children:
                if process.is_alive():process.terminate();process.join()
            queue.close()

    def test_local_worker_publishes_progress_without_executing_on_other_pc(self):
        self.connect()
        from .review_requests import return_to_work
        row=self.row(self.a,self.ka);return_to_work(self.a,self.ka,1,row['revision'],row['review_request_version'],row['work_revision'])
        job=self.a.enqueue(self.ka,1,self.source,'codex',1);self.a.claim()
        def grade(source,level,created,log):
            project=Mock();project.GetName.return_value='New local project';project.GetUniqueId.return_value='api-unique'
            created(project)
            remote=self.row(self.b,self.kb)
            self.assertEqual(remote['team_job']['phase'],'project_created')
            self.assertEqual(remote['project']['id'],'api-unique');self.assertEqual(self.b.jobs(),[])
            drt=self.root/'synthetic.drt';drt.write_bytes(b'fixture')
            return self.root,dict(status='complete',project='New local project',project_id='api-unique',timeline_drt=str(drt))
        self.assertEqual(run_worker(job['id'],self.a.directory,agent=Mock(return_value='checked'),grade=grade),0)
        self.assertEqual(self.row(self.b,self.kb)['job']['phase'],'complete')
