import shutil
import subprocess
import unittest
from pathlib import Path


class ChatUI(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'),'Node is needed only for the no-window DOM test')
    def test_dialog_opens_sends_and_reviews_actions_without_a_browser(self):
        script=r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
class Node{constructor(){this.children=[];this.open=false;this.textContent='';this.value='';this.scrollHeight=0;this.scrollTop=0;this.clientHeight=0;}append(...v){this.children.push(...v);}replaceChildren(...v){this.children=v;}showModal(){this.open=true;}close(){this.open=false;}addEventListener(){} }
const nodes=new Map(),$=id=>{if(!nodes.has(id))nodes.set(id,new Node());return nodes.get(id);};
const action={kind:'run',level:1,recovery_method:'balanced'};
const state={id:'chat1',engine:'claude',status:'idle',messages:[],start_lock:{locked:false,required:false,revision:'r'}};
const calls=[];
const env={console,$,el:(t,c,text)=>{const n=new Node();n.textContent=text;return n;},setTimeout:()=>1,clearTimeout:()=>{},phaseLabels:{},toast:()=>{},refresh:async()=>{},api:async(path,body)=>{calls.push([path,body]);if(path.endsWith('/send'))state.messages=[{id:'m',role:'assistant',text:'reply',status:'complete',action}];return {...state};}};
vm.createContext(env);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),env);
(async()=>{
 await env.openSceneChat('project',1,'claude',{level:1,recovery_method:'balanced'});
 assert($('chat-dialog').open);assert.equal(calls.filter(([p,b])=>b!==undefined).length,1);assert(calls[0][0].endsWith('/chat'));
 $('chat-input').value='start';await $('chat-form').onsubmit({preventDefault(){}});
 assert(calls.some(([p,b])=>p.endsWith('/send')&&b.text==='start'));assert.equal($('chat-input').value,'');
 function find(n,text){if(n.textContent===text)return n;for(const c of n.children){const found=find(c,text);if(found)return found;}}
 const execute=find($('chat-messages'),'이 제안 실행');assert(execute&&!execute.disabled);
 await execute.onclick();assert(calls.some(([p,b])=>p.endsWith('/execute')&&b.message_id==='m'));
 state.start_lock={locked:true,required:true,can_toggle:true,revision:'r2'};
 env.drawSceneChat({...state});assert(find($('chat-messages'),'작업 잠금 해제 후 제안 실행').disabled);
 assert(!$('chat-send').disabled);assert(!$('chat-unlock').hidden);
})().catch(e=>{console.error(e);process.exitCode=1;});
'''
        path=Path(__file__).with_name('web_assets')/'chat.js'
        result=subprocess.run([shutil.which('node'),'-e',script,str(path)],capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr)
