'use strict';
function sceneAgentLabel(row,engine){
 if(engine==='local')return '내 컴퓨터로 시작';
 const name=engine==='claude'?'클로드':'코덱스';
 const ownsProject=!!row.project?.id&&row.job?.details?.project?.id===row.project.id;
 const modifying=ownsProject&&row.job.engine===engine&&!!(row.start_lock?.required||row.status==='working');
 return name+'로 '+(modifying?'수정':'시작');
}
function sceneActionAllowed(row,action){
 if(row.actions)return row.actions[action]===true;
 if(row.status==='complete')return action==='preview';
 if(row.status==='review'||row.status==='approved')return action==='compare';
 return true;
}
function reworkControl(row){
 const button=el('button','record','작업중으로 되돌리기');
 button.disabled=!row.sources.length||row.review_busy||['queued','running'].includes(row.preview_job?.phase)||(catalog.team?.enabled&&!catalog.team.connected);
 button.onclick=async()=>{if(!confirm(`${row.name}을 재작업중으로 되돌릴까요?\n컨펌 요청은 취소하고 기존 4K·DRT·프로젝트·기록은 보존합니다. 새 4K 결과를 저장하기 전에는 컨펌 요청할 수 없습니다.`))return;button.disabled=true;
  try{await api(`/api/projects/${selected}/scenes/${row.number}/rework`,{revision:row.revision,expected_version:row.review_request_version,work_revision:row.work_revision});filter='working';await refresh(true);toast('재작업중으로 전환했습니다. 새 4K MOV(없으면 MP4)가 감지되면 작업완료로 돌아갑니다.');}catch(error){toast(error.message);await refresh(true);}
 };return button;
}
function cancelReworkControl(row){
 const button=el('button','record','재작업 취소 → 작업완료로 되돌리기');
 button.disabled=!row.finals.length||row.review_busy||['queued','running'].includes(row.preview_job?.phase)||(catalog.team?.enabled&&!catalog.team.connected);
 button.onclick=async()=>{if(!confirm(`${row.name}의 재작업을 취소하고 작업완료로 되돌릴까요?\n기존 영상·4K·DRT·프로젝트는 그대로 유지합니다. 컨펌 요청은 다시 직접 눌러야 합니다.`))return;button.disabled=true;
  try{await api(`/api/projects/${selected}/scenes/${row.number}/cancel-rework`,{revision:row.revision,expected_version:row.review_request_version,work_revision:row.work_revision});filter='complete';await refresh(true);toast('재작업을 취소하고 작업완료로 돌아왔습니다. 필요하면 컨펌 요청을 직접 눌러주세요.');}catch(error){toast(error.message);await refresh(true);}
 };return button;
}
function sceneMatches(row,value){
 const query=value.trim().toLowerCase();if(!query)return true;
 const match=/^(?:s#?\s*|씬\s*)?([0-9]{1,4})([a-z]*(?:_[0-9]+[a-z]*)*)(?:\s*씬)?$/i.exec(query);
 if(match&&!['2d','3d','2k','4k','8k'].includes(query)){
  const id=String(Number(match[1]))+match[2].replace(/_([0-9]+)/g,(_,n)=>'_'+Number(n));
  const current=String(row.number).toLowerCase();
  return current===id||(!match[2]&&new RegExp('^'+id+'(?:[a-z]|_)').test(current));
 }
 return row.name.toLowerCase().includes(query)||(row.sources||[]).some(source=>source.name.toLowerCase().includes(query));
}

const token=document.querySelector('meta[name="resolve-cut-token"]').content;
const $=id=>document.getElementById(id);
const labels={all:'전체',ready:'작업 대기',working:'작업중',complete:'작업완료',review:'컨펌전',approved:'컨펌완료',missing:'미정',failed:'실패·중단'};
const phaseLabels={queued:'작업 대기열',agent:'요청 확인·준비 중',running:'Resolve 연결·준비 중',project_created:'컷 분석·보정 중',complete:'DRT 생성 완료',failed:'작업 실패',interrupted:'작업 중단 확인 필요'};
let projects=[],providers={},selected=null,catalog=null,filter='all',loading=false,timer,toastTimer;
let editing=null,startupState=null;
let deleteGrant=null,deleteGrantTimer=null;
function resetDeleteGrant(){
 const old=deleteGrant;deleteGrant=null;clearTimeout(deleteGrantTimer);
 if(old)api(`/api/projects/${old.projectId}/delete-lock`,{locked:true,unlock_token:old.token}).catch(()=>{});
}
function renderDeleteControls(busy=false){
 const unlocked=!!(deleteGrant&&deleteGrant.projectId===selected&&deleteGrant.expires*1000>Date.now());
 $('delete-project').hidden=!selected;$('delete-project-lock').hidden=!selected;
 $('delete-project').disabled=busy||!unlocked;$('delete-project-lock').disabled=busy;
 $('delete-project-lock').textContent=unlocked?'🔓 삭제 다시 잠금':'🔒 삭제 잠금 해제';
 $('delete-project').title=unlocked?'이 프로젝트 등록을 한 번 삭제할 수 있습니다.':'먼저 삭제 잠금을 해제하세요. 원본·DRT·Resolve 프로젝트는 보존됩니다.';
}

const teamButton=document.createElement('button');teamButton.className='secondary';teamButton.hidden=true;teamButton.textContent='공유 폴더 연결';$('refresh').before(teamButton);
const teamInfo=document.createElement('p');teamInfo.className='sub';$('root-label').after(teamInfo);
teamButton.onclick=async()=>{const key=selected;if(!key)return;const connected=catalog?.team?.enabled;let actor='';if(connected){if(!confirm('이 PC의 공유 연결을 해제할까요?\n다른 PC의 연결과 서버 기록은 유지합니다.'))return;}else{actor=prompt('공유 기록에 표시할 담당자 이름을 입력하세요.\n비워 두면 이 PC 이름을 사용합니다.','');if(actor===null)return;}teamButton.disabled=true;try{await api(`/api/projects/${key}/team`,{enabled:!connected,actor});await refresh(true);toast(connected?'이 PC의 공유 연결을 해제했습니다.':'공유 폴더에 연결했습니다. 다른 PC에서도 같은 영상 루트를 등록하고 연결하세요.');}catch(error){toast(error.message);}finally{teamButton.disabled=false;}};
const choices=new Map(),finalChoices=new Map();
function el(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;}
async function api(path,body){const response=await fetch(path,{method:body?'POST':'GET',headers:{'X-ResolveCut-Token':token,...(body?{'Content-Type':'application/json'}:{})},...(body?{body:JSON.stringify(body)}:{})});const data=await response.json();if(!response.ok)throw Error(data.error||'요청에 실패했습니다.');return data;}
function toast(message){$('toast').textContent=message;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,7000);}
function openProjectDialog(project=null){editing=project;const form=$('project-form');form.reset();if(project){form.elements.name.value=project.name;form.elements.root.value=project.root;form.elements.scene_count.value=project.scene_count;}$('project-dialog-title').textContent=project?'프로젝트 수정':'프로젝트 등록';$('save-project').textContent=project?'변경 저장':'프로젝트 등록';$('form-error').textContent='';setupProjectMode(project);$('project-dialog').showModal();}
$('add-project').onclick=()=>openProjectDialog();$('welcome-add').onclick=()=>openProjectDialog();
$('edit-project').onclick=()=>openProjectDialog(catalog?.project.id===selected?catalog.project:projects.find(p=>p.id===selected));
$('delete-project-lock').onclick=async()=>{const key=selected;if(!key)return;
 if(deleteGrant?.projectId===key){resetDeleteGrant();renderDeleteControls();return;}
 $('delete-project-lock').disabled=true;
 try{const grant=await api(`/api/projects/${key}/delete-lock`,{locked:false});
  if(selected!==key){await api(`/api/projects/${key}/delete-lock`,{locked:true,unlock_token:grant.token});return;}
  deleteGrant={projectId:key,token:grant.token,expires:grant.expires};
  deleteGrantTimer=setTimeout(()=>{resetDeleteGrant();renderDeleteControls();},Math.max(0,grant.expires*1000-Date.now()));
  renderDeleteControls();toast('3분 동안 이 프로젝트 등록 삭제를 1회 허용했습니다.');
 }catch(error){toast(error.message);renderDeleteControls();}
};
$('delete-project').onclick=async()=>{const project=projects.find(p=>p.id===selected);if(!project)return;
 if(!deleteGrant||deleteGrant.projectId!==project.id||deleteGrant.expires*1000<=Date.now()){renderDeleteControls();toast('먼저 이 프로젝트의 삭제 잠금을 해제하세요.');return;}
 if(!confirm(`“${project.name}”의 웹앱 등록을 삭제할까요?\n원본 영상·DRT·Resolve 프로젝트는 삭제하지 않습니다.\n기존 웹앱 작업·컨펌·채팅 기록은 보관되지만, 재등록은 새 프로젝트로 취급합니다.`))return;
 const grant=deleteGrant;deleteGrant=null;clearTimeout(deleteGrantTimer);renderDeleteControls();
 try{await api(`/api/projects/${project.id}/delete`,{unlock_token:grant.token});if(selected===project.id){selected=null;catalog=null;choices.clear();finalChoices.clear();}await loadProjects();toast('웹앱 등록을 삭제했습니다. 원본과 Resolve 프로젝트는 보존했습니다.');}catch(error){toast(error.message);renderDeleteControls();}
};
$('close-dialog').onclick=()=>$('project-dialog').close();$('close-details').onclick=()=>$('details-dialog').close();
$('project-form').onsubmit=async event=>{event.preventDefault();const form=event.currentTarget,button=$('save-project');button.disabled=true;try{const data=Object.fromEntries(new FormData(form));data.scene_count=Number(data.scene_count);if(data.demo_fps)data.demo_fps=Number(data.demo_fps);if(editing&&data.root!==editing.root&&!confirm('영상 루트를 바꾸면 기존 컨펌 상태가 초기화됩니다. 변경할까요?'))return;const project=await api(editing?`/api/projects/${editing.id}/update`:'/api/projects',data);$('project-dialog').close();form.reset();choices.clear();finalChoices.clear();await loadProjects(project.id);}catch(error){$('form-error').textContent=error.message;}finally{button.disabled=false;}};
async function loadProjects(preferred){resetDeleteGrant();const data=await api('/api/projects');projects=data.projects;providers=data.providers;const desired=preferred||selected;selected=projects.some(p=>p.id===desired)?desired:(projects[0]?.id||null);$('members-open').hidden=!selected;$('edit-project').hidden=!selected;renderDeleteControls();if(!selected){teamButton.hidden=true;teamInfo.textContent='';catalog=null;$('title').textContent='프로젝트를 등록하세요';$('root-label').textContent='영상 루트 하나로 씬의 시작부터 컨펌까지.';}drawProjects();await refresh(true);}
function drawProjects(){$('projects').replaceChildren();for(const project of projects){const button=el('button',project.id===selected?'active':'','▣  '+(project.demo?'[시연] ':'')+project.name);button.title=project.root;button.onclick=()=>{resetDeleteGrant();selected=project.id;renderDeleteControls();filter='all';choices.clear();finalChoices.clear();drawProjects();refresh(true);};$('projects').append(button);}}
async function refresh(force=false){if(loading)return;const key=selected;if(!key){$('workspace').hidden=true;$('welcome').hidden=false;return;}loading=true;$('refresh').disabled=true;try{const data=await api(`/api/projects/${key}/state${force?'?refresh=1':''}`);if(key!==selected)return;catalog=data;$('welcome').hidden=true;$('workspace').hidden=false;$('title').textContent=(data.project.demo?'[시연] ':'')+data.project.name;$('root-label').textContent=data.project.root;render();}catch(error){toast(error.message);}finally{loading=false;$('refresh').disabled=false;}}
$('refresh').onclick=()=>{resetDeleteGrant();renderDeleteControls();refresh(true);};$('search').oninput=render;
function duration(seconds){if(!Number.isFinite(seconds))return '길이 확인 중';const total=Math.round(seconds);return `${String(Math.floor(total/3600)).padStart(2,'0')}:${String(Math.floor(total/60)%60).padStart(2,'0')}:${String(total%60).padStart(2,'0')}`;}

