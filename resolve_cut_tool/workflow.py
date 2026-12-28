"""One operation: analyze cuts, create the node workflow, and save DRT."""
from pathlib import Path
from .core import export
from .resolve_bridge import apply, select_target_project
from .processing import require_level,LABELS
from .resolve_capabilities import preflight_native


def generate_drt(resolve, source, output=None, threshold=None, minimum=12, strength=.65,
                 template=None, log=print, on_prepared=None,
                 project_name=None, use_current_project=False,processing_level=None,on_project_created=None,on_progress=None,on_checkpoint=None,timeline_profile=None,recovery_method="balanced",on_preview=None):
    from . import recovery_options
    recovery_method=recovery_options.require(recovery_method)
    processing_level=require_level(processing_level)
    if template is None or not Path(template).is_file():
        raise ValueError('기본 DRX 템플릿이 없습니다.')
    from .timeline_grade import validate_config
    if timeline_profile is None:validate_config()
    preflight_native(resolve)
    project=select_target_project(resolve, project_name, use_current_project, source)
    project_id=project.GetUniqueId()
    if not project_id:
        raise RuntimeError('대상 프로젝트 정보를 읽을 수 없습니다.')
    if on_project_created:
        on_project_created(project)
    log('자동 DRT 생성 대상 프로젝트: '+project.GetName())
    log('처리 단계: '+LABELS[processing_level])
    if on_progress:on_progress(dict(stage='preparing'))
    progress_options=dict(on_progress=on_progress) if on_progress else {}
    from .resolve_cuts import detect as resolve_detect
    prepared=[]
    def cut_detector(meta):
        if on_checkpoint:on_checkpoint(project,None)
        ranges,detection,timeline=resolve_detect(resolve,project,source,meta,log=log,**progress_options)
        prepared.append(timeline)
        return ranges,detection
    log('컷 분할: Resolve 장면 컷 감지 사용 (XML 분석용 임계값·최소 길이는 적용하지 않음)')
    options=dict(timeline_profile=timeline_profile) if timeline_profile is not None else {}
    folder=export(source,output,threshold,minimum,strength,log=log,processing_level=processing_level,cut_detector=cut_detector,**options)
    if on_prepared:
        on_prepared(folder)
    if on_checkpoint:on_checkpoint(project,prepared[0] if prepared else None)
    current=resolve.GetProjectManager().GetCurrentProject()
    if not current or current.GetUniqueId()!=project_id:
        raise RuntimeError('분석 중 Resolve 프로젝트가 바뀌어 자동 적용을 중단했습니다. 컷 분석 결과는 저장했습니다.')
    log(f'컷 분석 완료. {10 if recovery_method=="balanced" else 9}노드 생성과 DRT 저장을 자동으로 진행합니다…')
    if not prepared:
        raise RuntimeError('Resolve 장면 컷 감지 타임라인이 없어 보정을 시작하지 않았습니다.')
    if on_checkpoint:progress_options['on_checkpoint']=on_checkpoint
    if on_preview:progress_options['on_preview']=on_preview
    progress_options['recovery_method']=recovery_method
    report=apply(resolve,folder,template,expected_project_id=project_id,processing_level=processing_level,prepared_timeline=prepared[0],**progress_options)
    warnings=sum(bool(c.get('warning')) for c in report.get('clips',[]))
    if warnings:
        log(f'{warnings}개 컷에 보정 검토 사항이 있습니다. resolve_result.json의 recovery·skin_tone 항목을 확인하세요.')
    coverage=report.get('skin_coverage')
    if coverage:
        log('피부 측정: 얼굴 '+str(len(coverage['face']))+'컷 / 몸 피부색 후보 '+
            str(len(coverage['body_skin_color_fallback']))+'컷 / 측면·작은 피부색 후보 '+
            str(len(coverage.get('profile_skin_color_fallback',[])))+'컷 / 미측정 '+str(len(coverage['unmeasured']))+'컷')
        if coverage['unmeasured']:log('피부 미측정 컷(피부 없음 또는 근거 부족): '+', '.join(map(str,coverage['unmeasured'])))
    finishing=report.get('timeline_grade',{})
    if finishing.get('status')=='applied_disabled':log('타임라인 마무리: '+str(finishing['node_count'])+'개 노드 연결 · 모두 비활성')
    log('DRT 저장 완료: '+report['timeline_drt'])
    return folder,report
