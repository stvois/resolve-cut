import json
import shutil
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from . import demo
from . import test_webapp as web_tests


class DemoHTTP(unittest.TestCase):
    def setUp(self):
        self.f = web_tests.HttpTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.root = self.f.root/'library'; self.root.mkdir()
        self.scene = self.root/'s56_2'; self.scene.mkdir()
        (self.scene/'S56_2_2D_2K.mov').write_bytes(b'unchanged source')
        for name,prefix in demo.FOLDERS.values():
            folder=self.scene/name; folder.mkdir()
            for n in (1,2): (folder/(prefix+f'{n:05}.jpg')).write_bytes(b'jpg-fixture')

    def req(self,path,body=None,**kw):
        code,data,headers=self.f.request(path,body,**kw)
        return code,json.loads(data),headers

    def create(self):
        code,p,_=self.req('/api/projects',dict(name='Demo',root=str(self.root),mode='demo',demo_fps=30))
        self.assertEqual(code,201,p);self.assertTrue(p['demo']);return p['id']

    def cached(self,key):
        _,cache,spec=demo.layout(self.f.app.store.project(key));cache.mkdir(parents=True)
        for k in demo.FOLDERS:(cache/(k+'.mp4')).write_bytes(b'0123456789abcdefghij')
        (cache/'manifest.json').write_text(json.dumps(dict(source=spec,bytes={k:20 for k in demo.FOLDERS})))
        with patch('resolve_cut_tool.demo.subprocess.Popen',side_effect=AssertionError('No encoding for valid cache')):
            self.f.app.demos.prepare(key)
            self.f.app.demos.threads[key].join(timeout=4)
        state=self.f.app.demos.view(key);self.assertEqual(state['phase'],'ready',state)

    def test_registration_is_separate_from_real_project_using_same_root(self):
        normal=self.f.app.store.add_project('Real',str(self.root))
        key=self.create();self.assertNotEqual(key,normal['id'])
        self.assertNotIn('demo',self.f.app.store.project(normal['id']))
        self.assertEqual(Path(self.f.app.store.project(key)['root']),self.root.resolve())
        self.assertEqual((self.scene/'S56_2_2D_2K.mov').read_bytes(),b'unchanged source')
        self.assertEqual(self.f.app.store.jobs(),[])

    def test_demo_never_invokes_real_agent_queue_or_shared_team(self):
        key=self.create();path=f'/api/projects/{key}'
        with patch('resolve_cut_tool.webapp.provider_command',side_effect=AssertionError('Must not call provider')):
            self.assertEqual(self.req(path+'/scenes/56_2/run',dict(engine='claude'))[0],400)
            self.assertEqual(self.req(path+'/scenes/56_2/chat',dict(engine='claude'))[0],400)
        self.assertEqual(self.req(path+'/team',dict(enabled=True))[0],400)
        with self.assertRaises(ValueError):self.f.app.store.enqueue(key,'56_2',self.scene/'S56_2_2D_2K.mov','local',1)
        self.assertEqual(self.f.app.store.jobs(),[])
        self.assertEqual(self.f.app.store.query('SELECT * FROM scene_chats'),[])

    def test_authenticated_range_stream_and_send_pause_persist_without_fake_jobs(self):
        key=self.create();self.cached(key);path=f'/api/projects/{key}/demo'
        self.assertEqual(self.req(path,auth=False)[0],403)
        self.assertEqual(self.req(path,dict(action='play'))[0],400)
        _,state,_=self.req(path,dict(action='send',text='시연 시작'))
        self.assertEqual(state['playback']['status'],'playing')
        self.req(path,dict(action='pause',position=.03))
        from .webapp import Application
        reopened=Application(self.f.app.store.directory)
        self.assertEqual(reopened.demos.view(key)['playback']['position'],.03)
        self.assertEqual(reopened.demos.view(key)['phase'],'unprepared')
        media=f'/api/projects/{key}/demo-media/claude'
        self.assertEqual(self.f.request(media,auth=False)[0],403)
        status,raw,headers=self.f.request(media,headers={'Range':'bytes=2-5'})
        self.assertEqual(status,206);self.assertEqual(raw,b'2345');self.assertEqual(headers['Content-Range'],'bytes 2-5/20')
        self.assertEqual(self.f.request(media,headers={'Host':'foreign.invalid'})[0],403)
        self.assertEqual(self.f.app.store.jobs(),[])

    def test_project_move_reuses_relative_cache_and_keeps_demo_type(self):
        key=self.create();self.cached(key);new=self.f.root/'relocated';shutil.copytree(self.root,new,copy_function=shutil.copy2)
        code,p,_=self.req(f'/api/projects/{key}/update',dict(name='Moved',root=str(new),scene_count=0))
        self.assertEqual(code,200,p);self.assertTrue(p['demo'])
        with patch('resolve_cut_tool.demo.subprocess.Popen',side_effect=AssertionError('Moved cache must be reused')):
            self.f.app.demos.prepare(key);self.f.app.demos.threads[key].join(timeout=4)
        self.assertTrue(self.f.app.demos.view(key)['cached'])
        self.assertTrue(Path(self.f.app.demos.media(key,'resolve')['path']).is_relative_to(new))

    def test_missing_ambiguous_and_broken_sequences_are_not_claimed_ready(self):
        key=self.create();folder=self.scene/demo.FOLDERS['claude'][0]
        (folder/'claude_run_00002.jpg').rename(folder/'claude_run_00003.jpg')
        self.f.app.demos.prepare(key);self.f.app.demos.threads[key].join(timeout=4)
        state=self.f.app.demos.view(key);self.assertEqual(state['phase'],'failed');self.assertIn('빠진 프레임',state['error'])
        self.assertEqual(self.req(f'/api/projects/{key}/demo',dict(action='send',text='시작'))[0],400)
        other=self.root/'other/s56_2';other.parent.mkdir();shutil.copytree(self.scene,other)
        with self.assertRaisesRegex(ValueError,'여러 개'):demo.locate(self.root)

    def test_prepared_cache_alone_is_portable_without_original_jpgs(self):
        key=self.create();self.cached(key)
        new=self.f.root/'cache-only/s56_2';new.mkdir(parents=True)
        shutil.copytree(self.scene/'.resolve-cut-demo',new/'.resolve-cut-demo')
        self.req(f'/api/projects/{key}/update',dict(name='Portable demo',root=str(new.parent)))
        with patch('resolve_cut_tool.demo.subprocess.Popen',side_effect=AssertionError('Cache-only never encodes')):
            self.f.app.demos.prepare(key);self.f.app.demos.threads[key].join(timeout=4)
        self.assertTrue(self.f.app.demos.view(key)['cached'])
        self.assertEqual(self.f.app.demos.media(key,'claude')['bytes'],20)

    def test_input_bounds_and_demo_static_asset_host_guard(self):
        with self.assertRaises(ValueError):demo.fps_value(float('nan'))
        with self.assertRaises(ValueError):demo.fps_value(True)
        self.assertEqual(self.req('/api/projects',dict(name='x',root=str(self.root),mode='other'))[0],400)
        key=self.create();self.cached(key)
        path=f'/api/projects/{key}/demo'
        self.assertEqual(self.req(path,dict(action='send',text=''))[0],400)
        self.assertEqual(self.req(path,dict(action='send',text='start',position=100000))[0],400)
        self.assertEqual(self.f.request('/demo.js',auth=False)[0],200)
        self.assertEqual(self.f.request('/demo.js',auth=False,headers={'Host':'foreign.invalid'})[0],403)
        self.assertEqual(self.f.app.store.jobs(),[])


