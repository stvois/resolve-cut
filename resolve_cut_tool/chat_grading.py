"""Apply reviewed relative CDL to a NEW timeline imported from a pinned DRT."""
import json
import math
import base64
from datetime import datetime
from pathlib import Path
from .scene_chat import valid_action
from .web_catalog import stamp
from .resolve_bridge import verify_cdl


def relative_cdl(before,action,node):
    result={'NodeIndex':str(node)}
    for key,field,mode,lo,hi in [('Slope','slope','multiply',.1,4.),('Offset','offset','add',-1.,1.),('Power','power','multiply',.1,4.)]:
        old=list(map(float,before[key].split()))
        values=[a+b if mode=='add' else a*b for a,b in zip(old,action[field])]
        if len(values)!=3 or any(not math.isfinite(v) or not lo<=v<=hi for v in values):raise ValueError('누적 보정 값이 허용 범위를 벗어납니다: '+key)
        result[key]=' '.join(f'{v:.8f}' for v in values)
    sat=float(before['Saturation'])*action['saturation']
    if not math.isfinite(sat) or not 0<=sat<=4:raise ValueError('누적 채도 값이 범위를 벗어납니다.')
    result['Saturation']=f'{sat:.8f}'
    return result


def apply_adjustment(resolve,source,reviewed,on_project_created,log=print,on_progress=None,on_checkpoint=None,on_preview=None):
    action=valid_action(reviewed['action']);context=reviewed['context'];result=context.get('result')
    if action['kind']!='adjust' or not result:raise ValueError('저장 결과가 연결된 추가 보정 제안이 필요합니다.')
    original=Path(result['drt']);source=Path(source)
    if stamp(original)!=result['drt_stamp'] or stamp(source)!=context['source_stamp']:raise ValueError('승인한 원본/DRT가 변경됐습니다.')
    manager=resolve.GetProjectManager();project=manager.GetCurrentProject()
    if not project or project.GetUniqueId()!=result['project_id']:raise RuntimeError('추가 보정 대상 프로젝트를 Resolve에서 직접 열어 주세요: '+str(result.get('project_name',''))+' (ID '+result['project_id']+')')
    if not manager.SaveProject():raise RuntimeError('기존 프로젝트를 저장하지 못해 추가 보정을 시작하지 않았습니다.')
    on_project_created(project)
    folder=source.parent/'drt'/('chat_adjust_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));folder.mkdir(parents=True)
    report=dict(status='started',project_id=result['project_id'],project=project.GetName(),clips=[],
                mode='chat_relative_cdl_new_timeline',recovery_method=result['recovery_method'],
                parent_drt=str(original),parent_drt_stamp=result['drt_stamp'],action=action,
                warning='추가 보정은 CDL 읽기 검증이며 자동 계조·피부 품질 재탐색을 수행하지 않습니다. 영상을 확인하세요.')
    def save():(folder/'resolve_result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    save();timeline=None;tid=None
    def guard():
        current=manager.GetCurrentProject()
        if not current or current.GetUniqueId()!=result['project_id']:raise RuntimeError('작업 중 프로젝트가 변경돼 추가 보정을 중단했습니다.')
        if tid and (not current.GetCurrentTimeline() or current.GetCurrentTimeline().GetUniqueId()!=tid):raise RuntimeError('작업 중 타임라인이 변경돼 추가 보정을 중단했습니다.')
        if stamp(source)!=context['source_stamp'] or stamp(original)!=result['drt_stamp']:raise RuntimeError('작업 중 원본/기준 결과가 변경됐습니다.')
        if on_checkpoint:on_checkpoint(project,timeline)
    try:
        guard();timeline=project.GetMediaPool().ImportTimelineFromFile(str(original))
        if not timeline or not project.SetCurrentTimeline(timeline):raise RuntimeError('추가 보정용 새 타임라인을 만들지 못했습니다.')
        tid=timeline.GetUniqueId()
        if not tid:raise RuntimeError('새 타임라인 고유 ID를 읽지 못했습니다.')
        report['timeline_id']=tid;report['timeline']=timeline.GetName();save()
        clips=timeline.GetItemListInTrack('video',1) or [];indices=action['cuts'] or list(range(1,len(clips)+1))
        if not clips or any(i>len(clips) for i in indices):raise ValueError('타임라인에 없는 컷 번호입니다.')
        count=10 if result['recovery_method']=='balanced' else 9;node=action['node']
        expected={}
        # Precompute every requested value before editing even the owned clone.
        for index in indices:
            clip=clips[index-1];graph=clip.GetNodeGraph()
            if graph.GetNumNodes()!=count:raise RuntimeError('저장 결과의 노드 구성이 예상과 다릅니다.')
            expected[index]=(clip.GetCDL(node),relative_cdl(clip.GetCDL(node),action,node))
        if on_progress:on_progress(dict(stage='grading',done=0,total=len(indices)))
        changed=[]
        for index in indices:
            guard();clip=clips[index-1];before,after=expected[index]
            if not clip.SetCDL(after):raise RuntimeError('추가 보정 SetCDL 실패: 컷 '+str(index))
            verify_cdl(clip.GetCDL(node),after)
            if on_preview:
                try:
                    frame=int(clip.GetDuration()//2)
                    data=clip.ExportFrame(frame,dict(outputType='encodedString',encodedImageFormat='png',maxDimension=640))
                    if data and data.get('success'):on_preview(base64.b64decode(data['data']),dict(cut=index,frame=frame,stage='manual_final'))
                except Exception:log('추가 보정의 표본 미리보기를 갱신하지 못했습니다. CDL 읽기 검증은 계속합니다.')
            changed.append(dict(index=index,node=node,before=before,after=clip.GetCDL(node)))
            report['changed_clips']=changed;save()
            if on_progress:on_progress(dict(stage='grading',done=len(changed),total=len(indices)))
        guard();target=folder/'timeline.drt'
        if not timeline.Export(str(target),resolve.EXPORT_DRT,resolve.EXPORT_NONE) or not target.is_file() or not target.stat().st_size:raise RuntimeError('추가 보정 DRT 저장 실패')
        guard()
        if not manager.SaveProject():raise RuntimeError('추가 보정 프로젝트 저장 실패')
        # Keep total cut count usable by the next conversation; change count is separate.
        report.update(status='complete',timeline_drt=str(target),clips=[dict(index=i,warning=report['warning'] if i in indices else '') for i in range(1,len(clips)+1)],changed_count=len(indices))
        save();log(f'추가 보정 완료: {len(indices)}컷, 새 타임라인 ID {tid} / {target}')
        return folder,report
    except Exception as exc:
        report.update(status='failed',error=str(exc));save();raise
