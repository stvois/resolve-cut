from .test_review_requests import submit
import json
import multiprocessing
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from .web_catalog import Store,scan,approve,asset
from . import web_state as state,team_sync as team,web_metadata as metadata


def competing_reset(directory,key,barrier,queue):
    store=Store(directory);row=scan(store,key)['scenes'][0];barrier.wait()
    try:state.reset(store,key,1,row['work_revision']);queue.put('saved')
    except ValueError:queue.put('conflict')


class WebStateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.library=self.root/'library';self.library.mkdir()
        self.source=self.library/'S1_2D_2K.mov';self.source.write_bytes(b'synthetic source')
        self.store=Store(self.root/'a');self.key=self.store.add_project('One',str(self.library),1)['id']

    def row(self,store=None,key=None):return scan(store or self.store,key or self.key)['scenes'][0]

    def result(self):
        folder=self.library/'drt/run';folder.mkdir(parents=True)
        drt=folder/'timeline.drt';drt.write_bytes(b'synthetic DRT')
        (folder/'analysis.json').write_text(json.dumps(dict(metadata=dict(source=str(self.source)))))
        (folder/'resolve_result.json').write_text(json.dumps(dict(status='complete',project='Synthetic project',project_id='api-id',timeline_drt=str(drt))))
        return drt

    def test_missing_or_zero_byte_drt_returns_to_ready_without_erasing_history(self):
        drt=self.result();self.assertEqual(self.row()['status'],'working')
        job=self.store.enqueue(self.key,1,self.source,'codex',1)
        self.store.update_job(job['id'],'complete',project=dict(id='api-id',name='Synthetic project'),drt=str(drt))
        drt.unlink();row=self.row()
        self.assertEqual(row['status'],'ready');self.assertTrue(row['result_missing'])
        self.assertEqual(self.store.job(job['id'])['details']['project']['id'],'api-id')
        drt.write_bytes(b'');self.assertEqual(self.row()['status'],'ready')
        drt.write_bytes(b'restored');self.assertEqual(self.row()['status'],'working')

    def test_reset_hides_old_records_and_artifacts_without_deleting_anything(self):
        drt=self.result();job=self.store.enqueue(self.key,1,self.source,'codex',1)
        self.store.update_job(job['id'],'failed',project=dict(id='failed-id',name='Failed'),error='fixture error')
        self.assertEqual(self.row()['status'],'working')
        state.reset(self.store,self.key,1,self.row()['work_revision'])
        row=self.row();self.assertEqual(row['status'],'ready');self.assertIsNone(row['job'])
        self.assertTrue(drt.is_file());self.assertTrue(self.source.is_file())
        self.assertEqual(self.store.job(job['id'])['details']['error'],'fixture error')
        self.assertEqual(len(self.store.query('SELECT * FROM scene_reset_events')),1)
        # A newly generated result directory becomes visible after the reset.
        other=drt.parent.with_name('new-run');other.mkdir()
        (other/'analysis.json').write_text((drt.parent/'analysis.json').read_text())
        new_drt=other/'timeline.drt';new_drt.write_bytes(b'new fixture')
        report=json.loads((drt.parent/'resolve_result.json').read_text());report['timeline_drt']=str(new_drt)
        (other/'resolve_result.json').write_text(json.dumps(report))
        self.assertEqual(self.row()['status'],'working')

    def test_reset_keeps_4k_confirmation_and_refuses_active_or_stale_requests(self):
        fin=self.library/'fin/S1_2D_4K.mov';fin.parent.mkdir();fin.write_bytes(b'4k fixture')
        row=submit(self.store,self.key,1);approve(self.store,self.key,1,row['finals'][0]['id'],row['revision'],True)
        revision=self.row()['work_revision'];state.reset(self.store,self.key,1,revision)
        self.assertTrue(self.row()['approved'])
        with self.assertRaises(ValueError):state.reset(self.store,self.key,1,revision)
        self.store.enqueue(self.key,1,self.source,'codex',1)
        with self.assertRaises(ValueError):state.reset(self.store,self.key,1,self.row()['work_revision'])

    def test_shared_result_deletion_and_reset_are_visible_on_second_local_store(self):
        other=Store(self.root/'b');key=other.add_project('Peer',str(self.library),1)['id']
        team.configure(self.store,self.key,True,'Alice');team.configure(other,key,True,'Bob')
        drt=self.result();job=self.store.enqueue(self.key,1,self.source,'codex',1)
        self.store.update_job(job['id'],'complete',project=dict(id='api-id',name='Created'),drt=str(drt))
        self.assertEqual(self.row(other,key)['status'],'working')
        drt.unlink();self.assertEqual(self.row(other,key)['status'],'ready')
        state.reset(other,key,1,self.row(other,key)['work_revision'])
        self.assertIsNone(self.row()['job']);self.assertIsNone(self.row(other,key)['job'])
        data=team.snapshot(self.store,self.key)
        self.assertTrue(data['jobs'][job['id']]['hidden']);self.assertEqual(data['reset_events'][-1]['actor'],'Bob')
        self.store.enqueue(self.key,1,self.source,'claude',1)
        with self.assertRaises(ValueError):state.reset(other,key,1,self.row(other,key)['work_revision'])

    def test_shared_reset_race_preserves_one_event_and_reports_conflict(self):
        other=Store(self.root/'b');key=other.add_project('Peer',str(self.library),1)['id']
        team.configure(self.store,self.key,True,'Alice');team.configure(other,key,True,'Bob')
        context=multiprocessing.get_context('spawn');barrier=context.Barrier(2);queue=context.Queue()
        children=[context.Process(target=competing_reset,args=(str(s.directory),k,barrier,queue)) for s,k in ((self.store,self.key),(other,key))]
        for p in children:p.start()
        try:
            self.assertEqual(sorted([queue.get(timeout=15),queue.get(timeout=15)]),['conflict','saved'])
            for p in children:p.join(5);self.assertEqual(p.exitcode,0)
            self.assertEqual(len(team.snapshot(self.store,self.key)['reset_events']),1)
        finally:
            for p in children:
                if p.is_alive():p.terminate();p.join()
            queue.close()

    def test_duration_uses_video_then_frame_count_and_checks_invalid_values(self):
        def read(data):
            with patch.object(metadata,'program',return_value='ffprobe'),patch.object(metadata.subprocess,'run',return_value=subprocess.CompletedProcess([],0,json.dumps(data).encode())):
                return metadata.read_duration('fixture.mov')
        self.assertEqual(read(dict(streams=[dict(duration='60.125')],format=dict(duration='99'))),60.125)
        self.assertEqual(read(dict(streams=[dict(nb_frames='1443',avg_frame_rate='24/1')],format=dict(duration='99'))),60.125)
        with self.assertRaises(ValueError):read(dict(streams=[dict(duration='nan')],format=dict(duration='0')))

    def test_duration_cache_and_changed_file_are_measured_without_full_decode(self):
        item=asset(self.source,self.library)
        with patch.object(metadata,'read_duration',return_value=60.125) as probe:
            metadata.measure(self.store,item,self.library)
        probe.assert_called_once()
        cached=self.store.query('SELECT * FROM media_metadata',one=True)
        self.assertEqual(cached['seconds'],60.125)
        self.source.write_bytes(b'replaced source with new metadata')
        with patch.object(metadata,'read_duration') as probe:metadata.measure(self.store,item,self.library)
        probe.assert_not_called()

    def test_duration_failure_is_cached_as_error_not_zero(self):
        item=asset(self.source,self.library)
        with patch.object(metadata,'read_duration',side_effect=subprocess.TimeoutExpired('ffprobe',5)):
            metadata.measure(self.store,item,self.library)
        cached=self.store.query('SELECT * FROM media_metadata',one=True)
        self.assertIsNone(cached['seconds']);self.assertTrue(cached['error'])