class DemoUI(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'),'Node is used for a windowless DOM check')
    def test_prefill_send_switch_seek_close_and_no_real_work_endpoints(self):
        import subprocess
        script=r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
class N{constructor(id){this.id=id;this.children=[];this.events={};this.dataset={};this.value='';this.textContent='';this.attrs={};this.currentTime=0;this.duration=id==='demo-resolve'?132.5:134.8;this.paused=true;this.open=false;this.parentElement={requestFullscreen:async()=>{}};}
 append(...v){this.children.push(...v)}replaceChildren(...v){this.children=v}pause(){this.paused=true}async play(){this.paused=false}load(){this.onloadedmetadata?.()}removeAttribute(n){delete this.attrs[n]}getAttribute(n){return this.attrs[n]}showModal(){this.open=true}addEventListener(n,f){this.events[n]=f}}
const nodes=new Map(),$=id=>{if(!nodes.has(id))nodes.set(id,new N(id));return nodes.get(id)};
const calls=[];let state={demo:true,scene:'56_2',prefill:'시연 시작 메시지',phase:'ready',fps:30,duration:134.8,playback:{status:'idle',position:0,text:''}};
const env={$ ,console,token:'owner',editing:null,el:(t,c,text)=>{const n=new N(t);n.textContent=text;return n},duration:v=>String(v),toast:()=>{},setTimeout:()=>1,clearTimeout(){},api:async(path,body)=>{calls.push([path,body]);assert(path.endsWith('/demo'));if(body?.action==='send')state.playback={status:'playing',position:0,text:body.text};if(body?.action==='pause')state.playback={...state.playback,status:'paused',position:body.position};return structuredClone(state)}};
vm.createContext(env);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),env);
(async()=>{
 await env.openDemoChat('p','56_2','claude');await new Promise(setImmediate);
 assert($('demo-dialog').open);assert.equal($('demo-input').value,'시연 시작 메시지');assert(!$('demo-send').disabled);assert($('demo-play').disabled);
 assert(!calls.some(([p,b])=>b?.action==='send'));
 await $('demo-form').onsubmit({preventDefault(){}});assert(!$('demo-claude').paused);assert(!$('demo-resolve').paused);
 $('demo-screen-mode').value='resolve';$('demo-screen-mode').onchange();assert.equal($('demo-frames').dataset.mode,'resolve');
 $('demo-seek').value='70';$('demo-seek').oninput();assert.equal($('demo-claude').currentTime,70);assert.equal($('demo-resolve').currentTime,70);
 await $('demo-play').onclick();assert($('demo-claude').paused);assert($('demo-resolve').paused);
 await $('demo-restart').onclick();assert.equal($('demo-claude').currentTime,0);assert(!$('demo-claude').paused);
 $('demo-dialog').events.close();await new Promise(setImmediate);assert($('demo-claude').paused);
 assert(!calls.some(([p])=>/\/(run|chat|execute)/.test(p)));assert(calls.some(([p,b])=>b?.action==='pause'));
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        path=Path(__file__).with_name('web_assets')/'demo.js'
        result=subprocess.run([shutil.which('node'),'-e',script,str(path)],capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr)
