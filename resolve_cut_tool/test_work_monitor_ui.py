import shutil
import subprocess
import unittest
from pathlib import Path


class WorkMonitorUI(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'),'Node is needed only for the no-window DOM test')
    def test_opening_monitor_only_reads_progress_and_draws_current_sample(self):
        script=r'''
const vm=require('vm'),fs=require('fs'),assert=require('assert');let draws=0;
class Node{constructor(){this.children=[];this.events={};this.hidden=false;this.open=false;}append(...v){this.children.push(...v);}replaceChildren(...v){this.children=v;}setAttribute(k,v){this[k]=v;}removeAttribute(k){delete this[k];}addEventListener(k,v){this.events[k]=v;}showModal(){this.open=true;}close(){this.open=false;this.events.close?.();}getContext(){return {fillRect(){draws++;},beginPath(){},moveTo(){},lineTo(){},stroke(){}};}}
const nodes=new Map(),$=id=>{if(!nodes.has(id))nodes.set(id,new Node());return nodes.get(id);};
const sample={histogram:Array.from({length:3},()=>Array(256).fill(1)),parade:Array.from({length:3},()=>Array(8192).fill(1)),waveform:Array(16384).fill(1)};
const state={scene:1,engine:'local',phase:'project_created',progress:{stage:'grading',done:3,total:10},elapsed_seconds:10,process_alive:true,stages:{grading:'보정'},frame:{revision:'a'.repeat(32),updated:Date.now()/1000,stage:'candidate',cut:4,frame:25,source_available:false}};
const requests=[];const env={console,$,token:'owner-token',document:{createElement(){return new Node();}},el:(t,c,text)=>{const n=new Node();n.textContent=text;return n;},setTimeout:()=>1,clearTimeout(){},phaseLabels:{project_created:'컷 분석·보정 중'},api:async(path,body)=>{assert.equal(body,undefined);requests.push(path);return path.endsWith('/scopes')?sample:state;}};
vm.createContext(env);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),env);
(async()=>{env.openWorkMonitor('job-id');await new Promise(setImmediate);assert($('work-dialog').open);assert.equal(requests.length,2);assert(draws>0);const host=$('work-monitor');assert(host.children.some(n=>String(n.textContent).includes('최종 결과 아님')));assert(host.children.some(n=>n.value===.3));$('work-dialog').close();assert(!$('work-dialog').open);assert(!requests.some(p=>p.endsWith('/run')));})().catch(e=>{console.error(e);process.exitCode=1;});
'''
        path=Path(__file__).with_name('web_assets')/'monitor.js'
        result=subprocess.run([shutil.which('node'),'-e',script,str(path)],capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr)
