"""Pinned upstream mpv acquisition and nonvisual high-depth diagnostics.

mpv is fetched directly from its upstream distributor, not redistributed inside
Resolve Cut. Only the comparison-specific renderer/scripts ship with our EXEs.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import urllib.request

from .session import config_path

RESOURCE_DIR = Path(__file__).resolve().parent
USER_DATA_DIR = Path(os.environ.get('RESOLVE_CUT_COMPARE_DATA') or config_path().parent/'comparison')
VERSION = '20261111-bcde6b93cc'
ARCHIVE_URL = 'https://github.com/shinchiro/mpv-winbuild-cmake/releases/download/20261111/mpv-x86_64-20261111-git-bcde6b93cc.7z'
ARCHIVE_SHA256 = 'f259b5fd4b5c395617c948a4fadcdf55bba1c5282fb7c13e88626b3f71072baf'
ARCHIVE_BYTES = 34181485
FILES = {'mpv.exe':'3ea89fe7a4284b25dff3c72e1bde83e27324c90cfc4a074fe679293d19ee7c85',
         'd3dcompiler_43.dll':'4b074a3976399dc735484f5d43d04b519b7bdee8ac719d9ab8ed6bd4e6be0345'}
EXTRACTOR_URL = 'https://github.com/ip7z/7zip/releases/download/26.06/7zr.exe'
EXTRACTOR_SHA256 = 'e80db2dad715a6c5adabe292d31ed54e11f4e9b99ca349827b50573b175891bc'
EXTRACTOR_BYTES = 600064
HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
INSTALL_LOCK = threading.RLock()


def digest(path):
    with Path(path).open('rb') as stream:
        value=hashlib.sha256()
        for block in iter(lambda:stream.read(1024*1024),b''):value.update(block)
        return value.hexdigest()


def player_status():
    folder=USER_DATA_DIR/'players'/VERSION
    valid=all((folder/name).is_file() and digest(folder/name)==expected for name,expected in FILES.items())
    return dict(available=valid,version=VERSION,path=str(folder/'mpv.exe') if valid else None,
                upstream=ARCHIVE_URL,requested_output_bits=10,physical_output_verified=False)


def find_mpv():
    state=player_status()
    return state['path'] or ''


def _download_verified(url, destination, expected_bytes, expected_sha256, label):
    request=urllib.request.Request(url,headers={'User-Agent':'ResolveCut-Comparison'})
    count=0
    with urllib.request.urlopen(request,timeout=60) as response,destination.open('wb') as output:
        while chunk:=response.read(1024*1024):
            count+=len(chunk)
            if count>expected_bytes:
                raise ValueError(label+' 다운로드 크기가 일치하지 않습니다.')
            output.write(chunk)
    if count!=expected_bytes or digest(destination)!=expected_sha256:
        raise ValueError(label+' 다운로드 크기/SHA-256 검증에 실패했습니다.')


def ensure_player():
    with INSTALL_LOCK:
        found=find_mpv()
        if found:return found
        folder=USER_DATA_DIR/'players'/VERSION
        if folder.exists():
            raise RuntimeError('GPU 플레이어 캐시 검증에 실패했습니다. comparison-player status로 경로를 확인하세요. 자동 실행하지 않았습니다.')
        folder.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.prepare-',dir=folder.parent) as temporary:
            temporary=Path(temporary);archive=temporary/'player.7z'
            try:
                _download_verified(ARCHIVE_URL,archive,ARCHIVE_BYTES,ARCHIVE_SHA256,'GPU 플레이어')
                # Windows 10's inbox bsdtar cannot decode this upstream archive.
                # Run only the pinned, verified standalone 7zr in our temporary
                # folder; never replace system files or use an arbitrary PATH tool.
                extractor=temporary/'7zr.exe'
                _download_verified(EXTRACTOR_URL,extractor,EXTRACTOR_BYTES,EXTRACTOR_SHA256,'7-Zip 압축 해제기')
                stage=temporary/'player';stage.mkdir()
                subprocess.run([str(extractor),'x',str(archive),'-o'+str(stage),'-y','-bd','-bb0','--',*FILES],
                               cwd=temporary,check=True,capture_output=True,timeout=60,creationflags=HIDDEN)
                if not all(digest(stage/name)==expected for name,expected in FILES.items()):
                    raise ValueError('GPU 플레이어 실행 파일 검증에 실패했습니다.')
                (stage/'UPSTREAM.json').write_text(json.dumps(dict(url=ARCHIVE_URL,sha256=ARCHIVE_SHA256,
                    source='https://github.com/shinchiro/mpv-winbuild-cmake/tree/20261111',
                    license='https://github.com/mpv-player/mpv/blob/bcde6b93cc/LICENSE.GPL',
                    extractor=dict(url=EXTRACTOR_URL,sha256=EXTRACTOR_SHA256,
                                   source='https://github.com/ip7z/7zip/tree/26.06',
                                   license='https://www.7-zip.org/license.txt')),indent=2),encoding='utf-8')
                try:stage.rename(folder)
                except OSError:
                    if not find_mpv():raise
            except Exception as exc:
                raise RuntimeError('GPU 플레이어 준비 실패. 최초 1회 인터넷 연결이 필요합니다. '+str(exc)) from exc
        return find_mpv()


class PipelineCancelled(Exception):
    pass


class SnapshotExport:
    """Cancelable FFmpeg PNG export; no upscaler code or models."""
    def __init__(self):
        self.cancel_event=threading.Event();self.lock=threading.Lock();self.process=None

    def cancel(self):
        self.cancel_event.set()
        with self.lock:
            if self.process and self.process.poll() is None:self.process.terminate()

    def _run_process(self,command):
        from .comparison import PipelineError
        with self.lock:
            if self.cancel_event.is_set():raise PipelineCancelled()
            self.process=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                                          stderr=subprocess.PIPE,creationflags=HIDDEN)
        try:
            try:_,error=self.process.communicate(timeout=180)
            except subprocess.TimeoutExpired:
                self.process.kill();self.process.communicate();raise PipelineError('PNG 저장 시간이 초과되었습니다.')
            if self.cancel_event.is_set():raise PipelineCancelled()
            if self.process.returncode:raise PipelineError(error.decode('utf-8','replace')[-2000:])
        finally:
            with self.lock:self.process=None


def diagnose_precision(original,result):
    """Decode/compose to RGB16 PNG through mpv's image VO; never create a window.

    This proves the installed native player's high-depth video pipeline, not
    physical D3D11 output. A real display can only be assessed in the viewer.
    """
    from .comparison_viewer import Media,common_range
    from .precision_comparison import filter_graph,OUTPUT_MODES,output_format
    from .comparison import find_ffprobe,find_ffmpeg
    player=find_mpv()
    if not player:raise RuntimeError('comparison-player install로 GPU 플레이어를 먼저 준비하세요.')
    a,b=Media.probe(str(original)),Media.probe(str(result));overlap=common_range(a,b,0)
    with tempfile.TemporaryDirectory(prefix='resolve-cut-precision-') as temporary:
        graph=filter_graph('wipe',1024,128,.5)
        command=[player,'--no-config','--terminal=no','--audio=no','--sub=no','--hwdec=no',
                 '--vo=image','--vo-image-format=png','--vo-image-high-bit-depth=yes',
                 '--vo-image-outdir='+temporary,'--frames=1','--external-file='+str(result),
                 '--lavfi-complex='+graph,str(original)]
        outcome=subprocess.run(command,capture_output=True,timeout=90,creationflags=HIDDEN)
        files=list(Path(temporary).glob('*.png'))
        if outcome.returncode or len(files)!=1:
            raise RuntimeError('네이티브 고정밀 프레임 검사 실패: '+outcome.stderr.decode('utf-8','replace')[-2000:])
        probe=subprocess.run([find_ffprobe(),'-v','error','-show_streams','-of','json',str(files[0])],
                             capture_output=True,check=True,timeout=20,creationflags=HIDDEN)
        stream=json.loads(probe.stdout)['streams'][0]
        if stream['pix_fmt']!='rgb48be':raise RuntimeError('16비트 RGB 비교 프레임을 확인하지 못했습니다.')
        import numpy as np
        decoded=subprocess.run([find_ffmpeg(),'-v','error','-i',str(files[0]),'-frames:v','1',
                                '-f','rawvideo','-pix_fmt','rgb48le','pipe:1'],capture_output=True,
                               check=True,timeout=30,creationflags=HIDDEN)
        levels=int(len(np.unique(np.frombuffer(decoded.stdout,dtype='<u2').reshape(-1,3)[:,0])))

    return dict(comparison_support=True,engine='d3d11',requested_output_bits=10,headless_frame_bits=16,
                headless_red_levels=levels,headless_mode_verified='wipe',
                physical_output_verified=False,gpu_swapchain_verified=False,gui_window_created=False,
                player_version=VERSION,common_range_seconds=list(overlap),
                original=dict(width=a.width,height=a.height,codec=a.codec,bit_depth=a.bit_depth),
                result=dict(width=b.width,height=b.height,codec=b.codec,bit_depth=b.bit_depth),
                comparison_modes=['side','stack','wipe','horizontal','overlay','difference','blink','original'],
                default_output_format=output_format(OUTPUT_MODES[2],max(a.bit_depth,b.bit_depth)))