const workStages={preparing:'원본 확인 중',agent:'요청 확인·준비 중',scene_detection:'Resolve 장면 컷 감지 중',grading:'컷별 보정·검증 중',saving:'DRT 저장 중',complete:'완료'};
function workSummary(job){const box=el('div','work-summary');if(!job)return box;const progress=job.progress;if(job.paused)box.append(el('div','sub','⏸ 일시정지됨'));else if(job.pause_requested)box.append(el('div','sub','일시정지 요청 · 현재 컷/감지 완료 대기'));else if(progress?.stage)box.append(el('div','sub',workStages[progress.stage]||''));if(progress?.total>0&&Number.isInteger(progress.done)){box.append(el('div','sub',`완료 ${progress.done} / ${progress.total}컷`));const bar=el('progress');bar.max=progress.total;bar.value=progress.done;bar.setAttribute('aria-label','보정·검증 완료 컷 수');box.append(bar);}else if(Number.isFinite(progress?.percent))box.append(el('div','sub',`장면 감지 ${progress.percent}%`));box.append(el('div','sub',Number.isFinite(job.elapsed_seconds)?'경과 '+duration(Math.floor(job.elapsed_seconds)):'경과 시간 기록 없음'));if(job.failure_summary)box.append(el('div','sub error',job.failure_summary));if(job.pause_reason==='target_changed')box.append(el('div','sub error','작업 프로젝트·타임라인을 다시 선택하고 계속을 누르세요.'));return box;}

