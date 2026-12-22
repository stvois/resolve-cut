"""Private timeline finishing profile, applied disabled after clip grading.

The supplied DRX is local user data, never a public runtime template. Only its
timeline graph is converted to a standalone grade; its clip corrections and
previews are not carried into the finishing profile. Resolve's official graph
API performs the actual application and Ctrl+D-equivalent disabling.
"""
import hashlib
import importlib.util
import json
import re
from pathlib import Path


def codec():
    spec=importlib.util.spec_from_file_location('resolve_cut_timeline_drx',Path(__file__).with_name('drx_native.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def sha(data):return hashlib.sha256(data).hexdigest()


def graph_info(xml):
    match=re.search(r'<pTrackVer>[\s\S]*?<Body>([0-9a-fA-F]+)</Body>',xml)
    if not match:raise ValueError('타임라인 노드(pTrackVer)가 없습니다.')
    # Codec helpers inspect clip-shaped graph bodies; use a temporary view only.
    view='<pClipFullVer><Body>'+match[1]+'</Body></pClipFullVer>'
    d=codec();root=d.load(view);nodes=d.nodes(root)
    def value(node,key,default=None):return next((v for n,w,v in node if n==key),default)
    indices=sorted(value(n,2) for n in nodes)
    if not indices or len(indices)>64 or indices!=list(range(1,len(nodes)+1)):
        raise ValueError('타임라인 DRX의 노드 번호를 확인할 수 없습니다.')
    edges=d.serial_connections(view);layout=d.layout_info(view)
    if (sorted(edges)!=[(i,i+1) for i in range(1,len(nodes))]
            or layout['input_node']!=1 or layout['output_node']!=len(nodes)):
        raise ValueError('타임라인 마무리 DRX는 입력부터 출력까지 직렬로 연결된 노드만 지원합니다.')
    return dict(node_count=len(nodes),connections=edges,input_node=1,output_node=len(nodes))


def extract_timeline(source,neutral):
    if len(source)>16*1024*1024:raise ValueError('DRX 파일이 너무 큽니다.')
    matches=re.findall(r'<pTrackVer>[\s\S]*?<Body>([0-9a-fA-F]+)</Body>[\s\S]*?</pTrackVer>',source)
    if len(matches)!=1:raise ValueError('타임라인 노드(pTrackVer)가 들어 있는 DRX를 선택하세요.')
    # Keep the graph in pTrackVer: the Timeline API selects that DRX section.
    # A neutral clip envelope excludes all of the user's clip corrections.
    wrapper=re.search(r'<pTrackVer>[\s\S]*?</pTrackVer>',neutral)
    if not wrapper:raise ValueError('중립 DRX의 타임라인 형식을 읽을 수 없습니다.')
    track,n=re.subn(r'(<Body>)[0-9a-fA-F]+(</Body>)',lambda m:m[1]+matches[0]+m[2],wrapper[0],count=1)
    if n!=1:raise ValueError('중립 DRX의 타임라인 본문을 읽을 수 없습니다.')
    track=re.sub(r'<HasCorrection>[^<]*</HasCorrection>','<HasCorrection>true</HasCorrection>',track)
    result=neutral[:wrapper.start()]+track+neutral[wrapper.end():]
    result=re.sub(r'<GalleryPath>[\s\S]*?</GalleryPath>','<GalleryPath/>',result)
    return result,graph_info(result)


def configured():
    from .session import load
    info=load().get('timeline_grade')
    return info if info and info.get('enabled') else None


def validate_config():
    info=configured()
    if not info:return None
    path=Path(info['file']);data=path.read_bytes()
    if sha(data)!=info['sha256']:raise ValueError('개인 타임라인 DRX가 변경됐습니다. 다시 등록하세요.')
    if graph_info(data.decode('utf-8'))['node_count']!=info['node_count']:
        raise ValueError('개인 타임라인 DRX 노드 수가 변경됐습니다.')
    return info


def status():
    info=validate_config()
    return dict(enabled=bool(info),profile=info,default_node_enabled=False)


def configure(path=None):
    from .session import load,save,config_path
    config=load()
    if path is None:
        config.pop('timeline_grade',None);save(config)
        return status()
    source=Path(path).resolve(strict=True)
    if source.suffix.lower()!='.drx':raise ValueError('DRX 파일을 선택하세요.')
    if source.stat().st_size>16*1024*1024:raise ValueError('DRX 파일이 너무 큽니다.')
    data=source.read_bytes()
    neutral=Path(__file__).with_name('templates')/'neutral_two_serial.drx'
    xml,summary=extract_timeline(data.decode('utf-8'),neutral.read_text(encoding='utf-8'))
    prepared=xml.encode('utf-8');digest=sha(prepared)
    target=config_path().parent/'timeline-grades'/(digest+'.drx')
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists():
        if target.read_bytes()!=prepared:raise ValueError('기존 개인 템플릿 파일이 일치하지 않습니다.')
    else:
        with target.open('xb') as stream:stream.write(prepared)
    config['timeline_grade']=dict(enabled=True,file=str(target),sha256=digest,
                                 source_sha256=sha(data),label=source.name,**summary)
    save(config)
    return status()


def snapshot(folder,profile=None):
    info=profile if profile is not None else validate_config()
    if not info:return None
    folder=Path(folder);data=info['_data'] if '_data' in info else Path(info['file']).read_bytes()
    # Recheck after reading so a replaced file cannot invalidate the snapshot.
    if sha(data)!=info['sha256']:raise ValueError('개인 타임라인 DRX가 준비 중 변경됐습니다.')
    target=folder/'timeline_finish.drx'
    with target.open('xb') as stream:stream.write(data)
    return dict(schema=1,file=target.name,sha256=sha(data),node_count=info['node_count'],
                default_node_enabled=False,label=info.get('label',''))


def apply_disabled(resolve,project,timeline,clips,folder,spec):
    if spec is None:return dict(status='not_configured')
    if (spec.get('schema')!=1 or spec.get('file')!='timeline_finish.drx'
            or spec.get('default_node_enabled') is not False):
        raise ValueError('타임라인 마무리 설정 형식을 확인하세요.')
    path=Path(folder)/spec['file'];data=path.read_bytes()
    if sha(data)!=spec.get('sha256'):raise ValueError('타임라인 마무리 DRX의 SHA-256이 다릅니다.')
    count=graph_info(data.decode('utf-8'))['node_count']
    if count!=spec.get('node_count'):raise ValueError('타임라인 마무리 노드 수가 다릅니다.')
    pid,tid=project.GetUniqueId(),timeline.GetUniqueId()
    def guard():
        current=resolve.GetProjectManager().GetCurrentProject()
        if (not current or current.GetUniqueId()!=pid or not current.GetCurrentTimeline()
                or current.GetCurrentTimeline().GetUniqueId()!=tid):
            raise RuntimeError('타임라인 마무리 중 작업 대상이 변경됐습니다.')
    guard()
    before=[clip.GetNodeGraph().GetNumNodes() for clip in clips]
    refresh=getattr(project,'RefreshLUTList',None)
    if callable(refresh) and refresh() is False:raise RuntimeError('Resolve LUT 목록 갱신 실패. LUT 설치 후 Resolve를 다시 시작하세요.')
    graph=timeline.GetNodeGraph()
    if not graph:raise RuntimeError('공식 타임라인 노드 API에 연결할 수 없습니다.')
    if not graph.ApplyGradeFromDRX(str(path),0):raise RuntimeError('타임라인 마무리 DRX 적용 실패')
    # ApplyGrade invalidates the original Graph handle.
    guard();graph=timeline.GetNodeGraph()
    if not graph or graph.GetNumNodes()!=count:raise RuntimeError('타임라인 노드 수 검증 실패')
    for index in range(1,count+1):
        guard()
        if not graph.SetNodeEnabled(index,False):raise RuntimeError('타임라인 노드 비활성화 실패: '+str(index))
    enabled=[graph.GetNodeEnabled(i) for i in range(1,count+1)]
    if any(v is not False for v in enabled):raise RuntimeError('타임라인 노드 비활성화 읽기 검증 실패')
    guard()
    after=[clip.GetNodeGraph().GetNumNodes() for clip in clips]
    if before!=after:raise RuntimeError('타임라인 적용 중 컷 노드 수가 변경됐습니다.')
    return dict(status='applied_disabled',node_count=count,enabled=enabled,label=spec.get('label',''),
                connections=graph_info(data.decode('utf-8'))['connections'],
                api_readback_verified=True,clip_node_counts_unchanged=True,
                drt_reimport_verified=False,template_sha256=spec['sha256'])
