"""Use documented Resolve scene detection on a newly created, owned timeline."""
import tempfile
import time
import uuid
from pathlib import Path
from .core import write_xml
from . import resolve_capabilities as capabilities


def detect(resolve, project, source, meta, log=print, timeout=3600,on_progress=None):
    expected=project.GetUniqueId()
    def guard():
        current=resolve.GetProjectManager().GetCurrentProject()
        if not current or current.GetUniqueId()!=expected:
            raise RuntimeError('장면 컷 감지 중 대상 프로젝트가 바뀌어 중단했습니다.')
    guard()
    initial_status=capabilities.scene_status(project)
    if initial_status['JobStatus']=='Analyzing':
        raise RuntimeError('Resolve 장면 컷 감지가 이미 진행 중입니다. 기존 감지를 변경하지 않고 중단했습니다.')
    frames=meta['frames']
    with tempfile.TemporaryDirectory(prefix='resolve-cut-scene-') as temporary:
        xml=Path(temporary)/'source.xml'
        write_xml(meta,[dict(index=1,start=0,end=frames)],xml,'ResolveCut_Scenes_'+uuid.uuid4().hex[:12])
        timeline=project.GetMediaPool().ImportTimelineFromFile(str(xml),{'autoImportSourceClipsIntoMediaPool':True})
    if not timeline or not project.SetCurrentTimeline(timeline):
        raise RuntimeError('장면 컷 감지용 새 타임라인 생성 실패')
    identity=timeline.GetUniqueId()
    if not identity or len(timeline.GetItemListInTrack('video',1) or [])!=1:
        raise RuntimeError('새 원본 타임라인의 고유 ID와 클립 수를 확인할 수 없습니다.')
    log('Resolve 자체 장면 컷 감지 시작…')
    if on_progress:on_progress(dict(stage='scene_detection',percent=0))
    if not capabilities.invoke(timeline,'DetectSceneCuts','Timeline.DetectSceneCuts()'):
        raise RuntimeError('Resolve 장면 컷 감지를 시작하지 못했습니다: Timeline.DetectSceneCuts(). 기존 분석으로 대체하지 않습니다.')
    deadline=time.monotonic()+timeout;last=None
    while True:
        guard()
        current=project.GetCurrentTimeline()
        if not current or current.GetUniqueId()!=identity:
            raise RuntimeError('장면 컷 감지 중 타임라인이 변경되어 중단했습니다.')
        status=capabilities.scene_status(project)
        state=status.get('JobStatus')
        percent=status.get('CompletionPercentage')
        if percent!=last:
            log(f'Resolve 장면 컷 감지: {state}'+(f' / {percent}%' if percent is not None else ''));last=percent
            if on_progress:on_progress(dict(stage='scene_detection',percent=percent))
        if state=='Complete':break
        if state in ('Cancelled','Inactive'):
            raise RuntimeError('Resolve 장면 컷 감지가 취소되거나 실행되지 않았습니다.')
        if state!='Analyzing':raise RuntimeError('알 수 없는 Resolve 장면 컷 감지 상태: '+str(state))
        if time.monotonic()>=deadline:
            raise RuntimeError('장면 컷 감지 대기 시간이 초과되었습니다. Resolve 상태를 확인하세요. 작업을 자동 재시작하지 않습니다.')
        time.sleep(.5)
    origin=timeline.GetStartFrame()
    if origin is None:raise RuntimeError('장면 컷 감지 타임라인의 시작 프레임을 읽을 수 없습니다.')
    clips=timeline.GetItemListInTrack('video',1) or []
    ranges=[]
    for clip in clips:
        start=clip.GetStart();duration=clip.GetDuration()
        if start is None or duration is None:raise RuntimeError('감지된 컷의 프레임을 읽을 수 없습니다.')
        a=round(start-origin);b=round(start-origin+duration)
        if abs(start-origin-a)>.01 or abs(duration-(b-a))>.01 or a<0 or b<=a or b>frames:
            raise RuntimeError('장면 컷 감지 결과의 프레임 범위가 맞지 않습니다.')
        ranges.append((a,b))
    ranges.sort()
    if not ranges or ranges[0][0]!=0 or ranges[-1][1]!=frames or any(a[1]!=b[0] for a,b in zip(ranges,ranges[1:])):
        raise RuntimeError('장면 컷 감지 결과에 누락 또는 겹치는 프레임이 있습니다.')
    log(f'Resolve 장면 컷 감지 완료: {len(ranges)}컷')
    reviews=[dict(frame=a,reason='Resolve 감지 결과의 12프레임 미만 구간',duration_frames=b-a)
             for a,b in ranges if b-a<12]
    accepted=[dict(frame=a,review_needed=b-a<12) for a,b in ranges if a>0]
    report=dict(method='resolve_detect_scene_cuts',requested_threshold=None,accepted=accepted,review_candidates=reviews,
                suppressed_flashes=[],resolve_version=resolve.GetVersionString(),project_id=expected,
                timeline_id=identity,ranges=[list(r) for r in ranges],status=status,
                api_validation=dict(policy='runtime_api',version_gate=False,scene_detection='completed',scene_status='readback_verified'),
                note='Resolve 자체 감지 결과. 기존 감지기의 임계값·최소 길이·플래시 필터는 적용하지 않음.')
    return ranges,report,timeline
