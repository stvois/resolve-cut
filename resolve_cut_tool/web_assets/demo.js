'use strict';
// Demo transport never uses /run, /chat, a provider, or a Resolve job.
let demoKey=null,demoState=null,demoTimer=null,demoSaveAt=0,demoEpoch=0,demoLoading=false;
function setupProjectMode(project){
 const mode=$('project-mode');mode.value=project?.demo?'demo':'normal';mode.disabled=!!project;
 $('demo-fps').value=project?.demo_fps||30;projectModeChanged();
}
function projectModeChanged(){
 const demo=$('project-mode').value==='demo';$('demo-setup-help').hidden=!demo;$('demo-fps-label').hidden=!demo;
 $('demo-fps').disabled=!demo||!!editing;
 const name=$('project-form').elements.name;if(demo&&!name.value)name.value='Resolve Cut 시연';
}
$('project-mode').onchange=projectModeChanged;
function demoVideos(){return [$('demo-claude'),$('demo-resolve')];}
function demoMaster(){const videos=demoVideos();return videos.reduce((a,b)=>(b.duration||0)>(a.duration||0)?b:a);}
function demoPosition(){return Math.min(demoState?.duration||0,demoMaster().currentTime||0);}
function demoSeek(position){
 const playing=!demoMaster().paused;
 for(const video of demoVideos())if(Number.isFinite(video.duration))video.currentTime=Math.max(0,Math.min(position,video.duration-.02));
 if(playing)for(const video of demoVideos())if(position<video.duration-.03)video.play().catch(e=>$('demo-error').textContent=e.message);
}
async function demoPost(body){return api(`/api/projects/${demoKey}/demo`,body);}
function demoMessage(text,role){const box=el('article','chat-message '+role);box.append(el('strong','sub',role==='user'?'나':'시연 안내 · 실제 AI 응답 아님'),el('div','chat-text',text));return box;}
function drawDemo(state){
 demoState=state;const ready=state.phase==='ready',preparing=state.phase==='preparing';
 $('demo-status').textContent=ready?`준비 완료 · ${state.fps}fps · ${duration(state.duration)} · 녹화 시퀀스 재생`:preparing?`브라우저용 영상 준비 중 · ${state.track==='resolve'?'Resolve 기록':'앱 기록'}${state.total?' · '+state.done+'/'+state.total+'프레임':''}`:state.error||'시연 영상 준비 대기';
 $('demo-prepare').hidden=ready||preparing;$('demo-stop-prepare').hidden=!preparing;
 $('demo-send').disabled=!ready;
 for(const id of ['demo-play','demo-restart','demo-seek'])$(id).disabled=!ready||!state.playback.text;
 $('demo-messages').replaceChildren();
 if(state.playback.text){$('demo-messages').append(demoMessage(state.playback.text,'user'),demoMessage('저장된 S56_2 분석·보정 과정을 재생합니다. 앱·스코프와 Resolve 기록을 전환하거나 나란히 볼 수 있습니다. 새 보정·AI 호출·DRT 생성은 하지 않습니다.','assistant'));}
 else $('demo-messages').append(el('p','sub','아래에 시작 메시지가 준비되어 있습니다. 보내기를 누르면 저장된 작업 과정을 재생합니다.'));
 $('demo-seek').max=state.duration||1;
}
async function openDemoChat(key,scene,engine){
 if(String(scene)!=='56_2'){toast('준비된 시연은 S56_2입니다.');return;}
 demoVideos().forEach(v=>{v.pause();v.removeAttribute('src');v.load();});clearTimeout(demoTimer);
 demoKey=key;demoState=null;demoLoading=false;const epoch=++demoEpoch;
 $('demo-title').textContent=`S56_2 · Claude 시작 시연 (녹화 재생)`;
 $('demo-error').textContent='';$('demo-screen-mode').value='claude';setDemoScreen();
 $('demo-play').textContent='계속 재생';$('demo-time').textContent='';
 $('demo-dialog').showModal();
 try{const state=await demoPost({action:'prepare'});if(epoch!==demoEpoch)return;drawDemo(state);$('demo-input').value=state.playback.text||state.prefill;pollDemo(epoch);}catch(error){$('demo-error').textContent=error.message;}
}
async function pollDemo(epoch){
 if(epoch!==demoEpoch||!$('demo-dialog').open)return;
 try{const state=await api(`/api/projects/${demoKey}/demo`);if(epoch!==demoEpoch)return;drawDemo(state);
  if(state.phase==='ready'&&!demoLoading){demoLoading=true;const position=state.playback.position||0;
   for(const [track,video] of [['claude',$('demo-claude')],['resolve',$('demo-resolve')]]){
    video.onloadedmetadata=()=>{if(epoch===demoEpoch)video.currentTime=Math.min(position,Math.max(0,video.duration-.02));};
    video.src=`/api/projects/${demoKey}/demo-media/${track}?token=${encodeURIComponent(token)}`;video.load();
   }
  }
 }catch(error){$('demo-error').textContent=error.message;}
 if(epoch===demoEpoch&&$('demo-dialog').open)demoTimer=setTimeout(()=>pollDemo(epoch),1200);
}
async function playDemo(){
 const master=demoMaster();
 for(const v of demoVideos()){
  if(v!==master&&Number.isFinite(v.duration))v.currentTime=Math.min(master.currentTime,Math.max(0,v.duration-.02));
  if(!Number.isFinite(v.duration)||v.currentTime<v.duration-.03)await v.play();
 }
 $('demo-play').textContent='일시정지';
}
$('demo-form').onsubmit=async event=>{event.preventDefault();if(!demoKey)return;$('demo-error').textContent='';
 try{const state=await demoPost({action:'send',text:$('demo-input').value});drawDemo(state);demoSeek(0);await playDemo();}catch(error){$('demo-error').textContent=error.message;}
};
$('demo-play').onclick=async()=>{try{
 const master=demoMaster();if(master.paused){if(demoPosition()>=(demoState?.duration||0)-.15)demoSeek(0);await demoPost({action:'play',position:demoPosition()});await playDemo();}
 else{demoVideos().forEach(v=>v.pause());await demoPost({action:'pause',position:demoPosition()});$('demo-play').textContent='계속 재생';}
 }catch(error){$('demo-error').textContent=error.message;}};
