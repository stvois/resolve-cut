import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock
from PIL import Image
from . import work_monitor as m,native_grade as n,recovery_joint as j
from . import test_joint_recovery as fixtures
from . import test_webapp as web_tests
from .web_catalog import Store


def png(color=(30,80,140)):
    buffer=io.BytesIO();Image.new('RGB',(32,16),color).save(buffer,format='PNG');return buffer.getvalue()


class MonitorTests(unittest.TestCase):
    def test_bad_preview_does_not_turn_successful_grading_into_failure(self):
        from .web_jobs import run_worker
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);media=root/'media';media.mkdir();source=media/'S1_2D_2K.mov';source.write_bytes(b'fixture')
            store=Store(root/'data');key=store.add_project('QA',str(media),1)['id'];job=store.enqueue(key,1,source,'local',1);store.claim()
            drt=root/'timeline.drt';drt.write_bytes(b'fixture')
            def grade(*args,**kwargs):
                kwargs['on_preview'](b'invalid image',dict(stage='candidate'))
                return root,dict(status='complete',project_id='owned',project='QA',timeline_drt=str(drt),clips=[])
            with patch('resolve_cut_tool.__main__.resolve_connection'),patch('resolve_cut_tool.workflow.generate_drt',side_effect=grade):
                self.assertEqual(run_worker(job['id'],store.directory),0)
            self.assertEqual(store.job(job['id'])['phase'],'complete');self.assertTrue(store.job(job['id'])['details']['monitor_error'])

    def test_black_white_scope_coordinates_and_histogram_counts(self):
        for color,row in [((0,0,0),127),((255,255,255),0)]:
            data=m.scopes(Image.new('RGB',(16,8),color))
            self.assertTrue(all(sum(channel)==128 for channel in data['histogram']))
            self.assertEqual(sum(data['waveform'][row*128:(row+1)*128]),128)
            self.assertEqual(sum(data['waveform']),128)

    def test_atomic_generation_throttling_matching_source_and_bounded_history(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);writer=m.Writer(root,interval=60);original=Image.new('RGB',(32,16),'white').tobytes()
            writer.write(png(),dict(cut=3,frame=25,stage='candidate',source_rgb=original))
            first=json.loads((writer.folder/'latest.json').read_text());self.assertTrue(first['source_available'])
            writer.write(b'not decoded because throttled',dict(cut=3,frame=75,stage='candidate'))
            self.assertEqual(json.loads((writer.folder/'latest.json').read_text())['revision'],first['revision'])
            for _ in range(2):writer.write(png(),dict(cut=3,frame=50,stage='final'))
            latest=json.loads((writer.folder/'latest.json').read_text());self.assertEqual(latest['stage'],'final');self.assertFalse(latest['source_available'])
            self.assertFalse((writer.folder/(first['revision']+'.png')).exists())
            self.assertLessEqual(len(list(writer.folder.glob('*.json'))),4)

    def test_per_cut_snapshots_survive_candidate_cleanup_with_matching_source_and_scopes(self):
        with tempfile.TemporaryDirectory() as temp:
            writer=m.Writer(temp,interval=0);original=Image.new('RGB',(32,16),'white').tobytes()
            for cut in (3,1,2):writer.write(png((cut,80,140)),dict(cut=cut,frame=cut*10,stage='cut_complete',source_rgb=original))
            saved=m.snapshot_index(writer.folder);self.assertEqual([v['cut'] for v in saved],[1,2,3])
            for _ in range(8):writer.write(png(),dict(cut=4,stage='candidate'))
            for item in saved:
                self.assertTrue((writer.folder/(item['revision']+'-source.png')).is_file())
                data=json.loads((writer.folder/(item['revision']+'.json')).read_text());self.assertGreater(data['histogram'][0][item['cut']],0)
            self.assertLessEqual(len(list(writer.folder.glob('*.png'))),len(saved)*2+4)

    def test_restart_keeps_other_cuts_and_replaces_only_same_cut_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            writer=m.Writer(temp,interval=0)
            writer.write(png(),dict(cut=1,stage='final'));writer.write(png(),dict(cut=2,stage='cut_complete'))
            before=m.snapshot_index(writer.folder);writer=m.Writer(temp,interval=0)
            writer.write(png((99,2,3)),dict(cut=1,stage='cut_complete'))
            after=m.snapshot_index(writer.folder);self.assertEqual(len(after),2)
            self.assertNotEqual(before[0]['revision'],after[0]['revision']);self.assertEqual(before[1],after[1]);self.assertEqual(after[0]['stage'],'cut_complete')

    def test_snapshot_index_corruption_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'snapshots.json').write_text(json.dumps([dict(cut=1,revision='../private',stage='cut_complete')]))
            with self.assertRaises(ValueError):m.snapshot_index(root)

    def test_monitor_reuses_existing_exports_without_changing_selected_grade(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);paths=j.install_curves(root/'luts');results=[];clips=[];events=[]
            for enabled in (False,True):
                clip=fixtures.FakeClip();clips.append(clip)
                helpers=SimpleNamespace(drx=n.drx,skin=n.skin,metrics=n.metrics,processing=n.processing,png_rgb=n.png_rgb,render_samples=n.render_samples)
                if enabled:helpers.on_preview=lambda image,meta:events.append((image,meta))
                with patch.object(j,'install_curves',return_value=paths),patch.object(n.skin,'detect_faces',side_effect=lambda images:[[] for _ in images]):
                    result,_,_=j.optimize(clip,j.compose(fixtures.seed()),root/str(enabled),helpers,1);results.append(result)
            self.assertEqual(clips[0].exports,clips[1].exports);self.assertEqual(results[0]['cdl'],results[1]['cdl']);self.assertEqual(results[0]['auto_strength'],results[1]['auto_strength'])
            self.assertEqual(events[-1][1]['stage'],'final');middle=len(results[1]['sample_frames'])//2
            self.assertEqual(events[-1][1]['source_rgb'],results[1]['raw_original'][middle])
            self.assertEqual(n.png_rgb(events[-1][0]),results[1]['raw_final'][middle])


