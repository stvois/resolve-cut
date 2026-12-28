"""Build the bundled manual into one offline HTML file, without user data."""
import hashlib
import os
import tempfile
from pathlib import Path

ASSETS=Path(__file__).with_name('web_assets')
DOWNLOAD_NAME='ResolveCut_사용매뉴얼_공유용.html'


def render():
    html=(ASSETS/'manual.html').read_text(encoding='utf-8')
    css=(ASSETS/'manual.css').read_text(encoding='utf-8')
    js=(ASSETS/'manual.js').read_text(encoding='utf-8')
    if '</style' in css.lower() or '</script' in js.lower():raise ValueError('매뉴얼 내장 리소스를 확인하세요.')
    style='<link rel="stylesheet" href="manual.css">';script='<script src="manual.js" defer></script>'
    if html.count(style)!=1 or html.count(script)!=1:raise ValueError('매뉴얼 리소스 연결을 확인하세요.')
    html=html.replace(style,'<style>\n'+css+'\n</style>').replace(script,'')
    html=html.replace('<html lang="ko">','<html lang="ko" data-standalone="true">',1)
    html=html.replace('</body>','<script>\n'+js+'\n</script></body>',1)
    html=html.replace('작업자용 가이드 · 현재 설치본 기준','공유용 HTML · 앱 설치 없이 열기')
    html=html.replace('Resolve Cut · 이 설치본에 포함된 로컬 매뉴얼입니다. 인터넷 연결 없이 열 수 있습니다.','Resolve Cut · 독립형 공유 매뉴얼입니다. 이 HTML 파일 하나만 전달하세요.<br>앱·서버 설치나 인터넷 연결 없이 브라우저에서 열립니다.')
    return html.encode('utf-8')


def local_copy(directory=None):
    """Keep the user-opened GUI document usable after one-file extraction ends."""
    content=render();folder=Path(directory) if directory else Path(tempfile.gettempdir())/'ResolveCut'/'manual'
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/('manual-'+hashlib.sha256(content).hexdigest()[:20]+'.html')
    if path.is_symlink():raise ValueError('매뉴얼 캐시 경로를 확인하세요.')
    if path.is_file() and path.read_bytes()==content:return path
    temporary=None
    try:
        with tempfile.NamedTemporaryFile(dir=folder,suffix='.next',delete=False) as stream:
            temporary=Path(stream.name);stream.write(content)
        os.replace(temporary,path)
    finally:
        if temporary and temporary.exists():temporary.unlink()
    return path
