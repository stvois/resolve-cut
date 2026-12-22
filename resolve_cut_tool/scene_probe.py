"""Explicit synthetic QA for DetectSceneCuts return timing, not a fallback engine."""
import json
from pathlib import Path
import subprocess
import time
import uuid
from .core import program,probe,write_xml
from .resolve_bridge import select_target_project
from .session import config_path
from .resolve_capabilities import invoke


def run(resolve,output=None):
    folder=Path(output).resolve() if output else config_path().parent/'diagnostics'/('scene-probe-'+uuid.uuid4().hex[:12])
    folder.mkdir(parents=True,exist_ok=False)
    state=dict(folder=str(folder.resolve()),production_without_status_enabled=False,
               note='반환 직후 합성 컷 관측은 다른 영상의 감지 완료 보장이 아닙니다.')
    path=folder/'scene-probe.json'
    def save():path.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8')
    source=folder/'synthetic.mp4'
    args=[program('ffmpeg'),'-v','error','-f','lavfi','-i','color=black:s=1280x720:r=24:d=1',
          '-f','lavfi','-i','color=white:s=1280x720:r=24:d=1','-f','lavfi','-i','color=black:s=1280x720:r=24:d=1',
          '-filter_complex','[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]','-map','[v]','-c:v','libx264','-preset','ultrafast',str(source)]
    subprocess.run(args,check=True,capture_output=True,timeout=60,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    meta=probe(source);expected=[[0,24],[24,48],[48,72]]
    pm=resolve.GetProjectManager();previous=pm.GetCurrentProject()
    if not previous:raise RuntimeError('검사 전 복귀할 프로젝트를 먼저 여세요.')
    if previous.IsRenderingInProgress() is not False:raise RuntimeError('현재 프로젝트의 렌더가 정지된 상태인지 확인할 수 없어 검사하지 않았습니다.')
    state['previous']=dict(name=previous.GetName(),id=previous.GetUniqueId());save()
    owned=None;safe_restore=False
    try:
        p=select_target_project(resolve,project_name='ResolveCut_SceneProbe_'+uuid.uuid4().hex[:12])
        owned=p.GetUniqueId();state['project']=dict(name=p.GetName(),id=owned);save()
        xml=folder/'synthetic.xml';write_xml(meta,[dict(index=1,start=0,end=meta['frames'])],xml,'SceneProbe')
        t=p.GetMediaPool().ImportTimelineFromFile(str(xml.resolve()),{'autoImportSourceClipsIntoMediaPool':True})
        if not t or not p.SetCurrentTimeline(t):raise RuntimeError('검사용 타임라인 생성 실패')
        state['timeline_id']=t.GetUniqueId();save()
        def snapshot():
            current=pm.GetCurrentProject()
            if not current or current.GetUniqueId()!=owned or p.GetCurrentTimeline().GetUniqueId()!=state['timeline_id']:
                raise RuntimeError('검사 중 대상이 변경됐습니다.')
            origin=t.GetStartFrame()
            return sorted([[round(c.GetStart()-origin),round(c.GetStart()-origin+c.GetDuration())]
                           for c in t.GetItemListInTrack('video',1) or []])
        state['before']=snapshot();save()
        started=time.monotonic()
        result=invoke(t,'DetectSceneCuts','Timeline.DetectSceneCuts()')
        state['call_seconds']=time.monotonic()-started;state['returned_true']=result is True
        state['at_return']=snapshot()
        state['expected']=expected
        state['expected_cuts_observed_at_return']=state['at_return']==expected
        state['observations']=[dict(seconds=time.monotonic()-started,ranges=state['at_return'])];save()
        ranges=state['at_return']
        # Observe only the known fixture. Never treat stable uncut frames as success.
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            ranges=snapshot();state['observations'].append(dict(seconds=time.monotonic()-started,ranges=ranges));save()
            if ranges==expected:break
            time.sleep(.5)
        state['expected_cuts_eventually_observed']=ranges==expected
        state['status']='observed' if result is True else 'start_failed'
        # If available, use the status API ONLY to safely leave our QA project.
        method=getattr(p,'GetDetectSceneCutsStatus',None)
        status=method() if callable(method) else None
        if isinstance(status,dict):
            state['cleanup_status_api_used']=True
            while status.get('JobStatus')=='Analyzing' and time.monotonic()<deadline:
                time.sleep(.2);status=method()
            safe_restore=isinstance(status,dict) and status.get('JobStatus') in ('Complete','Cancelled','Inactive')
        else:
            state['cleanup_status_api_used']=False
            # Even a matching short fixture is not proof that a legacy async
            # operation has finished. Do not switch to the user's project.
            safe_restore=result is False
            state['manual_return_required']=result is not False
        save()
    finally:
        current=pm.GetCurrentProject()
        if owned and safe_restore and current and current.GetUniqueId()==owned:
            restored=pm.LoadProject(state['previous']['name'])
            state['restored_previous']=bool(restored and restored.GetUniqueId()==state['previous']['id'])
        else:state['restored_previous']=False
        save()
    return state