class MonitorHTTP(unittest.TestCase):
    def setUp(self):
        self.fixture=web_tests.HttpTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        root=self.fixture.root/'media';root.mkdir();source=root/'S1_2D_2K.mov';source.write_bytes(b'fixture')
        store=self.fixture.app.store;key=store.add_project('QA',str(root),1)['id'];self.job=store.enqueue(key,1,source,'local',1)
        writer=m.Writer(store.directory/'jobs'/self.job['id']);writer.write(png(),dict(cut=1,frame=0,stage='candidate'));self.frame=json.loads((writer.folder/'latest.json').read_text())

    def test_monitor_metadata_images_and_scopes_require_owner_token(self):
        base='/api/jobs/'+self.job['id']+'/monitor';f=self.fixture
        self.assertEqual(f.request(base,auth=False)[0],403)
        status,raw,_=f.request(base);self.assertEqual(status,200);state=json.loads(raw)
        self.assertEqual(state['frame']['stage'],'candidate');self.assertIsNone(state['progress']);self.assertFalse(state['process_alive'])
        image=base+'/'+self.frame['revision']+'/image'
        self.assertEqual(f.request(image,auth=False)[0],403);self.assertEqual(f.request(image)[0],200)
        self.assertEqual(f.request(base+'/'+self.frame['revision']+'/scopes')[0],200)
        self.assertEqual(f.request('/monitor.js',auth=False)[0],200)
        self.assertEqual(f.request('/monitor.js',auth=False,headers={'Host':'foreign.invalid'})[0],403)

    def test_fabricated_job_or_revision_cannot_read_an_arbitrary_file(self):
        f=self.fixture;self.assertEqual(f.request('/api/jobs/'+'a'*32+'/monitor')[0],400)
        self.assertEqual(f.request('/api/jobs/'+self.job['id']+'/monitor/'+'b'*32+'/image')[0],400)

    def test_completed_job_keeps_all_cut_snapshots_and_reports_missing_files(self):
        f=self.fixture;store=f.app.store;writer=m.Writer(store.directory/'jobs'/self.job['id'],interval=0)
        for cut in (1,2,3):writer.write(png((cut,40,50)),dict(cut=cut,frame=10,stage='cut_complete'))
        store.update_job(self.job['id'],'complete',cuts=3)
        base='/api/jobs/'+self.job['id']+'/monitor';state=json.loads(f.request(base)[1]);self.assertEqual(len(state['snapshots']),3)
        for item in state['snapshots']:
            self.assertEqual(f.request(base+'/'+item['revision']+'/image')[0],200)
            self.assertEqual(f.request(base+'/'+item['revision']+'/scopes',auth=False)[0],403)
        (writer.folder/(state['snapshots'][0]['revision']+'.png')).unlink()
        state=json.loads(f.request(base)[1]);self.assertEqual(len(state['snapshots']),2);self.assertTrue(state['snapshot_error'])
        (writer.folder/'snapshots.json').write_text('invalid')
        state=json.loads(f.request(base)[1]);self.assertEqual(state['snapshots'],[]);self.assertTrue(state['snapshot_error'])
