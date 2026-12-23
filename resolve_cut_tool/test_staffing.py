from .test_review_requests import submit
import json
import multiprocessing
import tempfile
import unittest
from pathlib import Path
from . import staffing,team_sync
from .web_catalog import Store,scan,approve


def competing_assignment(directory,key,member,barrier,queue):
    store=Store(directory);barrier.wait()
    try:staffing.assign(store,key,1,member,0);queue.put('saved')
    except ValueError:queue.put('conflict')


class StaffingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.library=self.root/'shared';self.library.mkdir()
        for scene in ('1','83a','96_1'):
            source=self.library/f'S#{scene}/S{scene}_2D_2K.mov';source.parent.mkdir();source.write_bytes(b'synthetic media')
        self.a=Store(self.root/'a');self.b=Store(self.root/'b')
        self.ka=self.a.add_project('Project',str(self.library))['id'];self.kb=self.b.add_project('Peer',str(self.library))['id']

    def roster(self):return staffing.save_members(self.a,self.ka,[dict(name='하늘'),dict(name='보라')],0)

    def row(self,number=1,store=None,key=None):return next(r for r in scan(store or self.a,key or self.ka)['scenes'] if r['number']==number)

    def test_member_rename_retains_id_and_assigned_member_cannot_be_removed(self):
        doc=self.roster();member=doc['members'][0]
        staffing.assign(self.a,self.ka,'S#83a',member['id'],0)
        updated=[{**m,'name':'하늘 수정'} if m['id']==member['id'] else m for m in doc['members']]
        staffing.save_members(self.a,self.ka,updated,1)
        self.assertEqual(self.row('83a')['assignee']['name'],'하늘 수정')
        self.assertEqual(self.row('83a')['assignee']['member_id'],member['id'])
        with self.assertRaises(ValueError):staffing.save_members(self.a,self.ka,[doc['members'][1]],2)
        staffing.assign(self.a,self.ka,'83a',None,1)
        staffing.save_members(self.a,self.ka,[doc['members'][1]],2)
        self.assertIsNone(self.row('83a')['assignee']['member_id'])
        self.assertEqual(self.row('83a')['assignee']['version'],2)

    def test_shared_roster_assignments_independent_scenes_and_conflicts(self):
        doc=self.roster();first,second=[m['id'] for m in doc['members']]
        team_sync.configure(self.a,self.ka,True,'PC A');team_sync.configure(self.b,self.kb,True,'PC B')
        self.assertEqual(scan(self.b,self.kb)['staffing']['members'],doc['members'])
        staffing.assign(self.a,self.ka,1,first,0);staffing.assign(self.b,self.kb,'96_1',second,0)
        self.assertEqual(self.row(1,self.b,self.kb)['assignee']['name'],'하늘')
        self.assertEqual(self.row('96_1')['assignee']['name'],'보라')
        with self.assertRaises(ValueError):staffing.assign(self.b,self.kb,1,second,0)
        staffing.save_members(self.b,self.kb,[{**m,'name':'변경'} if m['id']==second else m for m in doc['members']],1)
        with self.assertRaises(ValueError):staffing.save_members(self.a,self.ka,doc['members'],1)
        self.assertEqual(self.row('96_1')['assignee']['name'],'변경')

    def test_joining_pristine_shared_roster_keeps_local_members(self):
        team_sync.configure(self.b,self.kb,True,'B')
        doc=self.roster();team_sync.configure(self.a,self.ka,True,'A')
        self.assertEqual(scan(self.b,self.kb)['staffing']['members'],doc['members'])
        self.assertEqual(scan(self.a,self.ka)['staffing']['members'],doc['members'])

    def test_offline_readonly_cache_and_disconnect_preserves_staff(self):
        doc=self.roster();team_sync.configure(self.a,self.ka,True,'A')
        staffing.assign(self.a,self.ka,1,doc['members'][0]['id'],0);self.row()
        state=self.library/team_sync.FOLDER/'state.json';held=state.with_suffix('.hold');state.rename(held)
        try:
            row=self.row();self.assertFalse(row['assignee']['available']);self.assertEqual(row['assignee']['name'],'하늘')
            with self.assertRaises(OSError):staffing.assign(self.a,self.ka,1,None,1)
        finally:held.rename(state)
        team_sync.configure(self.a,self.ka,False)
        self.assertEqual(self.row()['assignee']['name'],'하늘');self.assertFalse(scan(self.a,self.ka)['staffing']['shared'])

    def test_assignments_do_not_change_confirmations_jobs_or_locks(self):
        final=self.library/'S#1/fin/S1_2D_4K.mov';final.parent.mkdir();final.write_bytes(b'final fixture')
        doc=self.roster();team_sync.configure(self.a,self.ka,True,'A');row=self.row()
        submit(self.a,self.ka,1)
        approve(self.a,self.ka,1,row['finals'][0]['id'],row['revision'],True,expected_version=0)
        before=team_sync.snapshot(self.a,self.ka)
        staffing.assign(self.a,self.ka,1,doc['members'][0]['id'],0)
        after=team_sync.snapshot(self.a,self.ka)
        self.assertEqual(before['approvals'],after['approvals']);self.assertEqual(before['jobs'],after['jobs']);self.assertTrue(self.row()['approved'])
        source=self.library/'S#1/S1_2D_2K.mov';job=self.a.enqueue(self.ka,1,source,'codex',1)
        self.assertEqual(team_sync.snapshot(self.a,self.ka)['staffing']['members'],doc['members'])
        self.a.update_job(job['id'],'failed',error='fixture')

    def test_names_validation_and_project_root_isolation(self):
        for members in ([dict(name='')],[dict(name='A'),dict(name='a')],[dict(name='a\nb')]):
            with self.assertRaises(ValueError):staffing.save_members(self.a,self.ka,members,0)
        doc=self.roster();staffing.assign(self.a,self.ka,1,doc['members'][0]['id'],0)
        other=self.root/'other-root';other.mkdir();self.a.edit_project(self.ka,'Moved',str(other))
        self.assertEqual(staffing.local(self.a,self.ka)['members'],[])
        self.a.edit_project(self.ka,'Restored',str(self.library));self.assertEqual(self.row()['assignee']['name'],'하늘')
        self.assertEqual(scan(self.b,self.kb)['staffing']['members'],[])

    def test_assigned_variant_remains_visible_after_source_folder_removed(self):
        doc=self.roster();staffing.assign(self.a,self.ka,'83a',doc['members'][0]['id'],0)
        source=self.library/'S#83a/S83a_2D_2K.mov';source.unlink();source.parent.rmdir()
        row=self.row('83a');self.assertEqual(row['status'],'missing');self.assertEqual(row['assignee']['name'],'하늘')
        staffing.assign(self.a,self.ka,'83a',None,1)
        staffing.save_members(self.a,self.ka,[],1)

    def test_two_local_processes_do_not_lose_assignment_update(self):
        member=self.roster()['members'][0]['id'];context=multiprocessing.get_context('spawn');barrier=context.Barrier(2);queue=context.Queue()
        processes=[context.Process(target=competing_assignment,args=(str(self.a.directory),self.ka,member,barrier,queue)) for _ in range(2)]
        for process in processes:process.start()
        for process in processes:process.join(20);self.assertEqual(process.exitcode,0)
        self.assertEqual(sorted(queue.get(timeout=5) for _ in processes),['conflict','saved']);self.assertEqual(self.row()['assignee']['version'],1)

    def test_http_member_and_scene_assignee_without_starting_work(self):
        import threading,urllib.request,urllib.error
        from http.server import ThreadingHTTPServer
        from .webapp import Application,make_handler
        from .lan_share import public_catalog
        app=Application(self.root/'http');key=app.store.add_project('HTTP',str(self.library))['id'];self.addCleanup(app.sharing.stop)
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(app));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        def request(path,body=None):
            req=urllib.request.Request(f'http://127.0.0.1:{server.server_port}'+path,data=json.dumps(body).encode() if body is not None else None,headers={'X-ResolveCut-Token':app.token,'Content-Type':'application/json'})
            try:
                with urllib.request.urlopen(req) as response:return response.status,json.load(response)
            except urllib.error.HTTPError as exc:return exc.code,json.load(exc)
        base=f'/api/projects/{key}'
        self.assertEqual(request(base+'/members',dict(members=[dict(name='담당 A')],expected_version=0))[0],200)
        roster=request(base+'/state?refresh=1')[1]['staffing'];member=roster['members'][0]['id']
        payload=dict(member_id=member,expected_version=0)
        self.assertEqual(request(base+'/scenes/83a/assignee',payload)[0],200)
        self.assertEqual(request(base+'/scenes/83a/assignee',payload)[0],400)
        catalog=app.catalog(key,fresh=True);row=next(r for r in public_catalog(catalog)['scenes'] if r['number']=='83a')
        self.assertEqual(row['assignee']['name'],'담당 A');self.assertEqual(app.store.jobs(),[])
