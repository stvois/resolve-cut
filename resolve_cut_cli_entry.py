import sys
from pathlib import Path
if getattr(sys,'frozen',False) and Path(sys.executable).stem=='ResolveCutWeb' and len(sys.argv)==1:
    sys.argv.append('web')
for stream in (sys.stdout, sys.stderr):
    if stream and hasattr(stream, 'reconfigure'):
        stream.reconfigure(encoding='utf-8')
from resolve_cut_tool.__main__ import main

if __name__ == '__main__':
    raise SystemExit(main())
