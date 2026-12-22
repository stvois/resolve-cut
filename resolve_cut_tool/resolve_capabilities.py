"""Check official API calls, without inferring support from version numbers.

Resolve proxies may manufacture a callable for an unknown method. Binding alone
is never reported as proof of support; required calls must return real results.
This module is stdlib-only for the copied Resolve console workflow.
"""


def required(target, name, label):
    try:
        method=getattr(target,name,None) if target is not None else None
    except (AttributeError,TypeError,NotImplementedError) as exc:
        raise RuntimeError('Resolve 공식 API 지원 확인 실패: '+label) from exc
    if not callable(method):
        raise RuntimeError('Resolve 공식 API 지원 확인 실패: '+label+' 메서드가 없습니다.')
    return method


def invoke(target, name, label, *args):
    method=required(target,name,label)
    try:
        result=method(*args)
    except (AttributeError,TypeError,NotImplementedError) as exc:
        raise RuntimeError('Resolve 공식 API 지원 확인 실패: '+label+' 호출을 지원하지 않거나 응답이 호환되지 않습니다.') from exc
    if result is None:
        raise RuntimeError('Resolve 공식 API 지원 확인 실패: '+label+' 응답이 없습니다. 설치된 SDK·에디션·연결을 확인하세요.')
    return result


def scene_status(project):
    label='Project.GetDetectSceneCutsStatus()'
    result=invoke(project,'GetDetectSceneCutsStatus',label)
    if not isinstance(result,dict) or result.get('JobStatus') not in ('Inactive','Analyzing','Complete','Cancelled'):
        raise RuntimeError('Resolve 공식 API 지원 확인 실패: '+label+' 상태 응답 형식이 호환되지 않습니다.')
    return result


def diagnostics(project):
    """Read-only checks; never launch detection, Auto Color, or grade changes."""
    checks={}
    try:
        status=scene_status(project)
        checks['scene_status']=dict(state='readback_verified',job_status=status['JobStatus'])
    except RuntimeError as exc:
        checks['scene_status']=dict(state='unverified',reason=str(exc))
    timeline=project.GetCurrentTimeline()
    clips=(timeline.GetItemListInTrack('video',1) or []) if timeline else []
    clip=clips[0] if clips else None
    graph=None
    if clip is not None:
        try:
            graph=invoke(clip,'GetNodeGraph','TimelineItem.GetNodeGraph()')
            checks['node_graph']=dict(state='object_received',api='TimelineItem.GetNodeGraph()')
        except RuntimeError as exc:
            checks['node_graph']=dict(state='unverified',api='TimelineItem.GetNodeGraph()',reason=str(exc))
    for key,target,method,label in (
        ('scene_detection',timeline,'DetectSceneCuts','Timeline.DetectSceneCuts()'),
        ('auto_color',clip,'ApplyAutoColor','TimelineItem.ApplyAutoColor()'),
        ('frame_export',clip,'ExportFrame','TimelineItem.ExportFrame()'),
        ('cdl_readback',clip,'GetCDL','TimelineItem.GetCDL()'),
        ('node_enabled',graph,'GetNodeEnabled','Graph.GetNodeEnabled()')):
        if target is None:
            checks[key]=dict(state='no_timeline_or_clip',api=label)
            continue
        try:
            required(target,method,label)
            checks[key]=dict(state='not_executed',api=label)
        except RuntimeError as exc:
            checks[key]=dict(state='unverified',api=label,reason=str(exc))
    return dict(policy='runtime_api',version_gate=False,checks=checks,
                automatic_grading='unsupported' if any(c['state']=='unverified' for c in checks.values()) else 'not_fully_verified',
                note='메서드 바인딩·doctor 연결은 실제 기능 성공 검증이 아닙니다. 새 작업에서 호출 결과와 최종 출력을 검증합니다.')


def preflight_native(resolve):
    """Reject known missing native APIs before selecting/creating a project."""
    project=resolve.GetProjectManager().GetCurrentProject()
    if not project:raise RuntimeError('공식 API 사전 확인용 프로젝트를 먼저 여세요. 새 프로젝트는 생성하지 않았습니다.')
    scene_status(project)
    timeline=project.GetCurrentTimeline()
    if timeline:
        for clip in timeline.GetItemListInTrack('video',1) or []:
            for name in ('ApplyAutoColor','ExportFrame','GetCDL'):
                required(clip,name,'TimelineItem.'+name+'()')
            graph=invoke(clip,'GetNodeGraph','TimelineItem.GetNodeGraph()')
            for name in ('ApplyGradeFromDRX','GetNumNodes','GetNodeEnabled','SetNodeEnabled','GetToolsInNode'):
                required(graph,name,'Graph.'+name+'()')
            break
