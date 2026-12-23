"""Shared GUI/CLI entry point: python -m resolve_cut_tool --help."""
import argparse
import json
import os
import sys
from pathlib import Path
from .core import ROOT, export, program, parse_threshold
from .resolve_bridge import apply
from .workflow import generate_drt
from .processing import require_level
from . import session

DEFAULT_TEMPLATE = Path(__file__).with_name('templates') / 'neutral_two_serial.drx'


def resolve_connection(require_project=True):
    candidates = [os.environ.get('RESOLVE_SCRIPT_API', ''),
                  'C:/ProgramData/Blackmagic Design/DaVinci Resolve/Support/Developer/Scripting']
    for folder in candidates:
        if folder and Path(folder, 'Modules').exists():
            sys.path.insert(0,str(Path(folder, 'Modules')))
    try:
        from .resolve_runtime import connect
        resolve = connect()
    except (ImportError, OSError, SystemError) as exc:
        raise RuntimeError('Resolve Scripting SDK 초기화 실패. 공식 SDK 경로와 Python 런타임 충돌을 확인하세요. '+str(exc)) from exc
    if not resolve:
        raise RuntimeError('Resolve를 열고 외부 스크립팅 Local 설정을 확인하세요. 연결할 수 없습니다.')
    if require_project and not resolve.GetProjectManager().GetCurrentProject():
        raise RuntimeError('Resolve에서 대상 SDR Rec.709 프로젝트를 여세요.')
    return resolve


def run_sources(values):
    sources=[]
    for value in values:
        path=session.resolve_scene(value) if session.scene_number(value) is not None else Path(value).resolve()
        candidates=sorted((p for p in path.iterdir() if p.is_file() and p.suffix.lower() in ('.mov','.mp4')),
                          key=lambda p:p.name.casefold()) if path.is_dir() else [path]
        if not candidates:
            raise ValueError('폴더에 MOV/MP4 영상이 없습니다: '+str(path))
        for candidate in candidates:
            if not candidate.is_file():raise ValueError('원본 영상이 없습니다: '+str(candidate))
            if candidate not in sources:sources.append(candidate)
    if not sources:
        raise ValueError('원본 영상을 하나 이상 지정하세요.')
    return sources