function selector(items,value,placeholder,onChange){const select=el('select');const empty=el('option','',placeholder);empty.value='';select.append(empty);for(const item of items){const option=el('option','',item.name+' · '+item.format+(item.duration_seconds!=null?' · '+duration(item.duration_seconds):''));option.value=item.id;option.title=item.path;select.append(option);}select.value=value||'';select.onchange=()=>onChange(select.value);return select;}
const lutChoices=new Map();
function drawLuts(){
 const menu=$('lut-choice'),data=catalog.luts||{options:[{id:'default',label:'기본 LUT'}],rejected:[]};
 const id=lutChoices.get(selected)||'default';menu.replaceChildren();
 for(const item of data.options){const option=el('option','',item.label);option.value=item.id;menu.append(option);}
 menu.value=id; if(menu.selectedIndex<0){const option=el('option','','선택 파일 없음 · 다시 선택하세요');option.value=id;menu.append(option);menu.value=id;}
 $('lut-warning').textContent=data.rejected.length?`타임라인 DRX 확인 필요 ${data.rejected.length}개: `+data.rejected.map(x=>x.name).join(', '):'타임라인에 적용 후 모두 OFF';
}
$('lut-choice').onchange=()=>lutChoices.set(selected,$('lut-choice').value);
function selectedLut(){const id=$('lut-choice').value||'default';const info=catalog.luts?.options.find(x=>x.id===id);if(!info)throw Error('선택한 LUT 파일이 없습니다. 다시 선택하세요.');return {lut_id:id,lut_revision:info.revision};}
function render(){if(!catalog)return;drawLuts();const rows=catalog.scenes;teamButton.hidden=!!catalog.project.demo;teamButton.textContent=catalog.team?.enabled?'공유 연결 해제':'공유 폴더 연결';teamInfo.textContent=catalog.team?.enabled?(catalog.team.connected?`서버 폴더 공유 중 · ${catalog.team.actor} · 진행·컨펌 상태 자동 갱신`:'공유 연결 확인 필요 · '+catalog.team.error):'이 PC에서만 상태를 관리합니다. 같은 서버 폴더를 쓰는 팀은 공유 폴더를 연결하세요.';if(catalog.project.demo)teamInfo.textContent='시연용 · 저장된 화면 재생 · 실제 AI/Resolve 보정과 팀 진행 공유 없음';const busy=rows.some(row=>row.job&&['queued','agent','running','project_created'].includes(row.job.phase));const previewBusy=rows.some(r=>['queued','running'].includes(r.preview_job?.phase));$('edit-project').disabled=busy||previewBusy;renderDeleteControls(busy||previewBusy);$('stats').replaceChildren();for(const status of ['all','ready','working','complete','review','approved']){const card=el('div','stat');card.append(el('small','',status==='all'?'전체 씬':labels[status]),el('strong','',status==='all'?rows.length:rows.filter(r=>r.status===status).length));$('stats').append(card);}
 $('filters').replaceChildren();for(const [key,label]of Object.entries(labels)){const button=el('button',filter===key?'active':'',label);button.onclick=()=>{filter=key;render();};$('filters').append(button);}
 const query=$('search').value.trim().toLowerCase();const visible=rows.filter(row=>(filter==='all'||(filter==='failed'?row.failed:row.status===filter))&&sceneMatches(row,query));$('scenes').replaceChildren(...visible.map(renderScene));$('empty').hidden=visible.length>0;
}
function renderScene(row){const card=el('article','scene'),source=el('div','source'),thumb=el('div','thumb','—'),info=el('div','source-info');
 let selectedSource=choices.get(row.number)||(row.sources.length===1?row.sources[0].id:'');const original=row.sources.find(s=>s.id===selectedSource);
 const preview=original||row.sources[0];if(preview){thumb.textContent='';const img=el('img');img.alt=row.name+' 원본 썸네일';img.loading='lazy';img.src=`/api/projects/${selected}/thumb/${preview.id}?token=${encodeURIComponent(token)}`;img.onerror=()=>{thumb.replaceChildren(el('small','','미리보기 없음'));};thumb.append(img);}
 const title=el('div','scene-title',row.name);for(const format of new Set(row.sources.map(s=>s.format)))title.append(el('span','format',format));info.append(title,assigneeControl(row));
 const file=el('div','filename',original?.name||(row.sources.length?'원본을 선택하세요':'2K 원본 미정'));file.title=original?.path||'';info.append(file);const length=el('div','sub',original?'원본 길이 · '+(original.duration_error||duration(original.duration_seconds)):row.sources.length?'원본 길이 · '+row.sources.map(a=>a.format+' '+(a.duration_error||duration(a.duration_seconds))).join(' / '):'');info.append(length);
 if(row.sources.length>1){info.append(selector(row.sources,selectedSource,'처리할 원본 선택',id=>{choices.set(row.number,id);render();}));}
 const path=el('div','path',original?.path||'S번호_2D_2K 파일을 기다리고 있습니다.');path.title=original?.path||'';info.append(path);source.append(thumb,info);card.append(source);
 const status=el('div','state');status.append(el('span','badge '+row.status,row.reworking?'재작업중':labels[row.status]));if(catalog.project.demo&&String(row.number)==='56_2')status.append(el('div','sub','시연 기록 · Claude 시작 → 보내기로 재생'));if(row.project)status.append(el('div','sub',row.project.name));if(['complete','review'].includes(row.status)&&!row.reworking)status.append(reworkControl(row));if(row.reworking)status.append(cancelReworkControl(row),el('div','sub','기존 4K 보존 · 새 4K 저장 또는 재작업 취소 후 컨펌 요청'));
 if(row.job&&!row.job.shared&&['complete','failed','interrupted'].includes(row.job.phase)){const snapshots=el('button','record','컷별 스냅샷 보기');snapshots.title='저장된 이미지·스코프를 읽기만 합니다. 작업을 시작하지 않습니다.';snapshots.onclick=()=>openWorkMonitor(row.job.id);status.append(snapshots);}
 if(row.result_missing)status.append(el('div','sub','생성 결과 없음 · 작업 대기로 전환'));if(row.job){const sub=el('div','sub'+(['failed','interrupted'].includes(row.job.phase)?' error':''),(row.job.engine==='local'&&row.job.phase==='agent'?'로컬 작업 준비 중':phaseLabels[row.job.phase]||row.job.phase)+(row.team_job?' · '+row.team_job.actor:''));status.append(sub);if(row.team_job?.stale){const release=el('button','record','응답 없음 · 중단 확인 후 해제');release.onclick=async()=>{if(!confirm('담당자의 PC에서 작업이 끝났거나 중단됐는지 먼저 확인하세요.\n이 예약을 해제할까요?'))return;try{await api(`/api/projects/${selected}/team-release`,{job_id:row.team_job.id});await refresh(true);}catch(error){toast(error.message);}};status.append(release);}const record=el('button','record','작업 기록 보기');record.onclick=()=>{$('details').textContent=[`씬: ${row.name}`,`실행: ${row.job.engine==='local'?'내 컴퓨터':row.job.engine} / ${row.job.level}단계 / ${row.job.details.recovery_method==='balanced'?'ai애니노드버전2':'ai애니노드버전1'}`,`상태: ${phaseLabels[row.job.phase]}`,row.job.details.agent_note||'',row.job.details.project?`프로젝트: ${row.job.details.project.name}\nID: ${row.job.details.project.id}`:'',row.job.details.drt?`DRT: ${row.job.details.drt}`:'',row.job.details.error||'',row.job.details.pause_target?`일시정지 대상: ${row.job.details.pause_target.project} / ${row.job.details.pause_target.timeline||''}`:'',row.job.details.sync_error||'',row.job.details.log||''].filter(Boolean).join('\n\n');$('details-dialog').showModal();};status.append(record);status.append(workSummary(row.job));if(!row.job.shared&&['queued','agent','running','project_created'].includes(row.job.phase)){const pause=el('button','record',row.job.paused?'계속':row.job.pause_requested?'일시정지 요청 취소':'일시정지');pause.onclick=async()=>{pause.disabled=true;const requested=row.job.paused?false:!row.job.pause_requested;try{await api(`/api/projects/${selected}/scenes/${row.number}/pause`,{job_id:row.job.id,paused:requested});await refresh(true);toast(requested?'일시정지를 요청했습니다. ‘일시정지됨’ 표시 후 Resolve를 사용하세요.':'계속을 요청했습니다. 작업 대상을 확인합니다.');}catch(error){toast(error.message);pause.disabled=false;}};status.append(pause);}}const reset=el('button','record','작업 상태 초기화');reset.disabled=!sceneActionAllowed(row,'reset')||!!(row.job&&['queued','agent','running','project_created'].includes(row.job.phase))||(catalog.team?.enabled&&!catalog.team.connected);reset.onclick=async()=>{if(!confirm(`${row.name}의 작업 상태를 초기화할까요?\n원본·DRT·Resolve 프로젝트·4K 컨펌은 유지합니다. 이전 작업 기록은 보관하고 화면에서 정리합니다.`))return;reset.disabled=true;try{await api(`/api/projects/${selected}/scenes/${row.number}/reset`,{expected_version:row.work_revision});await refresh(true);toast('작업 상태를 초기화했습니다. 파일과 컨펌은 보존했습니다.');}catch(error){toast(error.message);await refresh(true);}};if(row.job||row.project||row.result_missing)status.append(reset);card.append(status);
 const final=el('div','final');let finalId=finalChoices.get(row.number)||row.approved_asset||(row.finals.length===1?row.finals[0].id:'');const finalVideo=row.finals.find(a=>a.id===finalId);
 if(row.finals.length){final.append(el('div','sub',row.reworking?'기존 4K 보존 · 재작업중':row.approved?'4K DI 컨펌완료':row.review_requested?'컨펌전 · 컨펌 요청됨':'4K 파일 발견 · 작업완료 · 컨펌 요청 전'));if(row.finals.length>1){final.append(selector(row.finals,finalId,'비교·컨펌할 4K 선택',id=>{finalChoices.set(row.number,id);render();}));}else{const name=el('div','filename',finalVideo?.name);name.title=finalVideo?.path||'';final.append(name);}
 const confirm=el('button','confirm'+(row.approved?' done':''),row.approved?'✓ 컨펌완료 · 되돌리기':'컨펌완료로 변경');confirm.disabled=!finalId||(!row.approved&&(!row.review_requested||row.review_busy))||(catalog.team?.enabled&&!catalog.team.connected);confirm.onclick=async()=>{confirm.disabled=true;try{await api(`/api/projects/${selected}/scenes/${row.number}/approve`,{asset_id:finalId,revision:row.revision,approved:!row.approved,expected_version:row.confirmation_version,review_version:row.review_request_version});await refresh(true);}catch(error){toast(error.message);confirm.disabled=false;await refresh(true);}};final.append(reviewControls(row),confirm);if(row.last_confirmation)final.append(el('div','sub',row.last_confirmation.actor+' · '+new Date(row.last_confirmation.created*1000).toLocaleString()));
 }else{final.append(el('div','sub','4K 결과 없음'),el('div','sub','원본 옆 fin 폴더 확인'));}card.append(final);
 const actions=el('div','actions'),startLock=row.start_lock||{},busy=row.job&&['queued','agent','running','project_created'].includes(row.job.phase);if(row.job&&!row.job.shared){const watch=el('button','secondary','작업 진행 보기');watch.disabled=!sceneActionAllowed(row,'monitor');watch.onclick=()=>openWorkMonitor(row.job.id);actions.append(watch);}for(const engine of ['local','claude','codex']){const method=$('recovery-method').value;const button=el('button',engine,sceneAgentLabel(row,engine));button.disabled=!sceneActionAllowed(row,engine==='local'?'grade':'chat')||engine==='local'&&(!original||busy||startLock.locked||(catalog.team?.enabled&&!catalog.team.connected));button.title=engine==='local'?'이 PC의 Resolve Cut으로 직접 실행합니다.':'씬별 에이전트 채팅을 엽니다. 작업중에도 질문할 수 있으며 실제 실행은 잠금 보호를 따릅니다.';button.onclick=async()=>{if(catalog.project.demo){await openDemoChat(selected,row.number,engine);return;}if(engine!=='local'){await openSceneChat(selected,row.number,engine,{recovery_method:method,source_id:selectedSource,level:Number($('level').value),...selectedLut()});return;}button.disabled=true;try{const job=await api(`/api/projects/${selected}/scenes/${row.number}/run`,{engine,recovery_method:method,source_id:selectedSource,level:Number($('level').value),lock_revision:startLock.revision,...selectedLut()});openWorkMonitor(job.id);toast('작업 대기열에 추가했습니다. Resolve 작업은 한 번에 하나씩 실행합니다.');await refresh(true);}catch(error){toast(error.message);button.disabled=false;}};if(catalog.project.demo){button.disabled=String(row.number)!=='56_2';button.title='Resolve·AI 설치 없이 저장된 S56_2 Claude/Resolve 작업 화면을 재생합니다.';}actions.append(button);}if(startLock.required&&!catalog.project.demo){const lock=el('button','secondary',startLock.active?'실행 중 · 시작 잠금':startLock.locked?'작업 시작 잠금 해제':'작업 시작 다시 잠금');lock.disabled=!sceneActionAllowed(row,'grade')||!startLock.can_toggle||(catalog.team?.enabled&&!catalog.team.connected);lock.title='이 PC에서 한 번 재시작 허용. 시작하면 다시 잠깁니다. 기존 결과·컨펌은 유지합니다.';lock.onclick=async()=>{const unlocking=startLock.locked;if(unlocking&&!confirm(`${row.name}의 작업 시작 잠금을 해제할까요?\n이 PC에서 한 번 재시작할 수 있습니다. 실제 실행 중인 작업은 해제하지 않습니다. 기존 프로젝트·DRT·컨펌은 유지합니다.`))return;lock.disabled=true;try{await api(`/api/projects/${selected}/scenes/${row.number}/ai-lock`,{locked:!unlocking,expected_revision:startLock.revision});await refresh(true);toast(unlocking?'이 PC에서 한 번 다시 시작할 수 있습니다. 시작하면 자동으로 잠깁니다.':'AI 시작을 다시 잠갔습니다.');}catch(error){toast(error.message);await refresh(true);}};actions.append(lock);}const compare=el('button','secondary','2K ↔ 4K 비교');compare.disabled=!sceneActionAllowed(row,'compare')||!original||!finalVideo;compare.title=!original?'비교할 2K 원본을 선택하세요.':!finalVideo?'fin 폴더의 4K 결과를 선택하세요.':'이 PC에서 동기 재생·슬라이더 고정밀 GPU 비교 창 열기 (기본 10비트 요청)';compare.onclick=async()=>{compare.disabled=true;compare.textContent='GPU 비교 준비 중…';try{await api(`/api/projects/${selected}/scenes/${row.number}/compare`,{source_id:original.id,source_revision:original.revision,final_id:finalVideo.id,final_revision:finalVideo.revision});toast('2K 원본 · 4K 결과 비교 창을 여는 중입니다. 작업 표시줄을 확인하세요.');}catch(error){toast(error.message);await refresh(true);}finally{compare.textContent='2K ↔ 4K 비교';compare.disabled=!sceneActionAllowed(row,'compare')||!original||!finalVideo;}};actions.append(compare);actions.append(previewControls(row));card.append(actions);return card;
}
$('shutdown').onclick=async()=>{try{await api('/api/shutdown',{});clearInterval(timer);toast('웹앱을 종료했습니다. 이 탭을 닫아도 됩니다.');$('workspace').hidden=true;}catch(error){toast(error.message);}};
async function loadStartup(){startupState=await api('/api/startup');$('startup').textContent=startupState.enabled?'로그인 시 자동 시작 켜짐 · 해제':'로그인 시 자동 시작 켜기';$('startup').disabled=!startupState.supported;$('startup').title=startupState.error||'서버만 창 없이 실행합니다. 브라우저와 Resolve는 자동으로 열지 않습니다.';}
$('startup').onclick=async()=>{$('startup').disabled=true;try{await api('/api/startup',{enabled:!startupState?.enabled});await loadStartup();toast(startupState.enabled?'Windows 로그인 시 서버가 자동 시작됩니다.':'자동 시작을 해제했습니다. 현재 서버는 계속 실행됩니다.');}catch(error){toast(error.message);$('startup').disabled=false;}};
loadStartup().catch(error=>{toast(error.message);$('startup').textContent='자동 시작 확인 실패';});
loadProjects().catch(error=>toast(error.message));timer=setInterval(()=>{if(!document.hidden&&!document.querySelector('dialog[open]')&&document.activeElement.tagName!=='SELECT')refresh();},4000);

