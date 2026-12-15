import sys
for stream in (sys.stdout, sys.stderr):
    if stream and hasattr(stream, 'reconfigure'):
        stream.reconfigure(encoding='utf-8')
from resolve_cut_tool.__main__ import main

if __name__ == '__main__':
    raise SystemExit(main())
