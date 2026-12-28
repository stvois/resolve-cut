from .test_review_requests import submit
import io
import json
import os
import subprocess
import struct
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from pathlib import Path
from unittest.mock import Mock,patch
from http.server import ThreadingHTTPServer
from .core import program
from .web_catalog import Store,scan,approve,choose_source,stamp
from .web_jobs import run_worker,validate_dispatch,exclusive,recover_jobs
from . import web_startup
from .webapp import Application,make_handler


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.library=self.root/'영상';self.library.mkdir()
        self.store=Store(self.root/'state');self.project=self.store.add_project('Test',str(self.library),3);self.key=self.project['id']

    def video(self,name):
        path=self.library/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'test video');return path

    def row(self,number):return next(r for r in scan(self.store,self.key)['scenes'] if r['number']==number)

    def test_strict_names_missing_scenes_and_mov_mp4(self):
        self.video('s01/S01_2D_2K.MOV');self.video('s03/S3_2D_2K.mp4')
        self.video('s02/S02_2D_2K_draft.mov');self.video('s02/S02_3D_2K.mp4');self.video('s02/S02_2D_4K.mov')
        self.video('s02/drt/S02_2D_2K.mp4')
        data=scan(self.store,self.key)
        self.assertEqual([r['status'] for r in data['scenes']],['ready','missing','ready'])
        self.assertEqual(self.row(1)['sources'][0]['format'],'MOV')
        self.assertEqual(self.row(3)['sources'][0]['format'],'MP4')

    def test_server_scene_folders_do_not_mix_with_old_or_dated_work(self):
        self.video('S#01/S1_2D_2K.mov');self.video('S#01/old/S1_2D_2K.mp4')
        self.video('1126_previous/S1_2D_2K.mp4');self.video('old/S1_2D_2K.mp4')
        (self.library/'S#05').mkdir()
        self.assertEqual(len(self.row(1)['sources']),1)
        self.assertEqual(self.row(5)['status'],'missing')

    def test_4k_only_from_source_fin_and_approval_invalidates_on_replacement_or_addition(self):
        self.video('s01/mov/S1_2D_2K.mov');final=self.video('s01/mov/fin/S01_2D_4K.mp4')
        self.video('s01/elsewhere/fin/S01_2D_4K.mov')
        row=self.row(1);self.assertEqual(len(row['finals']),1);self.assertEqual(row['status'],'complete')
        submit(self.store,self.key,1)
        approve(self.store,self.key,1,row['finals'][0]['id'],row['revision'],True)
        self.assertEqual(self.row(1)['status'],'approved')
        reopened=Store(self.root/'state');self.assertEqual(scan(reopened,self.key)['scenes'][0]['status'],'approved')
        final.write_bytes(b'a replaced video with different size')
        self.assertEqual(self.row(1)['status'],'complete')
        with self.assertRaises(ValueError):approve(self.store,self.key,1,row['finals'][0]['id'],row['revision'],True)
        current=submit(self.store,self.key,1);approve(self.store,self.key,1,current['finals'][0]['id'],current['revision'],True)
        self.video('s01/mov/fin/S01_2D_4K.mov');self.assertEqual(self.row(1)['status'],'complete')

    def test_source_inside_fin_and_unconfirm(self):
        self.video('s01/fin/S1_2D_2K.mov');self.video('s01/fin/S1_2D_4K.mov')
        row=submit(self.store,self.key,1);approve(self.store,self.key,1,row['finals'][0]['id'],row['revision'],True)
        approve(self.store,self.key,1,None,row['revision'],False)
        self.assertFalse(self.row(1)['approved'])

    def test_multiple_originals_require_explicit_choice(self):
        first=self.video('s01/S1_2D_2K.mov');self.video('s01/S1_2D_2K.mp4')
        with self.assertRaises(ValueError):choose_source(scan(self.store,self.key),1,None)
        selected=next(a for a in self.row(1)['sources'] if a['path']==str(first))
        self.assertEqual(choose_source(scan(self.store,self.key),1,selected['id']),first)

    def test_edit_name_keeps_approval_and_root_change_resets_without_borrowing_old_project(self):
        source=self.video('s01/S1_2D_2K.mov');self.video('s01/fin/S1_2D_4K.mov')
        row=submit(self.store,self.key,1);approve(self.store,self.key,1,row['finals'][0]['id'],row['revision'],True)
        self.store.edit_project(self.key,'Renamed',str(self.library),5)
        self.assertTrue(self.row(1)['approved']);self.assertEqual(self.store.project(self.key)['name'],'Renamed')
        job=self.store.enqueue(self.key,1,source,'codex',1)
        self.store.update_job(job['id'],'complete',project={'id':'old','name':'Old'})
        new=self.root/'new';new.mkdir();(new/'S1_2D_2K.mov').write_bytes(b'new video')
        self.store.edit_project(self.key,'New root',str(new),1)
        self.assertEqual(self.row(1)['status'],'ready');self.assertIsNone(self.row(1)['project'])
        self.assertFalse(self.store.query('SELECT * FROM approvals WHERE project_id=?',(self.key,)))
        self.assertTrue(source.is_file());self.assertEqual(self.store.job(job['id'])['details']['project']['id'],'old')

    def test_project_delete_is_registration_only_and_cannot_enqueue_again(self):
        source=self.video('s01/S1_2D_2K.mov');job=self.store.enqueue(self.key,1,source,'codex',1)
        self.store.update_job(job['id'],'complete',project={'id':'keep','name':'Keep'})
        self.store.delete_project(self.key)
        self.assertEqual(self.store.projects(),[]);self.assertTrue(source.exists())
        self.assertEqual(self.store.job(job['id'])['details']['project']['id'],'keep')
        with self.assertRaises(ValueError):self.store.enqueue(self.key,1,source,'codex',1)
        new=self.store.add_project('Again',str(self.library));self.assertNotEqual(new['id'],self.key)

    def test_active_project_cannot_be_edited_or_deleted_and_duplicate_root_stays_unchanged(self):
        source=self.video('s01/S1_2D_2K.mov');job=self.store.enqueue(self.key,1,source,'codex',1)
        for phase in ('queued','agent','running','project_created'):
            self.store.update_job(job['id'],phase)
            with self.assertRaises(ValueError):self.store.edit_project(self.key,'No',str(self.library),0)
            with self.assertRaises(ValueError):self.store.delete_project(self.key)
        self.store.update_job(job['id'],'complete')
        other=self.root/'other';other.mkdir();self.store.add_project('Other',str(other))
        with self.assertRaises(ValueError):self.store.edit_project(self.key,'No',str(other),0)
        self.assertEqual(self.store.project(self.key)['root'],str(self.library))

    def test_restart_does_not_automatically_execute_queued_jobs_or_forget_live_worker(self):
        source=self.video('s01/S1_2D_2K.mov');other=self.video('s02/S2_2D_2K.mov')
        queued=self.store.enqueue(self.key,1,source,'codex',1);live=self.store.enqueue(self.key,2,other,'codex',1)
        self.store.update_job(live['id'],'project_created',project={'id':'alive','name':'Alive'},worker_birth='birth-1')
        self.store.query('UPDATE jobs SET pid=123 WHERE id=?',(live['id'],))
        with patch('resolve_cut_tool.web_jobs.alive',return_value=True),patch('resolve_cut_tool.web_jobs.process_token',return_value='birth-1'):recover_jobs(self.store)
        self.assertEqual(self.store.job(queued['id'])['phase'],'interrupted')
        self.assertEqual(self.store.job(live['id'])['phase'],'project_created')
        with patch('resolve_cut_tool.web_jobs.alive',return_value=True),patch('resolve_cut_tool.web_jobs.process_token',return_value='recycled-pid'):recover_jobs(self.store)
        self.assertEqual(self.store.job(live['id'])['details']['project']['id'],'alive')
        self.assertEqual(self.store.job(live['id'])['phase'],'interrupted')

    def test_previously_discovered_scenes_remain_missing_after_folder_removal(self):
        source=self.video('s05/S5_2D_2K.mov')
        self.assertEqual(self.row(5)['status'],'ready')
        source.unlink();source.parent.rmdir()
        self.assertEqual(self.row(5)['status'],'missing')

    def test_only_matching_report_is_project_evidence(self):
        source=self.video('s01/S1_2D_2K.mov');folder=source.parent/'drt/result';folder.mkdir(parents=True)
        (folder/'analysis.json').write_text(json.dumps({'metadata':{'source':str(source)}}))
        (folder/'resolve_result.json').write_text(json.dumps({'project':'Real','project_id':''}))
        self.assertEqual(self.row(1)['status'],'ready')
        drt=folder/'timeline.drt';drt.write_bytes(b'synthetic DRT')
        (folder/'resolve_result.json').write_text(json.dumps({'project':'Real','project_id':'id-1','status':'complete','timeline_drt':str(drt)}))
        self.assertEqual(self.row(1)['status'],'working')
        source.unlink();self.assertEqual(self.row(1)['status'],'missing')

    def test_queue_serialization_duplicate_and_actual_creation_timing(self):
        source=self.video('s01/S1_2D_2K.mov');other=self.video('s02/S2_2D_2K.mov')
        job=self.store.enqueue(self.key,1,source,'codex',1)
        with self.assertRaises(ValueError):self.store.enqueue(self.key,1,source,'claude',1)
        self.store.enqueue(self.key,2,other,'claude',1)
        self.assertEqual(self.store.claim()['id'],job['id']);self.assertIsNone(self.store.claim())
        self.assertEqual(self.row(1)['status'],'ready')
        def grade(path,level,created,log):
            project=Mock();project.GetUniqueId.return_value='actual-id';project.GetName.return_value='Actual project'
            created(project);self.assertEqual(self.row(1)['status'],'working')
            drt=self.root/'timeline.drt';drt.write_bytes(b'synthetic test DRT')
            return self.root,dict(status='complete',project_id='actual-id',project='Actual project',timeline_drt=str(drt),clips=[{'warning':'review'}])
        self.assertEqual(run_worker(job['id'],self.store.directory,agent=Mock(return_value='checked'),grade=grade),0)
        self.assertEqual(self.store.job(job['id'])['details']['warnings'],1)
        self.assertEqual(self.store.claim()['scene'],2)

    def test_failure_after_project_creation_preserves_evidence(self):
        source=self.video('s01/S1_2D_2K.mov');job=self.store.enqueue(self.key,1,source,'codex',1);self.store.claim()
        def grade(path,level,created,log):
            project=Mock();project.GetUniqueId.return_value='preserved';project.GetName.return_value='Preserved';created(project)
            raise RuntimeError('render failed')
        self.assertEqual(run_worker(job['id'],self.store.directory,agent=Mock(return_value='checked'),grade=grade),1)
        self.assertIsNone(self.row(1)['project']);self.assertEqual(self.row(1)['status'],'ready')
        self.assertEqual(self.row(1)['job']['details']['project']['id'],'preserved');self.assertEqual(self.row(1)['job']['phase'],'failed')

    def test_failed_ai_or_changed_source_never_runs_grade(self):
        source=self.video('s01/S1_2D_2K.mov');job=self.store.enqueue(self.key,1,source,'codex',1);self.store.claim();grade=Mock()
        self.assertEqual(run_worker(job['id'],self.store.directory,agent=Mock(side_effect=RuntimeError('login required')),grade=grade),1)
        grade.assert_not_called();self.assertEqual(self.row(1)['status'],'ready')
        job=self.store.enqueue(self.key,1,source,'codex',1);self.store.claim();source.write_bytes(b'changed')
        agent=Mock();self.assertEqual(run_worker(job['id'],self.store.directory,agent=agent,grade=grade),1)
        agent.assert_not_called();grade.assert_not_called()

    def test_process_lock_prevents_parallel_resolve_access(self):
        with exclusive(self.root/'worker.lock'):
            with self.assertRaises(RuntimeError):
                with exclusive(self.root/'worker.lock'):pass

    def test_provider_dispatch_is_structured_and_uses_no_approval_bypass(self):
        source=self.video('s01/S1_2D_2K.mov');work=self.root/'agent';work.mkdir()
        for engine in ('codex','claude'):
            def run(args,**kwargs):
                self.assertEqual(json.loads(kwargs['input'].split('\n',1)[1])['source'],str(source));self.assertFalse(any('bypass' in a for a in args))
                data=dict(ready=True,source=str(source),level=1,recovery_method='balanced',note='checked')
                if engine=='codex':Path(args[args.index('-o')+1]).write_text(json.dumps(data))
                else:self.assertEqual(args[args.index('--tools')+1],'')
                return subprocess.CompletedProcess(args,0,json.dumps({'structured_output':data}),'')
            with patch('resolve_cut_tool.web_jobs.provider_command',return_value=['test.exe']),patch('resolve_cut_tool.web_jobs.subprocess.run',side_effect=run):
                self.assertEqual(validate_dispatch(engine,source,1,work),'checked')


