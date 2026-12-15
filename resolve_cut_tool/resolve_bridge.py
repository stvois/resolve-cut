"""Console/API handoff: native 8-node workflow, or legacy two-node CDL.

Only creates a NEW timeline; never applies grades to an existing user timeline.
DRX must contain exactly two neutral serial correctors (no LUT/OFX/keyframes).
"""
from pathlib import Path
import json
import math
import importlib.util


def cdl(values, node):
    return {'NodeIndex': str(node),
            'Slope': ' '.join(f'{x:.8f}' for x in values['slope']),
            'Offset': ' '.join(f'{x:.8f}' for x in values['offset']),
            'Power': ' '.join(f'{x:.8f}' for x in values['power']),
            'Saturation': str(values['saturation'])}


def verify_cdl(actual, intended):
    for key in ('Slope', 'Offset', 'Power'):
        a, b = [float(x) for x in actual[key].split()], [float(x) for x in intended[key].split()]
        if len(a) != 3 or len(b) != 3 or any(not math.isfinite(x) or abs(x-y) > 2e-6 for x,y in zip(a,b)):
            raise RuntimeError('Resolve CDL 읽기 검증 실패: ' + key)
    if not math.isfinite(float(actual['Saturation'])) or abs(float(actual['Saturation'])-float(intended['Saturation'])) > 2e-6:
        raise RuntimeError('Resolve CDL 읽기 검증 실패: Saturation')


def apply(resolve, folder, template, expected_project_id=None):
    folder, template = Path(folder).resolve(), Path(template).resolve()
    if not template.is_file() or template.suffix.lower() != '.drx':
        raise ValueError('중립 직렬 노드 2개를 저장한 DRX 템플릿을 지정하세요.')
    data = json.loads((folder / 'analysis.json').read_text(encoding='utf-8'))
    if data['schema'] != 1:
        raise ValueError('지원하지 않는 분석 데이터 버전')
    if not Path(data['metadata']['source']).is_file():
        raise ValueError('원본 영상이 이동되었습니다. 원래 경로로 복원하세요.')
    project = resolve.GetProjectManager().GetCurrentProject()
    if not project:
        raise RuntimeError('Resolve에서 SDR Rec.709 프로젝트를 먼저 여세요.')
    if expected_project_id is not None and project.GetUniqueId()!=expected_project_id:
        raise RuntimeError('대상 프로젝트가 변경되어 적용하지 않았습니다.')
    # No edits to pre-existing timelines. All import/grade failures are logged.
    report = {'status': 'started', 'clips': []}
    result_path = folder / 'resolve_result.json'
    def save():
        result_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    save()
    try:
        names = {project.GetTimelineByIndex(i).GetName() for i in range(1, project.GetTimelineCount()+1)}
        base = data['timeline_name']
        timeline_name = base
        suffix = 2
        while timeline_name in names:
            timeline_name = f'{base}_{suffix}'
            suffix += 1
        timeline = project.GetMediaPool().ImportTimelineFromFile(str(folder / 'timeline.xml'),
                    {'timelineName': timeline_name, 'autoImportSourceClipsIntoMediaPool': True})
        if not timeline:
            raise RuntimeError('XML 임포트 실패. Resolve 로그와 미디어 코덱 지원을 확인하세요.')
        report['timeline'] = timeline.GetName()
        if not project.SetCurrentTimeline(timeline):
            raise RuntimeError('새 타임라인 선택 실패')
        clips = timeline.GetItemListInTrack('video', 1) or []
        shots = data['shots']
        if len(clips) != len(shots):
            raise RuntimeError(f'컷 개수 불일치: XML={len(shots)}, Resolve={len(clips)}')
        origin = timeline.GetStartFrame()
        if origin is None:
            raise RuntimeError('Resolve 연결이 중단되었거나 타임라인을 읽을 수 없습니다. 준비된 후 다시 실행하세요.')
        for clip, shot in zip(clips, shots):
            start, duration = clip.GetStart(), clip.GetDuration()
            if start is None or duration is None:
                raise RuntimeError('Resolve 클립 정보를 읽을 수 없습니다. 연결 상태를 확인하세요.')
            if abs(start - origin - shot['start']) > .01 or abs(duration - (shot['end']-shot['start'])) > .01:
                raise RuntimeError('임포트된 프레임 위치 불일치. 보정 중단.')
        if not resolve.OpenPage('color'):
            raise RuntimeError('컬러 페이지 열기 실패')
        if data.get('grade_mode') in ('resolve_native','resolve_native_8','resolve_native_9'):
            spec = importlib.util.spec_from_file_location('resolve_cut_native_grade', Path(__file__).with_name('native_grade.py'))
            native = importlib.util.module_from_spec(spec); spec.loader.exec_module(native)
            native.apply_nodes(resolve,project,timeline,clips,shots,folder,template,data['metadata'],report,save)
        else:
            apply_cdl_nodes(clips, shots, template, report, save)
        drt_path=folder / 'timeline.drt'
        suffix=2
        while drt_path.exists():
            drt_path=folder / f'timeline_{suffix}.drt'; suffix+=1
        if not timeline.Export(str(drt_path),resolve.EXPORT_DRT,resolve.EXPORT_NONE) or not drt_path.is_file() or drt_path.stat().st_size==0:
            raise RuntimeError('노드 적용은 끝났지만 DRT 타임라인 저장에 실패했습니다.')
        report['timeline_drt']=str(drt_path)
        report['status'] = 'complete'
    except Exception as exc:
        report['status'] = 'failed'
        report['error'] = str(exc)
        raise
    finally:
        save()
    print(f"완료: {len(report['clips'])}개 컷 / {result_path}")
    print('노드 포함 DRT: '+report['timeline_drt'])
    return report


def apply_cdl_nodes(clips, shots, template, report, save):
        for clip, shot in zip(clips, shots):
            graph = clip.GetNodeGraph()
            if not graph or not graph.ApplyGradeFromDRX(str(template), 0):
                raise RuntimeError(f"컷 {shot['index']}: DRX 적용 실패")
            graph = clip.GetNodeGraph()  # DRX invalidates the old graph object.
            if graph.GetNumNodes() != 2:
                raise RuntimeError('DRX 템플릿에 노드가 정확히 2개 있어야 합니다.')
            for node, key, label in [(1, 'auto', '01 Auto exposure / contrast'),
                                     (2, 'white_balance', '02 Neutral white balance')]:
                intended = cdl(shot[key], node)
                if not clip.SetCDL(intended):
                    raise RuntimeError(f"컷 {shot['index']}: {node}번 노드 CDL 적용 실패")
                if not graph.SetNodeLabel(node, label):
                    raise RuntimeError('노드 이름 설정 실패')
                if not graph.SetNodeEnabled(node, True):
                    raise RuntimeError('노드 활성화 실패')
                verify_cdl(clip.GetCDL(node), intended)
            report['clips'].append({'index': shot['index'], 'status': 'applied', 'warning': shot['warning'],
                                    'readback': [clip.GetCDL(i) for i in (1,2)]})
            save()


if __name__ == '__main__':
    # Console execution supplies these three values explicitly; no guessed Resolve API.
    if all(key in globals() for key in ('resolve', 'BUNDLE_DIR', 'TEMPLATE_DRX')):
        apply(resolve, BUNDLE_DIR, TEMPLATE_DRX)
    else:
        print('Resolve Python 콘솔에서 BUNDLE_DIR, TEMPLATE_DRX, resolve를 지정한 후 실행하세요.')
