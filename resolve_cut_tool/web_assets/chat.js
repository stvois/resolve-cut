'use strict';
let sceneChat=null,chatPoll=null,chatEpoch=0,chatDigest='';
async function openSceneChat(key,scene,engine,options){
 const epoch=++chatEpoch;clearTimeout(chatPoll);sceneChat={key,scene,engine,options};chatDigest='';
 $('chat-title').textContent=`S${scene} · ${engine==='claude'?'Claude':'Codex'} 채팅`;
 $('chat-error').textContent='';$('chat-messages').replaceChildren(el('p','sub','대화를 불러오는 중…'));
 $('chat-input').value='';$('chat-send').disabled=true;if(!$('chat-dialog').open)$('chat-dialog').showModal();
 try{const state=await api(`/api/projects/${key}/scenes/${scene}/chat`,{engine});if(epoch!==chatEpoch)return;sceneChat.id=state.id;drawSceneChat(state);pollSceneChat(epoch);}catch(error){$('chat-error').textContent=error.message;}
}
async function pollSceneChat(epoch){
 if(epoch!==chatEpoch||!$('chat-dialog').open||!sceneChat?.id)return;
 try{const state=await api(`/api/chats/${sceneChat.id}`);if(epoch===chatEpoch)drawSceneChat(state);}catch(error){$('chat-error').textContent=error.message;}
 if(epoch===chatEpoch&&$('chat-dialog').open)chatPoll=setTimeout(()=>pollSceneChat(epoch),1800);
}
function drawSceneChat(state){
 if(typeof updateChatMonitor==='function')updateChatMonitor(state);
 sceneChat.state=state;const busy=state.status==='thinking';$('chat-send').disabled=busy;$('chat-cancel').disabled=!busy;
 $('chat-session').textContent=(busy?'응답 작성 중 · ':'')+(state.provider_session?`유지 중인 세션 ${state.provider_session.slice(0,8)}`:'첫 메시지를 보내면 에이전트 세션이 시작됩니다.');
 const lock=state.start_lock||{};$('chat-unlock').hidden=!lock.required;$('chat-unlock').disabled=!lock.can_toggle||!lock.locked;
 $('chat-unlock').textContent=lock.active?'작업 실행 중 · 잠금 유지':lock.locked?'작업 실행 잠금 해제':'다음 작업 1회 실행 허용됨';
 const digest=JSON.stringify([state.messages,state.start_lock,state.status]);if(digest===chatDigest)return;chatDigest=digest;
 const list=$('chat-messages');const nearEnd=list.scrollHeight-list.scrollTop-list.clientHeight<100;list.replaceChildren();
 if(!state.messages.length)list.append(el('p','sub','이 씬에 대해 질문하거나 “버전2로 작업 시작해줘”라고 입력하세요. 대화와 세션은 이 PC에 저장됩니다. 실행 제안은 별도 버튼으로 확인한 뒤 시작합니다.'));
 for(const message of state.messages){
  const box=el('article','chat-message '+message.role);box.append(el('strong','sub',message.role==='user'?'나':state.engine==='claude'?'Claude':'Codex'));
  box.append(el('div','chat-text',message.text));if(['failed','cancelled','interrupted'].includes(message.status))box.append(el('small','error',message.status));
  if(message.action){
   const a=message.action;box.append(el('strong','chat-action-title',a.kind==='run'?'제안 · 새 프로젝트에서 분석·보정':`제안 · ${a.cuts.length?a.cuts.join(', ')+'번 컷':'전체 컷'} / ${a.node}번 노드 / 새 타임라인 추가 보정`));
   const detail=a.kind==='run'?`${a.level}단계 · ${a.recovery_method==='balanced'?'애니노드버전2':'애니노드버전1'}`:`Slope 배율 ${a.slope.join(' / ')}\nOffset 추가 ${a.offset.join(' / ')}\nPower 배율 ${a.power.join(' / ')}\nSaturation 배율 ${a.saturation}`;
   box.append(el('pre','chat-values',detail));
   const execute=el('button','primary',message.job_id?'실행 요청됨':lock.locked?'작업 잠금 해제 후 제안 실행':'이 제안 실행');execute.disabled=!!message.job_id||lock.locked||busy;
   execute.onclick=async()=>{execute.disabled=true;try{await api(`/api/chats/${state.id}/execute`,{message_id:message.id,lock_revision:sceneChat.state.start_lock?.revision});toast('채팅 제안을 작업 대기열에 추가했습니다.');drawSceneChat(await api(`/api/chats/${state.id}`));await refresh(true);}catch(error){$('chat-error').textContent=error.message;execute.disabled=false;}};box.append(execute);
  }
  if(message.job){const j=message.job;box.append(el('div','chat-job',`작업: ${phaseLabels[j.phase]||j.phase}${j.progress?' · '+JSON.stringify(j.progress):''}${j.cuts!==undefined?' · '+j.cuts+'컷':''}${j.warnings?' · 검토 '+j.warnings+'컷':''}`));if(j.error)box.append(el('p','error',j.error));if(j.drt)box.append(el('p','sub','DRT: '+j.drt));}
  list.append(box);
 }
 if(nearEnd||state.messages.length<=2)list.scrollTop=list.scrollHeight;
}
$('chat-form').onsubmit=async event=>{event.preventDefault();if(!sceneChat?.id)return;const text=$('chat-input').value;if(!text.trim())return;$('chat-send').disabled=true;$('chat-error').textContent='';try{const state=await api(`/api/chats/${sceneChat.id}/send`,{text,...sceneChat.options});$('chat-input').value='';drawSceneChat(state);}catch(error){$('chat-error').textContent=error.message;$('chat-send').disabled=false;}};
$('chat-input').onkeydown=event=>{if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();if(!$('chat-send').disabled)$('chat-form').requestSubmit();}};
$('chat-close').onclick=()=>$('chat-dialog').close();
$('chat-dialog').addEventListener('close',()=>{++chatEpoch;clearTimeout(chatPoll);});
$('chat-cancel').onclick=async()=>{if(!sceneChat?.id)return;try{drawSceneChat(await api(`/api/chats/${sceneChat.id}/cancel`,{}));toast('응답 중지를 요청했습니다. 실제 영상 작업의 일시정지는 씬 작업 버튼을 사용하세요.');}catch(error){$('chat-error').textContent=error.message;}};
$('chat-unlock').onclick=async()=>{if(!sceneChat?.state)return;try{drawSceneChat(await api(`/api/chats/${sceneChat.id}/unlock`,{lock_revision:sceneChat.state.start_lock.revision}));}catch(error){$('chat-error').textContent=error.message;}};
