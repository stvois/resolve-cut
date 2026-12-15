"""Shared GUI/CLI entry point: python -m resolve_cut_tool --help."""
import argparse
import json
import os
import sys
from pathlib import Path
from .core import ROOT, export, program
from .resolve_bridge import apply
from .workflow import generate_drt

DEFAULT_TEMPLATE = Path(__file__).with_name('templates') / 'neutral_two_serial.drx'


def resolve_connection():
    candidates = [os.environ.get('RESOLVE_SCRIPT_API', ''),
                  'C:/ProgramData/Blackmagic Design/DaVinci Resolve/Support/Developer/Scripting']
    for folder in candidates:
        if folder and Path(folder, 'Modules').exists():
            sys.path.append(str(Path(folder, 'Modules')))
    try:
        import DaVinciResolveScript
        resolve = DaVinciResolveScript.scriptapp('Resolve')
    except (ImportError, OSError) as exc:
        raise RuntimeError('Resolve Scripting SDK를 불러올 수 없습니다. RESOLVE_SCRIPT_API 경로를 확인하세요.') from exc
    if not resolve:
        raise RuntimeError('Resolve를 열고 외부 스크립팅 Local 설정을 확인하세요. 연결할 수 없습니다.')
    if not resolve.GetProjectManager().GetCurrentProject():
        raise RuntimeError('Resolve에서 대상 SDR Rec.709 프로젝트를 여세요.')
    return resolve


def main():
    parser = argparse.ArgumentParser(description='Resolve Cut — GUI / CLI 컷 분석과 Auto Balance + RGB 계조 복원 + 중립 7노드')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('gui', help='GUI 실행')
    sub.add_parser('doctor', help='FFmpeg / DRX / Resolve API 연결 확인')
    for command in ('analyze', 'run'):
        p = sub.add_parser(command, help='컷 분석만(XML, Resolve 불필요)' if command == 'analyze' else '컷 분석부터 9노드 DRT 저장까지 자동 진행(Resolve 필요)')
        p.add_argument('source')
        p.add_argument('--output', default=str(ROOT / 'output/resolve_cuts'))
        p.add_argument('--threshold', type=float, default=.32)
        p.add_argument('--minimum', type=int, default=12)
        p.add_argument('--strength', type=float, default=.65)
        if command == 'run':
            p.add_argument('--template', default=str(DEFAULT_TEMPLATE))
    p = sub.add_parser('apply', help='분석 결과로 오토밸런스와 정렬된 9노드 DRT 저장')
    p.add_argument('bundle', help='timeline.xml / analysis.json이 들어 있는 결과 폴더')
    p.add_argument('--template', default=str(DEFAULT_TEMPLATE))
    args = parser.parse_args()
    try:
        if args.command == 'gui':
            from .gui import App
            App().mainloop()
        elif args.command == 'doctor':
            result = {'ffmpeg': program('ffmpeg'), 'ffprobe': program('ffprobe'),
                      'template': str(DEFAULT_TEMPLATE), 'template_exists': DEFAULT_TEMPLATE.is_file()}
            r = resolve_connection()
            result.update(resolve_version=r.GetVersionString(), project=r.GetProjectManager().GetCurrentProject().GetName())
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == 'apply':
            apply(resolve_connection(), args.bundle, args.template)
        else:
            # Fail connection checks before a lengthy analysis in the combined workflow.
            r = resolve_connection() if args.command == 'run' else None
            if r and not Path(args.template).is_file():
                raise ValueError('DRX 템플릿이 없습니다: ' + args.template)
            if r:
                generate_drt(r,args.source,args.output,args.threshold,args.minimum,args.strength,template=args.template)
            else:
                export(args.source, args.output, args.threshold, args.minimum, args.strength)
    except Exception as exc:
        print('오류: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