let lanState=null;
const lanButton=el('button','quiet','브라우저 리뷰 공유 · 선택');lanButton.id='lan-button';$('startup').before(lanButton);
async function loadLan(){lanState=await api('/api/lan');$('lan-port').value=lanState.port;$('lan-toggle').textContent=lanState.enabled?'내부망 공유 끄기':'내부망 공유 켜기';$('lan-info').textContent=[lanState.running?'공유 서버 실행 중':lanState.enabled?'공유 서버 시작 오류':'공유 꺼짐',...lanState.urls,lanState.fingerprint?'인증서 SHA-256 지문:\n'+lanState.fingerprint:'',lanState.error||'','처음 접속 시 자체 서명 인증서 경고가 나타납니다. 지문을 확인한 뒤 해당 사이트만 신뢰하세요.'].filter(Boolean).join('\n');$('lan-projects').replaceChildren(el('small','','이 계정에 공유할 프로젝트 (필수)'));for(const project of projects){const label=el('label','lan-check');const check=el('input');check.type='checkbox';check.name='project';check.value=project.id;label.append(check,document.createTextNode(project.name));$('lan-projects').append(label);}$('lan-users').replaceChildren();for(const user of lanState.users){const row=el('div','lan-user');row.append(el('span','',user.username+' · '+(user.role==='reviewer'?'컨펌':'보기')+(user.enabled?'':' · 사용 중지')));const edit=el('button','quiet','수정 / 재설정');edit.onclick=()=>{const form=$('lan-user-form');form.elements.username.value=user.username;form.elements.password.value='';form.elements.role.value=user.role;for(const check of $('lan-projects').querySelectorAll('input'))check.checked=user.projects.includes(check.value);form.elements.username.focus();};row.append(edit);if(user.enabled){const revoke=el('button','quiet danger','접속 중지');revoke.onclick=async()=>{try{await api('/api/lan/users/revoke',{username:user.username});await loadLan();}catch(error){$('lan-error').textContent=error.message;}};row.append(revoke);}$('lan-users').append(row);}}
lanButton.onclick=async()=>{$('lan-error').textContent='';$('lan-secret').value='';$('lan-secret-box').hidden=true;try{await loadLan();$('lan-dialog').showModal();}catch(error){toast(error.message);}};
$('close-lan').onclick=()=>{$('lan-secret').value='';$('lan-secret-box').hidden=true;$('lan-dialog').close();};
$('lan-toggle').onclick=async()=>{const button=$('lan-toggle');button.disabled=true;try{await api('/api/lan',{enabled:!lanState.enabled,port:Number($('lan-port').value)});await loadLan();}catch(error){$('lan-error').textContent=error.message;}finally{button.disabled=false;}};
$('lan-firewall').onclick=async()=>{try{const result=await api('/api/lan/firewall',{});$('lan-info').textContent+='\n\n관리자 PowerShell에서 한 번 실행:\n'+result.command;}catch(error){$('lan-error').textContent=error.message;}};
$('lan-user-form').onsubmit=async event=>{event.preventDefault();const form=event.currentTarget,button=form.querySelector('button[type="submit"]');button.disabled=true;$('lan-error').textContent='';try{const values=new FormData(form);const result=await api('/api/lan/users',{username:values.get('username'),password:values.get('password'),role:values.get('role'),projects:values.getAll('project')});form.reset();await loadLan();$('lan-secret-box').hidden=!result.password;$('lan-secret').value=result.password||'';toast('계정을 저장했습니다. 기존 로그인은 해제되었습니다.');}catch(error){$('lan-error').textContent=error.message;}finally{button.disabled=false;}};