$('demo-restart').onclick=async()=>{try{drawDemo(await demoPost({action:'restart'}));demoSeek(0);await playDemo();}catch(error){$('demo-error').textContent=error.message;}};
$('demo-seek').oninput=()=>demoSeek(Number($('demo-seek').value));
$('demo-seek').onchange=()=>demoPost({action:'position',position:demoPosition()}).catch(e=>$('demo-error').textContent=e.message);
$('demo-prepare').onclick=async()=>{try{drawDemo(await demoPost({action:'prepare'}));}catch(error){$('demo-error').textContent=error.message;}};
$('demo-stop-prepare').onclick=async()=>{try{await demoPost({action:'cancel-prepare'});}catch(error){$('demo-error').textContent=error.message;}};
function setDemoScreen(){const mode=$('demo-screen-mode').value;$('demo-frames').dataset.mode=mode;}
$('demo-screen-mode').onchange=setDemoScreen;
$('demo-close').onclick=()=>$('demo-dialog').close();
$('demo-dialog').addEventListener('close',()=>{
 clearTimeout(demoTimer);++demoEpoch;const position=demoPosition();demoVideos().forEach(v=>v.pause());
 if(demoState?.phase==='ready')demoPost({action:'pause',position}).catch(()=>{});
});
for(const video of demoVideos()){
 video.ontimeupdate=()=>{
  const master=demoMaster();if(video!==master)return;const position=demoPosition();$('demo-seek').value=position;
  $('demo-time').textContent=duration(position)+' / '+duration(demoState?.duration||0)+' · 시연 기록 재생';
  if(!master.paused){for(const other of demoVideos())if(other!==master&&position<other.duration-.05&&Math.abs(other.currentTime-position)>.3)other.currentTime=position;
   if(Date.now()-demoSaveAt>3000&&demoState?.phase==='ready'){demoSaveAt=Date.now();demoPost({action:'position',position}).catch(e=>$('demo-error').textContent=e.message);}
  }
 };
 video.onended=()=>{if(video!==demoMaster())return;demoVideos().forEach(v=>v.pause());$('demo-play').textContent='다시 재생';demoPost({action:'complete',position:demoPosition()}).then(drawDemo).catch(e=>$('demo-error').textContent=e.message);};
 video.onerror=()=>{if(video.getAttribute('src'))$('demo-error').textContent='시연 영상을 읽지 못했습니다. 루트 경로와 시퀀스·캐시 파일을 확인하고 창을 다시 여세요.';};
}

for(const track of ['claude','resolve'])$('demo-full-'+track).onclick=()=>$('demo-'+track).parentElement.requestFullscreen?.().catch(e=>$('demo-error').textContent=e.message);