class HttpTests(unittest.TestCase):
    def test_theme_bootstrap_is_public_but_still_checks_request_host(self):
        status,body,headers=self.request('/theme.js',auth=False)
        self.assertEqual(status,200);self.assertIn(b'resolve-cut-theme',body)
        self.assertIn('javascript',headers['Content-Type'])
        self.assertEqual(self.request('/theme.js',headers={'Origin':'https://foreign.invalid'},auth=False)[0],403)
        self.assertEqual(self.request('/api/projects',auth=False)[0],403)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.app=Application(self.root/'state');self.server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.app))
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.url='http://127.0.0.1:'+str(self.server.server_port)

    def request(self,path,body=None,headers=None,auth=True):
        h={'X-ResolveCut-Token':self.app.token} if auth else {}
        if body is not None:h['Content-Type']='application/json'
        h.update(headers or {})
        req=urllib.request.Request(self.url+path,data=json.dumps(body).encode() if body is not None else None,headers=h)
        try:
            with urllib.request.urlopen(req) as response:return response.status,response.read(),response.headers
        except urllib.error.HTTPError as exc:return exc.code,exc.read(),exc.headers

    def test_local_host_origin_and_csrf_guards(self):
        self.assertEqual(self.request('/api/projects',auth=False)[0],403)
        self.assertEqual(self.request('/health',headers={'Host':'evil.example'})[0],403)
        self.assertEqual(self.request('/api/projects',{},headers={'Origin':'https://evil.example'})[0],403)
        status,body,headers=self.request('/',auth=False)
        self.assertEqual(status,200);self.assertIn(self.app.token.encode(),body)
        self.assertNotIn('Access-Control-Allow-Origin',headers)
        self.assertIn("frame-ancestors 'none'",headers['Content-Security-Policy'])

    def test_http_edit_delete_and_startup_routes(self):
        library=self.root/'library';library.mkdir()
        key=self.app.store.add_project('Old',str(library))['id']
        url=f'/api/projects/{key}'
        status,body,_=self.request(url+'/update',dict(name='New',root=str(library),scene_count=7))
        self.assertEqual(status,200);self.assertEqual(json.loads(body)['name'],'New')
        with patch('resolve_cut_tool.webapp.web_startup.enable',return_value={'enabled':True}) as enable:
            self.assertEqual(self.request('/api/startup',{'enabled':True})[0],200)
            enable.assert_called_once_with(self.app.store.directory,self.server.server_port)
        self.assertEqual(self.request('/api/startup',{'enabled':'true'})[0],400)
        self.assertEqual(self.request(url+'/delete',{})[0],400)
        status,raw,_=self.request(url+'/delete-lock',dict(locked=False));self.assertEqual(status,200)
        self.assertEqual(self.request(url+'/delete',dict(unlock_token=json.loads(raw)['token']))[0],200);self.assertTrue(library.is_dir())
        self.assertEqual(self.request(url+'/state?refresh=1')[0],400)

    def test_shared_folder_connection_routes_are_local_and_project_scoped(self):
        library=self.root/'team-library';library.mkdir();(library/'S1_2D_2K.mov').write_bytes(b'fixture')
        key=self.app.store.add_project('Shared',str(library),1)['id'];base=f'/api/projects/{key}'
        self.assertEqual(self.request(base+'/team',dict(enabled=True,actor='Alice'),auth=False)[0],403)
        self.assertEqual(self.request(base+'/team',dict(enabled='true'))[0],400)
        self.assertEqual(self.request(base+'/team',dict(enabled=True,actor='Alice'))[0],200)
        state=json.loads(self.request(base+'/state?refresh=1')[1])
        self.assertTrue(state['team']['connected']);self.assertEqual(state['team']['actor'],'Alice')
        self.assertEqual(self.request(base+'/team-release',dict(job_id='missing'))[0],400)
        self.assertEqual(self.request(base+'/team',dict(enabled=False))[0],200)
        self.assertTrue((library/'.resolve-cut-team/state.json').is_file())

    def test_http_task_reset_requires_token_and_current_revision_and_preserves_files(self):
        library=self.root/'reset-library';library.mkdir();source=library/'S1_2D_2K.mov';source.write_bytes(b'fixture')
        key=self.app.store.add_project('Reset',str(library),1)['id'];base=f'/api/projects/{key}'
        row=json.loads(self.request(base+'/state?refresh=1')[1])['scenes'][0]
        self.assertEqual(self.request(base+'/scenes/1/reset',dict(expected_version=row['work_revision']),auth=False)[0],403)
        self.assertEqual(self.request(base+'/scenes/1/reset',dict(expected_version='stale'))[0],400)
        status,body,_=self.request(base+'/scenes/1/reset',dict(expected_version=row['work_revision']))
        self.assertEqual(status,200);self.assertFalse(json.loads(body)['files_deleted']);self.assertTrue(source.is_file())
        row=json.loads(self.request(base+'/state?refresh=1')[1])['scenes'][0]
        self.app.store.enqueue(key,1,source,'codex',1)
        self.assertEqual(self.request(base+'/scenes/1/reset',dict(expected_version=row['work_revision']))[0],400)

    def test_http_compare_requires_authorization_and_selected_catalog_pair(self):
        library=self.root/'comparison';library.mkdir()
        source=library/'S1_2D_2K.mov';source.write_bytes(b'fixture')
        final=library/'fin/S1_2D_4K.mp4';final.parent.mkdir();final.write_bytes(b'fixture')
        key=self.app.store.add_project('Compare',str(library),1)['id']
        from .comparison import selected_pair
        submit(self.app.store,key,1)
        row=scan(self.app.store,key)['scenes'][0]
        body=dict(source_id=row['sources'][0]['id'],source_revision=row['sources'][0]['revision'],
                  final_id=row['finals'][0]['id'],final_revision=row['finals'][0]['revision'])
        route=f'/api/projects/{key}/scenes/1/compare'
        with patch('resolve_cut_tool.comparison_player.ensure_player'),patch('resolve_cut_tool.comparison.subprocess.Popen') as launch:
            launch.return_value.pid=123
            self.assertEqual(self.request(route,body,auth=False)[0],403)
            self.assertEqual(self.request(route,body,headers={'Origin':'https://evil.example'})[0],403)
            self.assertEqual(self.request(route,dict(body,source_id='unknown'))[0],400)
            launch.assert_not_called()
            status,result,_=self.request(route,body)
            self.assertEqual(status,202);self.assertTrue(json.loads(result)['opening'])
            self.assertEqual(launch.call_args.args[0][-2:],[str(source),str(final)])
            self.assertIsNone(launch.call_args.kwargs.get('shell'))
            self.assertEqual(launch.call_args.kwargs['env']['PYINSTALLER_RESET_ENVIRONMENT'],'1')
            final.unlink()
            self.assertEqual(self.request(route,body)[0],400)
            self.assertEqual(launch.call_count,1)

    def test_http_pause_and_folder_open_require_local_authorization(self):
        from .web_control import get
        library=self.root/'progress-library';library.mkdir();source=library/'S1_2D_2K.mov';source.write_bytes(b'fixture')
        key=self.app.store.add_project('Progress',str(library),1)['id'];base=f'/api/projects/{key}/scenes/1'
        job=self.app.store.enqueue(key,1,source,'codex',1)
        body=dict(job_id=job['id'],paused=True)
        self.assertEqual(self.request(base+'/pause',body,auth=False)[0],403)
        self.assertEqual(self.request(base+'/pause',body)[0],200)
        self.assertTrue(get(self.app.store,job['id'])['requested'])
        self.assertEqual(self.request(base+'/open-result',{})[0],400)
        folder=library/'drt/one';folder.mkdir(parents=True)
        (folder/'analysis.json').write_text(json.dumps(dict(metadata=dict(source=str(source)))))
        with patch('os.startfile',create=True) as start:
            self.assertEqual(self.request(base+'/open-result',{},auth=False)[0],403)
            self.assertEqual(self.request(base+'/open-result',{})[0],200)
        start.assert_called_once_with(str(folder),'explore')

    def test_explicit_review_request_http_authentication_versions_and_cancellation(self):
        library=self.root/'review';library.mkdir();(library/'S1_2D_2K.mov').write_bytes(b'original')
        fin=library/'fin';fin.mkdir();(fin/'S1_2D_4K.mov').write_bytes(b'final')
        key=self.app.store.add_project('Review',str(library),1)['id'];base=f'/api/projects/{key}'
        def row():return json.loads(self.request(base+'/state?refresh=1')[1])['scenes'][0]
        current=row();request=dict(requested=True,revision=current['revision'],expected_version=0,work_revision=current['work_revision'])
        approval=dict(approved=True,asset_id=current['finals'][0]['id'],revision=current['revision'],expected_version=0)
        self.assertEqual(self.request(base+'/scenes/1/approve',approval)[0],400)
        route=base+'/scenes/1/review-request'
        self.assertEqual(self.request(route,request,auth=False)[0],403)
        self.assertEqual(self.request(route,{**request,'requested':'true'})[0],400)
        self.assertEqual(self.request(route,request)[0],200);self.assertEqual(row()['status'],'review')
        self.assertEqual(self.request(route,request)[0],400)
        self.assertEqual(self.request(base+'/scenes/1/approve',{**approval,'review_version':0})[0],400)
        self.assertEqual(self.request(base+'/scenes/1/approve',{**approval,'review_version':1})[0],200)
        self.assertEqual(self.request(route,{**request,'requested':False,'expected_version':1})[0],400)

    def test_http_project_state_approval_queue_and_thumbnail(self):
        library=self.root/'library';scene=library/'s01';scene.mkdir(parents=True)
        source=scene/'S1_2D_2K.mp4'
        subprocess.run([program('ffmpeg'),'-v','error','-f','lavfi','-i','color=blue:s=64x36:r=24:d=0.5','-c:v','libx264',str(source)],check=True,capture_output=True)
        final=scene/'fin/S1_2D_4K.mov';final.parent.mkdir();final.write_bytes(b'placeholder final - no render test')
        status,body,_=self.request('/api/projects',{'name':'<script>local</script>','root':str(library),'scene_count':2})
        self.assertEqual(status,201);key=json.loads(body)['id'];url=f'/api/projects/{key}'
        state=json.loads(self.request(url+'/state')[1]);row=state['scenes'][0]
        self.assertEqual([r['status'] for r in state['scenes']],['complete','missing'])
        status,body,_=self.request(url+'/thumb/'+row['sources'][0]['id'])
        self.assertEqual(status,200)
        from PIL import Image
        self.assertEqual(Image.open(io.BytesIO(body)).size,(384,216))
        self.assertEqual(self.request(url+'/thumb/'+'0'*64)[0],400)
        self.assertEqual(self.request(url+'/scenes/1/approve',{'approved':'false'})[0],400)
        submit(self.app.store,key,1)
        self.assertEqual(self.request(url+'/scenes/1/approve',{'approved':True,'asset_id':row['finals'][0]['id'],'revision':row['revision']})[0],200)
        self.assertEqual(self.request(url+'/scenes/1/run',{'engine':'codex','source_id':row['sources'][0]['id'],'level':1})[0],400)
        self.assertEqual(self.request(url+'/scenes/1/approve',{'approved':False,'asset_id':row['finals'][0]['id'],'revision':row['revision']})[0],200)
        current=json.loads(self.request(url+'/state?refresh=1')[1])['scenes'][0]
        self.assertEqual(self.request(url+'/scenes/1/rework',dict(revision=current['revision'],expected_version=current['review_request_version'],work_revision=current['work_revision']))[0],200)
        with patch('resolve_cut_tool.webapp.provider_command',return_value='test.exe'):
            status,body,_=self.request(url+'/scenes/1/run',{'engine':'codex','source_id':row['sources'][0]['id'],'level':1})
        self.assertEqual(status,202);self.assertEqual(json.loads(body)['phase'],'queued')
        self.assertEqual(self.request('/api/shutdown',{})[0],400)


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.exe=self.root/'한글 app/ResolveCutWeb.exe';self.exe.parent.mkdir()
        image=bytearray(256);image[:2]=b'MZ';struct.pack_into('<I',image,0x3c,128);image[128:132]=b'PE\0\0';struct.pack_into('<H',image,128+4+20+68,2)
        self.exe.write_bytes(image);self.values={}
        patches=[patch.object(web_startup,'supported',return_value=True),patch.object(web_startup,'launcher',return_value=self.exe),
                 patch.object(web_startup,'registration_path',return_value=self.root/'registration.json'),
                 patch.object(web_startup,'read_run',side_effect=lambda:self.values.get('command')),
                 patch.object(web_startup,'write_run',side_effect=lambda command:self.values.update(command=command)),
                 patch.object(web_startup,'delete_run',side_effect=lambda:self.values.pop('command',None))]
        for item in patches:item.start();self.addCleanup(item.stop)

    def test_windowless_pe_detection_and_owned_logon_registration(self):
        self.assertTrue(web_startup.windowless(self.exe))
        console=bytearray(self.exe.read_bytes());struct.pack_into('<H',console,128+4+20+68,3)
        other=self.root/'console.exe';other.write_bytes(console);self.assertFalse(web_startup.windowless(other))
        data=self.root/'data & local'
        self.assertTrue(web_startup.enable(data)['enabled'])
        record=web_startup.read_registration();self.assertEqual(record['argv'],[str(self.exe),'web','--port','8970','--data-dir',str(data)])
        self.assertEqual(self.values['command'],subprocess.list2cmdline(record['argv']))
        self.assertNotIn('--open',record['argv'])
        self.assertTrue(web_startup.enable(data)['enabled']);self.assertFalse(web_startup.disable()['enabled'])
        self.assertTrue(data.exists());self.assertTrue(self.exe.exists())

    def test_unrelated_registration_is_never_replaced_or_removed(self):
        self.values['command']='some-other-application.exe'
        with self.assertRaises(ValueError):web_startup.enable(self.root/'data')
        with self.assertRaises(ValueError):web_startup.disable()
        self.assertEqual(self.values['command'],'some-other-application.exe')

    def test_missing_executable_is_detected_and_start_now_uses_no_shell(self):
        web_startup.enable(self.root/'data')
        with patch.object(web_startup.subprocess,'Popen') as start:
            start.return_value.pid=42;self.assertEqual(web_startup.start_now(),42)
            self.assertFalse(start.call_args.kwargs.get('shell',False))
            self.assertEqual(start.call_args.args[0][0],str(self.exe))
        self.exe.unlink();self.assertFalse(web_startup.status()['enabled']);self.assertTrue(web_startup.status()['registered'])