const previewChoices=new Map();
function previewControls(row){
 const box=el('div','preview-controls'),movies=row.fin_movies||[];
 if(movies.length){
  const prefKey=selected+':'+row.number;const preferences=previewChoices.get(prefKey)||{mode:'preview',overwrite:true,crf:22};previewChoices.set(prefKey,preferences);
  const source=el('select');source.setAttribute('aria-label',row.name+' fin MOV');
  for(const movie of movies){const option=el('option','',movie.name);option.value=movie.id;source.append(option);}
  source.value=movies.some(m=>m.id===preferences.movie_id)?preferences.movie_id:movies[0].id;source.onchange=()=>{preferences.movie_id=source.value;};
  const mode=el('select');mode.setAttribute('aria-label','MP4 변환 대상');
  for(const [value,text] of [['both','프리뷰 + 원본 해상도 MP4'],['preview','프리뷰 2048px만'],['original','원본 해상도 MP4만']]){const option=el('option','',text);option.value=value;mode.append(option);}
  mode.value=preferences.mode;
  const overwrite=el('input');overwrite.type='checkbox';overwrite.checked=preferences.overwrite;overwrite.onchange=()=>{preferences.overwrite=overwrite.checked;};const overwriteLabel=el('label','preview-overwrite');overwriteLabel.append(overwrite,document.createTextNode('같은 이름 MP4 덮어쓰기'));
  const quality=el('select');quality.setAttribute('aria-label','MP4 변환 화질');
  for(const [value,text] of [[22,'균형 · H264 20 / HEVC 22'],[18,'고화질 · H264 16 / HEVC 18'],[26,'작은 용량 · H264 24 / HEVC 26']]){const option=el('option','',text);option.value=value;quality.append(option);}
  quality.value=String(preferences.crf);quality.onchange=()=>{preferences.crf=Number(quality.value);};
  const convert=el('button','secondary','프리뷰 H.264 만들기');convert.disabled=!sceneActionAllowed(row,'preview')||['queued','running'].includes(row.preview_job?.phase);mode.onchange=()=>{preferences.mode=mode.value;convert.textContent=mode.value==='both'?'프리뷰 H.264 + 원본 H.265 만들기':mode.value==='preview'?'프리뷰 H.264 만들기':'원본 해상도 H.265 10비트 만들기';};mode.onchange();
  convert.onclick=async()=>{convert.disabled=true;try{const movie=movies.find(m=>m.id===source.value);await api(`/api/projects/${selected}/scenes/${row.number}/preview`,{asset_id:movie.id,revision:movie.revision,mode:mode.value,crf:Number(quality.value),overwrite:overwrite.checked});toast(overwrite.checked?'최신 MOV로 변환 후 같은 이름 MP4를 교체합니다.':'덮어쓰기 없이 MP4 변환을 대기열에 넣었습니다.');await refresh(true);}catch(error){toast(error.message);convert.disabled=false;}};
  if(!sceneActionAllowed(row,'preview'))for(const field of [source,mode,quality,overwrite,convert])field.disabled=true;box.append(source,mode,quality,overwriteLabel,convert);
 }
 const job=row.preview_job;
 if(job){const names={queued:'변환 대기',running:'MP4 변환 중',complete:'MP4 변환 완료',failed:'MP4 변환 실패',cancelled:'변환 취소',interrupted:'변환 중단'};box.append(el('small','',names[job.phase]||job.phase));if(job.details.rendition)box.append(el('small','',job.details.rendition+` (${job.details.rendition_index}/${job.details.rendition_total})`));if(job.phase==='running'&&Number.isFinite(job.details.percent)){const bar=el('progress');bar.max=100;bar.value=job.details.percent;box.append(bar);}box.append(el('small','sub','경과 '+duration(job.elapsed_seconds)));if(job.details.warning)box.append(el('small','error',job.details.warning));if(job.details.error)box.append(el('small','error',job.details.error));for(const result of job.details.results||[]){box.append(el('small','sub',result.status==='skipped_existing'?result.message:result.output.split(/[\\/]/).pop()+' · '+(result.output_bytes/1048576).toFixed(1)+' MB · MOV 대비 '+(result.output_bytes/result.source_bytes*100).toFixed(1)+'%'+(result.replaced?' · 덮어쓰기 완료':'')));if(result.warning)box.append(el('small','error',result.warning));}if(['queued','running'].includes(job.phase)){const cancel=el('button','quiet',job.details.cancel_requested?'취소 요청 중':'MP4 변환 취소');cancel.disabled=!!job.details.cancel_requested;cancel.onclick=async()=>{try{await api(`/api/preview-jobs/${job.id}/cancel`,{});await refresh(true);}catch(error){toast(error.message);}};box.append(cancel);}}
 if(row.preview_videos?.length)box.append(el('small','sub',`이어 볼 프리뷰 ${row.preview_videos.length}개`));
 return box;
}

