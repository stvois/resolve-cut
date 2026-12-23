from .test_review_requests import submit
import json
import ssl
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from pathlib import Path
from unittest.mock import patch
from .webapp import Application
from .web_catalog import scan,approve
from . import lan_security as security

PASSWORD='review-test-only-12345'


class LanTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.app=Application(self.root/'state')
        self.library=self.root/'PRIVATE_ROOT';self.library.mkdir()
        self.source=self.library/'S1_2D_2K.mov';self.source.write_bytes(b'local fixture')
        self.final=self.library/'fin/S1_2D_4K.mov';self.final.parent.mkdir();self.final.write_bytes(b'local 4k fixture')
        self.project=self.app.store.add_project('Visible project',str(self.library),1);self.key=self.project['id']
        other=self.root/'other';other.mkdir();self.other=self.app.store.add_project('Secret project',str(other),1)
        security.save_user(self.app.store,'reviewer',PASSWORD,'reviewer',[self.key])
        security.save_user(self.app.store,'viewer',PASSWORD,'viewer',[self.key])
        with patch('resolve_cut_tool.lan_security.addresses',return_value=['127.0.0.1']):self.app.sharing.start(0)
        self.addCleanup(self.app.sharing.stop)
        self.url='https://127.0.0.1:'+str(self.app.sharing.server.server_port)
        self.context=ssl.create_default_context(cafile=str(self.app.store.directory/'lan/certificate.pem'))

    def request(self,path,body=None,auth=None,headers=None):
        h=dict(headers or {})
        if auth:h.update(Cookie=auth['cookie'],**{'X-CSRF-Token':auth['csrf']})
        if body is not None:h['Content-Type']='application/json'
        req=urllib.request.Request(self.url+path,data=json.dumps(body).encode() if body is not None else None,headers=h)
        try:
            with urllib.request.urlopen(req,context=self.context,timeout=15) as response:return response.status,response.read(),response.headers
        except urllib.error.HTTPError as exc:return exc.code,exc.read(),exc.headers

    def login(self,username='reviewer'):
        status,data,headers=self.request('/api/login',dict(username=username,password=PASSWORD))
        self.assertEqual(status,200);result=json.loads(data);result['cookie']=headers['Set-Cookie'].split(';',1)[0]
        return result,headers

    def row(self,auth):return json.loads(self.request(f'/api/projects/{self.key}/state',auth=auth)[1])['scenes'][0]

    def test_https_login_cookie_and_password_storage(self):
        self.assertEqual(self.request('/api/projects')[0],401)
        user,headers=self.login()
        for flag in ('Secure','HttpOnly','SameSite=Strict'):self.assertIn(flag,headers['Set-Cookie'])
        encoded=self.app.store.query('SELECT password FROM lan_users WHERE username=?',('reviewer',),one=True)['password']
        self.assertNotEqual(encoded,PASSWORD);self.assertTrue(security.check_password(PASSWORD,encoded))
        self.assertEqual(json.loads(self.request('/api/session',auth=user)[1])['role'],'reviewer')

    def test_project_scoping_and_no_private_paths_or_control_api(self):
        user,_=self.login()
        projects=json.loads(self.request('/api/projects',auth=user)[1])['projects']
        self.assertEqual(projects,[{'id':self.key,'name':'Visible project'}])
        body=self.request(f'/api/projects/{self.key}/state',auth=user)[1]
        self.assertNotIn(str(self.library).encode(),body);self.assertNotIn(b'"path"',body)
        self.assertNotIn(b'"root"',body);self.assertNotIn(b'"details"',body)
        self.assertEqual(self.request(f'/api/projects/{self.other["id"]}/state',auth=user)[0],403)
        self.assertEqual(self.request(f'/api/projects/{self.other["id"]}/thumb/'+('0'*64),auth=user)[0],403)
        for path in ('/api/startup','/api/lan','/app.js','/lan/private-key.pem'):
            self.assertEqual(self.request(path,auth=user)[0],404)
        for path in (f'/api/projects/{self.key}/scenes/1/run',f'/api/projects/{self.key}/scenes/1/reset',f'/api/projects/{self.key}/scenes/1/pause',f'/api/projects/{self.key}/scenes/1/open-result',f'/api/projects/{self.key}/scenes/1/compare',f'/api/projects/{self.key}/scenes/1/ai-lock',f'/api/projects/{self.key}/delete','/api/shutdown','/api/lan/users'):
            self.assertEqual(self.request(path,{},auth=user)[0],404)

    def test_reviewer_cannot_bypass_worker_handoff_or_submit_one(self):
        user,_=self.login();row=self.row(user)
        base=f'/api/projects/{self.key}/scenes/1'
        body=dict(asset_id=row['finals'][0]['id'],revision=row['revision'],approved=True,expected_version=0)
        self.assertEqual(row['status'],'complete')
        self.assertEqual(self.request(base+'/approve',body,auth=user)[0],409)
        self.assertEqual(self.request(base+'/approve',{**body,'approved':False},auth=user)[0],409)
        self.assertEqual(self.request(base+'/review-request',dict(requested=True),auth=user)[0],404)
        submit(self.app.store,self.key,1)
        self.assertEqual(self.request(base+'/approve',body,auth=user)[0],200)

    def test_reviewer_approval_audit_stale_conflict_and_file_change(self):
        submit(self.app.store,self.key,1)
        user,_=self.login();row=self.row(user)
        body=dict(asset_id=row['finals'][0]['id'],revision=row['revision'],approved=True,expected_version=row['confirmation_version'])
        path=f'/api/projects/{self.key}/scenes/1/approve'
        self.assertEqual(self.request(path,body,auth=user)[0],200)
        local=scan(self.app.store,self.key)['scenes'][0]
        self.assertTrue(local['approved']);self.assertEqual(local['last_confirmation']['actor'],'reviewer')
        self.assertEqual(self.request(path,{**body,'approved':False},auth=user)[0],409)
        audit=json.loads(self.request(f'/api/projects/{self.key}/audit',auth=user)[1])['events']
        self.assertEqual(len(audit),1);self.assertEqual(audit[0]['actor'],'reviewer')
        current=self.row(user);self.final.write_bytes(b'a replacement 4k file')
        changed={**body,'expected_version':current['confirmation_version']}
        self.assertEqual(self.request(path,changed,auth=user)[0],409)
        self.assertFalse(scan(self.app.store,self.key)['scenes'][0]['approved'])

    def test_viewer_cannot_confirm_and_csrf_origin_host_are_checked(self):
        viewer,_=self.login('viewer');row=self.row(viewer);path=f'/api/projects/{self.key}/scenes/1/approve'
        body=dict(asset_id=row['finals'][0]['id'],revision=row['revision'],approved=True,expected_version=0)
        self.assertEqual(self.request(path,body,auth=viewer)[0],403)
        reviewer,_=self.login()
        self.assertEqual(self.request(path,body,headers={'Cookie':reviewer['cookie']})[0],403)
        self.assertEqual(self.request(path,{**body,'expected_version':None},auth=reviewer)[0],400)
        self.assertEqual(self.request('/api/login',{},headers={'Origin':'https://evil.example'})[0],403)
        self.assertEqual(self.request('/',headers={'Host':'evil.example'})[0],403)

    def test_revoke_reset_and_logout_invalidate_sessions(self):
        user,_=self.login();security.revoke(self.app.store,'REVIEWER')
        self.assertEqual(self.request('/api/session',auth=user)[0],401)
        security.save_user(self.app.store,'reviewer',PASSWORD,'viewer',[self.key])
        user,_=self.login();self.assertEqual(user['role'],'viewer')
        security.save_user(self.app.store,'reviewer','a-different-password','reviewer',[self.key])
        self.assertEqual(self.request('/api/session',auth=user)[0],401)
        viewer,_=self.login('viewer')
        self.assertEqual(self.request('/api/logout',{},auth=viewer)[0],200)
        self.assertEqual(self.request('/api/session',auth=viewer)[0],401)

    def test_brute_force_is_rate_limited(self):
        with patch('resolve_cut_tool.lan_security.login',return_value=None):
            for _ in range(8):self.assertEqual(self.request('/api/login',dict(username='wrong',password='wrong'))[0],401)
            self.assertEqual(self.request('/api/login',dict(username='wrong',password='wrong'))[0],429)

    def test_password_reset_during_login_cannot_create_an_old_password_session(self):
        def checked(*args):
            security.save_user(self.app.store,'reviewer','a-new-password-1234','reviewer',[self.key])
            return True
        with patch('resolve_cut_tool.lan_security.check_password',side_effect=checked):
            self.assertIsNone(security.login(self.app.store,'reviewer',PASSWORD))

    def test_local_change_conflicts_with_stale_remote_page(self):
        user,_=self.login();row=self.row(user)
        submit(self.app.store,self.key,1)
        approve(self.app.store,self.key,1,row['finals'][0]['id'],row['revision'],True,expected_version=0)
        body=dict(asset_id=row['finals'][0]['id'],revision=row['revision'],approved=False,expected_version=0)
        self.assertEqual(self.request(f'/api/projects/{self.key}/scenes/1/approve',body,auth=user)[0],409)

    def test_certificate_reused_and_firewall_is_narrow(self):
        _,fingerprint=security.certificate(self.app.store.directory/'lan',['127.0.0.1'])
        self.assertEqual(fingerprint,self.app.sharing.fingerprint)
        script=security.firewall_script(self.root/'firewall',self.root/'Program & Test/app.exe',8971).read_text(encoding='utf-8-sig')
        self.assertIn('-RemoteAddress LocalSubnet',script);self.assertIn('-Profile Private',script)
        self.assertIn('-Program $taskProgram',script);self.assertNotIn('-Profile Any',script)
        self.assertIn('-EdgeTraversalPolicy Block',script)
        self.assertFalse(security.private_address('8.8.8.8'));self.assertFalse(security.private_address('100.64.0.1'))
        self.assertTrue(security.private_address('192.168.100.10'))
