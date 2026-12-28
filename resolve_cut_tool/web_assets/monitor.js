'use strict';
const monitorStages={auto:'Auto Balance 출력 · 후속 보정 전',candidate:'후보 검토 중 · 최종 결과 아님',final:'최종 5표본 검사 통과 · 컷 저장 검증 중',cut_complete:'컷 보정·저장 검증 완료',manual_final:'추가 CDL 읽기 통과 · 자동 품질 재탐색 아님'};
class WorkMonitor{
 constructor(host){this.host=host;this.job=null;this.timer=null;this.revision=null;this.serial=0;this.mode='parade';this.scope=null;this.viewSerial=0;}
 start(job){if(this.job===job)return;this.stop();this.job=job;this.revision=null;this.scope=null;this.selectedCut=null;this.snapshots=[];this.snapshotKey=null;this.latest=null;this.host.hidden=false;this.host.replaceChildren();
  this.title=el('strong','','작업 상태를 읽는 중…');this.live=el('p','sub','');this.progress=document.createElement('progress');this.progress.max=1;
  this.meta=el('p','monitor-meta','첫 렌더 표본을 기다리는 중입니다.');this.warning=el('p','error','');
  const navigation=el('div','snapshot-controls');this.previous=el('button','secondary','◀ 이전 컷');this.next=el('button','secondary','다음 컷 ▶');this.cutSelect=document.createElement('select');this.cutSelect.setAttribute('aria-label','저장된 컷 스냅샷');this.snapshotCount=el('small','sub','저장된 컷 0개');
  this.cutSelect.onchange=()=>{this.selectedCut=this.cutSelect.value?Number(this.cutSelect.value):null;this.showSelected();};
  this.previous.onclick=()=>this.moveCut(-1);this.next.onclick=()=>this.moveCut(1);navigation.append(this.previous,this.cutSelect,this.next,this.snapshotCount);this.thumbnails=el('div','snapshot-thumbnails');
  const pair=el('div','monitor-pair');this.original=document.createElement('img');this.original.alt='동일 프레임 원본 표본';this.current=document.createElement('img');this.current.alt='현재 보정 표본';
  for(const [image,label] of [[this.original,'원본 · 같은 컷/프레임'],[this.current,'현재 보정 표본']]){const figure=el('figure','');const caption=el('figcaption','sub',label);if(image===this.original)this.sourceLabel=caption;figure.append(caption,image);pair.append(figure);}
  const options=document.createElement('select');options.setAttribute('aria-label','분석 스코프');for(const [value,label] of [['parade','RGB 파레이드'],['waveform','휘도 웨이브폼'],['histogram','RGB 히스토그램']]){const option=document.createElement('option');option.value=value;option.textContent=label;options.append(option);}options.value=this.mode;options.onchange=()=>{this.mode=options.value;this.draw();};
  this.canvas=document.createElement('canvas');this.canvas.width=512;this.canvas.height=180;this.canvas.setAttribute('aria-label','8비트 표본 분석 스코프');
  this.log=el('pre','monitor-log','');const logs=el('details','');logs.append(el('summary','sub','작업 로그'),this.log);this.host.append(this.title,this.live,this.progress,navigation,this.thumbnails,this.meta,this.warning,pair,options,this.canvas,el('small','sub','컷별 대표 프레임 표본 · 공식 API 렌더 기반 8비트 근사 스코프입니다. Resolve 스코프 화면/10비트 측정/전체 프레임 검증이 아닙니다.'),logs);
  this.poll(++this.serial);
 }
 stop(){clearTimeout(this.timer);this.serial++;this.viewSerial++;this.job=null;}
 updateSnapshots(values){
  this.snapshots=values||[];const key=JSON.stringify(this.snapshots.map(f=>[f.cut,f.revision]));if(key===this.snapshotKey)return;this.snapshotKey=key;
  this.cutSelect.replaceChildren();const live=document.createElement('option');live.value='';live.textContent='최신 표본 따라가기';this.cutSelect.append(live);this.thumbnails.replaceChildren();
  for(const f of this.snapshots){const option=document.createElement('option');option.value=String(f.cut);option.textContent=`컷 ${f.cut} · 프레임 ${f.frame??'?'} · ${monitorStages[f.stage]||f.stage}`;this.cutSelect.append(option);
   const button=el('button','snapshot-thumb'),img=document.createElement('img');img.loading='lazy';img.alt=`컷 ${f.cut} 보정 스냅샷`;img.src=`/api/jobs/${this.job}/monitor/${f.revision}/image?token=`+encodeURIComponent(token);button.append(img,el('span','',`컷 ${f.cut}`));button.dataset.cut=String(f.cut);button.onclick=()=>{this.selectedCut=f.cut;this.showSelected();};this.thumbnails.append(button);
  }
  if(this.selectedCut!==null&&!this.snapshots.some(f=>f.cut===this.selectedCut))this.selectedCut=null;
  this.snapshotCount.textContent=`저장된 컷 ${this.snapshots.length}개`;this.syncSelection();
 }
 syncSelection(){this.cutSelect.value=this.selectedCut===null?'':String(this.selectedCut);const i=this.snapshots.findIndex(f=>f.cut===this.selectedCut);this.previous.disabled=!this.snapshots.length||i===0;this.next.disabled=!this.snapshots.length||i===this.snapshots.length-1;for(const button of this.thumbnails.children){const active=button.dataset.cut===String(this.selectedCut);button.classList.toggle('active',active);button.setAttribute('aria-pressed',String(active));}}
 moveCut(direction){if(!this.snapshots.length)return;const i=this.snapshots.findIndex(f=>f.cut===this.selectedCut);const next=i<0?(direction<0?this.snapshots.length-1:0):Math.max(0,Math.min(this.snapshots.length-1,i+direction));this.selectedCut=this.snapshots[next].cut;this.showSelected();}
 showSelected(){this.syncSelection();return this.showFrame(this.selectedCut===null?this.latest:this.snapshots.find(f=>f.cut===this.selectedCut));}
 async showFrame(f){if(!f)return;const age=Math.max(0,Math.floor((Date.now()/1000)-f.updated));this.meta.textContent=`${this.selectedCut===null?'최신 표본':'저장된 스냅샷'} · 컷 ${f.cut??'?'} · 프레임 ${f.frame??'?'} · ${monitorStages[f.stage]||f.stage} · 표본 생성 ${age}초 전${f.frames_rendered!==undefined?' · 실제 렌더 '+f.frames_rendered+'회':''}${f.auto_strength!==undefined?' · Auto '+Math.round(f.auto_strength*100)+'%':''}${f.curve!==undefined?' · 곡선 '+f.curve:''}`;
  if(f.revision===this.revision)return;this.revision=f.revision;this.scope=null;const serial=this.serial,view=++this.viewSerial,base=`/api/jobs/${this.job}/monitor/${f.revision}`;this.current.src=base+'/image?token='+encodeURIComponent(token);this.original.hidden=!f.source_available;this.sourceLabel.textContent=f.source_available?'원본 · 같은 컷/프레임':'동일 프레임 원본 표본 없음';if(f.source_available)this.original.src=base+'/source?token='+encodeURIComponent(token);else this.original.removeAttribute('src');
  try{const scope=await api(base+'/scopes');if(serial===this.serial&&view===this.viewSerial){this.scope=scope;this.draw();}}catch(error){if(serial===this.serial&&view===this.viewSerial){this.warning.textContent=error.message;this.revision=null;}}
 }
 async poll(serial){if(serial!==this.serial||!this.job)return;try{
   const data=await api(`/api/jobs/${this.job}/monitor`);if(serial!==this.serial)return;
   this.title.textContent=`S${data.scene} · ${data.engine==='local'?'내 컴퓨터':data.engine} · ${phaseLabels[data.phase]||data.phase}`;
   const p=data.progress||{},seconds=Math.floor(data.elapsed_seconds||0);this.live.textContent=`${data.paused?'일시정지됨':data.process_alive?'작업 프로세스 실행 중':data.phase==='queued'?'실행 대기':data.phase==='complete'?'작업 완료':'프로세스 상태 확인'} · 경과 ${Math.floor(seconds/60)}분 ${seconds%60}초 · ${data.stages[p.stage]||''}${Number.isInteger(p.done)&&Number.isInteger(p.total)?' · 완료 '+p.done+'/'+p.total+'컷':''}`;
   if(p.total>0&&Number.isInteger(p.done)){this.progress.value=p.done/p.total;}else this.progress.removeAttribute('value');
   this.warning.textContent=[data.error,data.monitor_error,data.snapshot_error,data.warnings?'검토 경고 '+data.warnings+'컷':''].filter(Boolean).join('\n');this.log.textContent=data.log_tail||'';this.latest=data.frame;this.updateSnapshots(data.snapshots);await this.showSelected();
   if(!this.latest&&!this.snapshots.length)this.meta.textContent=['complete','failed','interrupted'].includes(data.phase)?'이 작업의 저장된 표본이 없습니다. 이전 버전 작업이거나 미리보기를 수집하지 못했습니다.':'아직 보정 표본이 없습니다. 실제 렌더가 시작되면 갱신됩니다.';
  }catch(error){if(serial===this.serial){this.warning.textContent=error.message;this.revision=null;}}
  if(serial===this.serial&&this.job)this.timer=setTimeout(()=>this.poll(serial),1000);
 }
 draw(){if(!this.scope||!this.canvas)return;const c=this.canvas.getContext('2d');if(!c)return;const w=this.canvas.width,h=this.canvas.height,d=this.scope;c.fillStyle='#0b0e12';c.fillRect(0,0,w,h);c.strokeStyle='#303945';c.lineWidth=1;for(let i=0;i<5;i++){const y=i*(h-1)/4;c.beginPath();c.moveTo(0,y);c.lineTo(w,y);c.stroke();}const colors=['#f36b72','#74dc92','#6aaaff'];
  if(this.mode==='histogram'){const peak=Math.max(1,...d.histogram.flat());for(let ch=0;ch<3;ch++){c.strokeStyle=colors[ch];c.beginPath();d.histogram[ch].forEach((v,x)=>{const y=h-1-(h-8)*Math.log1p(v)/Math.log1p(peak);if(x)c.lineTo(x*w/256,y);else c.moveTo(0,y);});c.stroke();}return;}
  const groups=this.mode==='parade'?d.parade:[d.waveform],cols=this.mode==='parade'?64:128;groups.forEach((values,ch)=>{const peak=Math.max(1,...values);c.fillStyle=this.mode==='parade'?colors[ch]:'#e5e9ec';values.forEach((v,i)=>{if(!v)return;c.globalAlpha=.15+.85*Math.log1p(v)/Math.log1p(peak);c.fillRect((ch*cols+i%cols)*w/(cols*groups.length),Math.floor(i/cols)*h/128,w/(cols*groups.length)+.5,h/128+.5);});});c.globalAlpha=1;
 }
}
let workDialogMonitor=null,chatWorkMonitor=null;
function openWorkMonitor(job){if(!workDialogMonitor)workDialogMonitor=new WorkMonitor($('work-monitor'));workDialogMonitor.start(job);if(!$('work-dialog').open)$('work-dialog').showModal();}
function updateChatMonitor(state){const job=[...state.messages].reverse().find(m=>m.job)?.job;
 if(!job){if(chatWorkMonitor)chatWorkMonitor.stop();$('chat-monitor').hidden=true;return;}
 if(!chatWorkMonitor)chatWorkMonitor=new WorkMonitor($('chat-monitor'));chatWorkMonitor.start(job.id);
}
$('work-close').onclick=()=>$('work-dialog').close();$('work-dialog').addEventListener('close',()=>workDialogMonitor?.stop());
$('chat-dialog').addEventListener('close',()=>chatWorkMonitor?.stop());