let flowData=null,flowIndex=0,flowProject=null;
const flowChoices=new Map();
function flowSelection(){return flowData.items.map(row=>{const video=row.videos.find(v=>v.id===flowChoices.get(row.scene))||row.videos[0];return {scene:row.scene,asset_id:video.id,revision:video.revision};});}
function drawFlow(){
 const rows=flowData.items;$('flow-scenes').replaceChildren();
 const missing=flowData.missing;$('flow-summary').textContent=`전체 ${flowData.scene_count}씬 중 프리뷰 ${rows.length}씬 · 파일을 합치지 않고 씬 순서대로 재생`;
 $('flow-missing').textContent=missing.length?'프리뷰 없음: '+missing.join(', '):'모든 씬의 프리뷰가 있습니다.';
 for(const [index,row]of rows.entries()){const line=el('div','flow-row'+(index===flowIndex?' active':'')),button=el('button','',row.name);button.onclick=()=>playFlow(index);line.append(button);const select=el('select');select.setAttribute('aria-label',row.name+' 프리뷰 선택');for(const video of row.videos){const option=el('option','',video.name+(video.stale?' · MOV 변경됨':''));option.value=video.id;select.append(option);}select.value=flowChoices.get(row.scene)||row.videos[0].id;select.onchange=()=>{flowChoices.set(row.scene,select.value);if(index===flowIndex)playFlow(index);};line.append(select);$('flow-scenes').append(line);}
 $('flow-prev').disabled=!rows.length||flowIndex<=0;$('flow-next').disabled=!rows.length||flowIndex>=rows.length-1;$('flow-native').disabled=!rows.length;
}
function playFlow(index){if(!flowData?.items.length)return;flowIndex=Math.max(0,Math.min(index,flowData.items.length-1));const row=flowData.items[flowIndex],video=row.videos.find(v=>v.id===flowChoices.get(row.scene))||row.videos[0];$('flow-error').textContent='';$('flow-current').textContent=`${flowIndex+1}/${flowData.items.length} · ${row.name} · ${video.name}`;const player=$('flow-video');player.src=`/api/projects/${flowProject}/preview-stream/${video.id}?revision=${encodeURIComponent(video.revision)}&token=${encodeURIComponent(token)}`;drawFlow();player.play().catch(()=>{$('flow-error').textContent='재생 버튼을 눌러주세요. 재생이 안 되면 전용 플레이어를 이용하세요.';});}
$('flow-open').onclick=async()=>{try{flowProject=selected;flowData=await api(`/api/projects/${selected}/flow`);flowChoices.clear();flowIndex=0;drawFlow();$('flow-dialog').showModal();if(flowData.items.length)playFlow(0);}catch(error){toast(error.message);}};
function stopFlow(){$('flow-video').pause();$('flow-video').removeAttribute('src');$('flow-video').load();}
$('flow-close').onclick=()=>$('flow-dialog').close();$('flow-dialog').addEventListener('close',stopFlow);
$('flow-video').onended=()=>{if(flowData&&flowIndex<flowData.items.length-1)playFlow(flowIndex+1);};
$('flow-video').onerror=()=>{$('flow-error').textContent='브라우저에서 이 프리뷰를 읽지 못했습니다. 파일 변경 여부를 확인하거나 전용 플레이어로 이어보세요.';};
$('flow-prev').onclick=()=>playFlow(flowIndex-1);$('flow-next').onclick=()=>playFlow(flowIndex+1);
$('flow-native').onclick=async()=>{try{await api(`/api/projects/${flowProject}/flow/play`,{selection:flowSelection()});toast('전용 플레이어에서 프리뷰를 씬 순서대로 이어봅니다.');}catch(error){$('flow-error').textContent=error.message;}};