def main():
    if sys.argv[1:]==['--resolve-doctor-child']:
        try:
            print(json.dumps(connection_details(),ensure_ascii=False))
            return 0
        except Exception as exc:
            print('Resolve 연결 초기화 실패: '+str(exc),file=sys.stderr)
            return 1
    if len(sys.argv)==4 and sys.argv[1]=='--web-worker':
        from .web_jobs import run_worker
        return run_worker(sys.argv[2],sys.argv[3])
    parser = argparse.ArgumentParser(description='Resolve Cut — GUI / CLI 컷 분석과 Auto Balance + RGB 계조 복원 + 중립 7노드')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('gui', help='GUI 실행')
    p=sub.add_parser('comparison-player',help='고정밀 GPU 비교 플레이어 준비·상태 (최초 설치는 인터넷 필요)')
    p.add_argument('action',choices=('install','status'))
    p=sub.add_parser('compare',help='원본 2K / 결과 4K 고정밀 GPU 비교 창 (기본 10비트 요청)')
    p.add_argument('original')
    p.add_argument('result')
    p.add_argument('--check',action='store_true',help='창 없이 두 영상의 디코딩·비교 런타임 검사')
    p=sub.add_parser('timeline-grade',help='개인 타임라인 DRX 등록·해제·확인 (새 작업 마지막에 비활성 적용)')
    p.add_argument('action',choices=('set','clear','status'))
    p.add_argument('path',nargs='?')
    p=sub.add_parser('lut',help='프로젝트 LUT 목록·기본 CUBE 설치')
    p.add_argument('action',choices=('list','install'))
    p.add_argument('root',nargs='?',help='list에 사용할 프로젝트 영상 루트')
    p=sub.add_parser('preview',help='fin MOV → H.264 프리뷰 + H.265 10비트 원본 해상도 MP4 (기본: 프리뷰·덮어쓰기)')
    p.add_argument('source')
    p.add_argument('--mode',choices=('both','preview','original'),default='preview')
    p.add_argument('--overwrite',action=argparse.BooleanOptionalAction,default=True,help='같은 이름 MP4 교체, 기본 켜짐; --no-overwrite로 보존')
    p.add_argument('--crf',type=int,choices=(18,22,26),default=22)
    p=sub.add_parser('flow',help='프로젝트 fin의 _preview MP4를 씬 순서로 이어 보기')
    p.add_argument('root')
    p.add_argument('--check',action='store_true',help='재생 창 없이 목록만 조회')
    sub.add_parser('doctor', help='FFmpeg / DRX / Resolve API 연결 확인')
    sub.add_parser('providers',help='AI CLI 검색 결과·실행 경로 확인 (작업·로그인·Resolve 연결 없음)')
    p=sub.add_parser('web',help='로컬 웹앱: 프로젝트·씬·4K DI 컨펌 관리')
    p.add_argument('--port',type=int,default=8970)
    p.add_argument('--data-dir',help='웹앱 로컬 데이터 폴더; 기본 사용자 AppData')
    p.add_argument('--open',action='store_true',help='기본 브라우저로 열기')
    p=sub.add_parser('web-startup',help='Windows 로그인 시 웹앱 자동 시작 등록·해제·확인')
    p.add_argument('action',choices=('enable','disable','status'))
    p.add_argument('--port',type=int,default=8970)
    p.add_argument('--data-dir')
    p.add_argument('--start-now',action='store_true',help='등록 후 서버를 창 없이 지금 시작')
    p=sub.add_parser('setup-agent', help='새 채팅용 Resolve Cut 호출 스킬 등록 (사용자 로컬)')
    p.add_argument('--skills-dir', help='사용자 스킬 폴더; 기본 CODEX_HOME/skills')
    p=sub.add_parser('context', help='현재 씬 저장소 확인 또는 변경')
    p.add_argument('action', choices=('show','set'), nargs='?', default='show')
    p.add_argument('folder', nargs='?')
    p=sub.add_parser('scene', help='씬 번호의 원본 경로 확인 (Resolve 연결 없음)')
    p.add_argument('number')
    for command in ('analyze', 'run'):
        p = sub.add_parser(command, help='컷 분석만(XML, Resolve 불필요)' if command == 'analyze' else '컷 분석부터 9노드 DRT 저장까지 자동 진행(Resolve 필요)')
        p.add_argument('source', **({'nargs':'+'} if command == 'run' else {}),
                       help='원본 영상; run은 여러 파일 또는 MOV/MP4 폴더도 지원')
        p.add_argument('--output', help='저장 위치; 생략하면 각 원본 영상 폴더의 drt')
        p.add_argument('--threshold', type=parse_threshold, help='analyze 전용: auto 또는 FFmpeg 기준값. run은 Resolve 자체 장면 컷 감지 사용')
        p.add_argument('--minimum', type=int, default=12)
        p.add_argument('--strength', type=float, default=.65)
        p.add_argument('--timeline-drx',help='타임라인 LUT DRX 경로 또는 default (기본 LUT); 생략하면 기존 개인 설정 유지')
        if command == 'run':
            p.add_argument('--template', default=str(DEFAULT_TEMPLATE))
    p = sub.add_parser('apply', help='분석 결과로 오토밸런스와 정렬된 9노드 DRT 저장')
    p.add_argument('bundle', help='timeline.xml / analysis.json이 들어 있는 결과 폴더')
    p.add_argument('--template', default=str(DEFAULT_TEMPLATE))
    for command in ('analyze','run','apply'):
        sub.choices[command].add_argument('--level',type=int,choices=(1,2,3),default=1,help='1 빠르게 / 2 밸런스 / 3 꼼꼼히; 기본 1')
    for command in ('run','apply'):
        sub.choices[command].add_argument('--recovery-method',choices=('current','balanced'),default='current',help='계산방식: current=ai애니노드버전1 / balanced=ai애니노드버전2')
    for command in ('run', 'apply'):
        target = sub.choices[command].add_mutually_exclusive_group()
        target.add_argument('--project-name', help='새로 만들 SDR Rec.709 프로젝트 이름 (기존 이름 사용 불가)')
        target.add_argument('--current-project', action='store_true', help='현재 열린 프로젝트에 적용할 때만 명시')
    args = parser.parse_args()
    try:
        if args.command in ('analyze','run','apply'):
            args.level=require_level(args.level)
        if args.command == 'gui':
            from .gui import App
            App().mainloop()
        elif args.command == 'comparison-player':
            from .comparison_player import ensure_player,player_status
            if args.action=='install':ensure_player()
            print(json.dumps(player_status(),ensure_ascii=False,indent=2))
        elif args.command == 'compare':
            from .comparison import show,diagnose
            if args.check:print(json.dumps(diagnose(args.original,args.result),ensure_ascii=False,indent=2))
            else:show(args.original,args.result)
        elif args.command == 'providers':
            from .provider_paths import diagnostics
            print(json.dumps(diagnostics(),ensure_ascii=False,indent=2))
        elif args.command == 'web-startup':
            from . import web_startup
            from .web_catalog import data_directory
            if args.start_now and args.action!='enable':raise ValueError('--start-now는 enable에서만 사용할 수 있습니다.')
            result=(web_startup.enable(args.data_dir or data_directory(),args.port) if args.action=='enable' else
                    web_startup.disable() if args.action=='disable' else web_startup.status())
            if args.start_now:
                result['pid']=web_startup.start_now()
            print(json.dumps(result,ensure_ascii=False,indent=2))
        elif args.command == 'web':
            from .webapp import serve
            serve(args.port,args.data_dir,args.open)
        elif args.command == 'setup-agent':
            print(json.dumps(session.install_agent(args.skills_dir),ensure_ascii=False,indent=2))
        elif args.command == 'context':
            if args.action=='set' and not args.folder:raise ValueError('context set <씬 저장소 폴더>')
            print(json.dumps(session.set_root(args.folder) if args.action=='set' else session.load(),ensure_ascii=False,indent=2))
        elif args.command == 'scene':
            print(json.dumps({'source':str(session.resolve_scene(args.number))},ensure_ascii=False,indent=2))
        elif args.command == 'preview':
            from .preview import convert
            print(json.dumps(convert(args.source,session.config_path().parent/'preview-logs',args.mode,args.crf,args.overwrite),ensure_ascii=False,indent=2))
        elif args.command == 'flow':
            import tempfile
            from .web_catalog import Store,scan
            from .flow import manifest,launch
            with tempfile.TemporaryDirectory(prefix='resolve-cut-flow-') as folder:
                store=Store(folder);key=store.add_project('Flow review',args.root)['id'];catalog=scan(store,key)
                print(json.dumps(manifest(catalog) if args.check else launch(catalog),ensure_ascii=False,indent=2))
        elif args.command == 'lut':
            from . import lut_profiles
            if args.action=='list' and not args.root:raise ValueError('lut list <프로젝트 영상 루트>')
            print(json.dumps(lut_profiles.install() if args.action=='install' else lut_profiles.catalog(args.root),ensure_ascii=False,indent=2))
        elif args.command == 'timeline-grade':
            from . import timeline_grade
            if args.action=='set' and not args.path:raise ValueError('timeline-grade set <DRX 파일>')
            if args.action!='set' and args.path:raise ValueError('파일 경로는 set에서만 사용하세요.')
            result=timeline_grade.configure(args.path) if args.action=='set' else timeline_grade.configure() if args.action=='clear' else timeline_grade.status()
            print(json.dumps(result,ensure_ascii=False,indent=2))
        elif args.command == 'doctor':
            result = {'ffmpeg': program('ffmpeg'), 'ffprobe': program('ffprobe'),
                      'template': str(DEFAULT_TEMPLATE), 'template_exists': DEFAULT_TEMPLATE.is_file()}
            result.update(isolated_connection_details())
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == 'apply':
            apply(resolve_connection(require_project=args.current_project), args.bundle, args.template,
                  project_name=args.project_name, use_current_project=args.current_project,processing_level=args.level,**({"recovery_method":args.recovery_method} if args.recovery_method!="current" else {}))
        else:
            sources=run_sources(args.source) if args.command == 'run' else None
            if sources and len(sources)>1 and args.project_name is not None:
                raise ValueError('여러 영상은 이름을 생략해 영상별 프로젝트를 자동 생성하세요.')
            finish_options={}
            if args.timeline_drx:
                from . import lut_profiles
                finish_options['timeline_profile']=lut_profiles.for_path(args.timeline_drx)
            # Fail connection checks before a lengthy analysis in the combined workflow.
            r = resolve_connection(require_project=args.current_project) if args.command == 'run' else None
            if r and not Path(args.template).is_file():
                raise ValueError('DRX 템플릿이 없습니다: ' + args.template)
            if r:
                current_id=r.GetProjectManager().GetCurrentProject().GetUniqueId() if args.current_project else None
                for source in sources:
                    if current_id:
                        current=r.GetProjectManager().GetCurrentProject()
                        if not current or current.GetUniqueId()!=current_id:
                            raise RuntimeError('일괄 처리 중 대상 프로젝트가 바뀌어 중단했습니다.')
                    generate_drt(r,source,args.output,args.threshold,args.minimum,args.strength,template=args.template,
                                 project_name=args.project_name,use_current_project=args.current_project,processing_level=args.level,**finish_options,**({"recovery_method":args.recovery_method} if args.command=="run" and args.recovery_method!="current" else {}))
                    session.remember_source(source)
            else:
                export(args.source, args.output, args.threshold, args.minimum, args.strength,processing_level=args.level,**finish_options,**({"recovery_method":args.recovery_method} if args.command=="run" and args.recovery_method!="current" else {}))
    except Exception as exc:
        print('오류: ' + str(exc), file=sys.stderr)
        return 1
    return 0


def connection_details():
    from .resolve_capabilities import diagnostics
    r=resolve_connection();p=r.GetProjectManager().GetCurrentProject()
    return dict(resolve_version=r.GetVersionString(),project=p.GetName(),api_capabilities=diagnostics(p))


def isolated_connection_details():
    import subprocess
    command=[sys.executable] if getattr(sys,'frozen',False) else [sys.executable,'-m','resolve_cut_tool']
    environment=os.environ.copy();environment['PYTHONIOENCODING']='utf-8';environment['PYTHONUTF8']='1'
    try:
        result=subprocess.run([*command,'--resolve-doctor-child'],capture_output=True,timeout=45,env=environment,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError('Resolve 연결 진단 자식 프로세스가 시간 초과되었습니다. Resolve는 종료하지 않았습니다.') from exc
    if result.returncode:
        error=(result.stderr or result.stdout).decode('utf-8','replace')[-2000:]
        raise RuntimeError('Resolve 연결 진단 실패 (종료 코드 0x'+format(result.returncode & 0xffffffff,'08X')+
                           '). Python 런타임 충돌·공식 SDK 경로를 확인하세요. '+error)
    return json.loads(result.stdout.decode('utf-8'))


if __name__ == '__main__':
    raise SystemExit(main())