let memberRows=[],memberProject=null,memberVersion=0,memberAvailable=true;
function drawMembers(){
 $('members-rows').replaceChildren();
 for(const [index,member] of memberRows.entries()){const row=el('div','member-row'),input=el('input');input.value=member.name;input.maxLength=60;input.placeholder='멤버 이름';input.setAttribute('aria-label','멤버 이름');input.disabled=!memberAvailable;input.oninput=()=>{member.name=input.value;};const remove=el('button','quiet','삭제');remove.type='button';remove.disabled=!memberAvailable;remove.onclick=()=>{memberRows.splice(index,1);drawMembers();};row.append(input,remove);$('members-rows').append(row);}
 $('members-add').disabled=!memberAvailable;$('members-save').disabled=!memberAvailable;
}
$('members-open').onclick=async()=>{try{memberProject=selected;const data=await api(`/api/projects/${memberProject}/state?refresh=1`);memberRows=(data.staffing?.members||[]).map(m=>({...m}));memberVersion=data.staffing?.members_version||0;memberAvailable=data.staffing?.available!==false;$('members-title').textContent=data.project.name+' · 프로젝트 멤버';$('members-error').textContent=data.staffing?.error||'';drawMembers();$('members-dialog').showModal();}catch(error){toast(error.message);}};
$('members-close').onclick=()=>$('members-dialog').close();
$('members-add').onclick=()=>{memberRows.push({id:null,name:''});drawMembers();};
$('members-form').onsubmit=async event=>{event.preventDefault();$('members-save').disabled=true;try{await api(`/api/projects/${memberProject}/members`,{members:memberRows,expected_version:memberVersion});$('members-dialog').close();await refresh(true);toast('프로젝트 멤버를 저장했습니다.');}catch(error){$('members-error').textContent=error.message;}finally{$('members-save').disabled=!memberAvailable;}};
function assigneeControl(row){
 const group=el('div','assignee-control'),select=el('select'),info=row.assignee||{member_id:null,version:0,available:true};
 const none=el('option','','담당 · 미지정');none.value='';select.append(none);
 for(const member of catalog.staffing?.members||[]){const option=el('option','','담당 · '+member.name);option.value=member.id;select.append(option);}
 select.value=info.member_id||'';select.disabled=info.available===false||!(catalog.staffing?.members.length);select.setAttribute('aria-label',row.name+' 담당자');
 select.onchange=async()=>{select.disabled=true;try{await api(`/api/projects/${selected}/scenes/${row.number}/assignee`,{member_id:select.value||null,expected_version:info.version});await refresh(true);}catch(error){toast(error.message);await refresh(true);}};
 group.append(select);if(info.available===false)group.append(el('small','error','공유 연결 확인 필요 · 마지막 담당자 표시'));return group;
}

function reviewControls(row){
 const group=el('div','review-controls');if(row.approved)return group;
 const button=el('button','',row.review_requested?'컨펌 요청 취소':'컨펌 요청');
 button.disabled=row.review_available===false||(!row.review_requested&&(row.review_busy||row.reworking||['queued','running'].includes(row.preview_job?.phase)));
 button.onclick=async()=>{button.disabled=true;try{await api(`/api/projects/${selected}/scenes/${row.number}/review-request`,{requested:!row.review_requested,revision:row.revision,expected_version:row.review_request_version,work_revision:row.work_revision});await refresh(true);}catch(error){toast(error.message);await refresh(true);}};
 group.append(button);if(row.review_request)group.append(el('div','sub',row.review_request.actor+' · '+new Date(row.review_request.created*1000).toLocaleString()));
 if(row.review_busy)group.append(el('div','sub','작업 종료 후 컨펌 요청 가능'));return group;
}

$('recovery-method').onchange=()=>render();
