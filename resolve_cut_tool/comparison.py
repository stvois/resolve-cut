"""Local, read-only 2K/4K viewer using the Video Upscaler comparison engine.

Only the comparison renderer/widgets are shared; no upscaler models or pipelines
are loaded. The web endpoint accepts catalog IDs, never arbitrary client paths.
"""
from pathlib import Path
import os
import subprocess
import sys

from .core import program

IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp', '.tif', '.tiff', '.bmp'}


class PipelineError(RuntimeError):
    pass


def find_ffmpeg():
    return program('ffmpeg')


def find_ffprobe():
    return program('ffprobe')


def video_path(value):
    path = Path(value).resolve(strict=True)
    if not path.is_file() or path.suffix.lower() not in ('.mov', '.mp4') or not path.stat().st_size:
        raise ValueError('비교할 MOV/MP4 영상 파일이 없거나 비어 있습니다.')
    return path


def selected_pair(store, key, number, body):
    from .web_catalog import scan, asset
    catalog = scan(store, key)
    row = next((r for r in catalog['scenes'] if r['number'] == number), None)
    if row is None:
        raise ValueError('등록된 씬이 아닙니다.')
    root = Path(catalog['project']['root']).resolve(strict=True)
    pair = []
    for group, id_key, revision_key in (
        ('sources', 'source_id', 'source_revision'), ('finals', 'final_id', 'final_revision')
    ):
        selected = next((a for a in row[group] if a['id'] == body.get(id_key)), None)
        if selected is None:
            raise ValueError('비교할 2K 원본과 fin 폴더의 4K 결과를 선택하세요.')
        current = asset(video_path(selected['path']), root)
        if not body.get(revision_key) or current['revision'] != body[revision_key]:
            raise ValueError('선택한 영상이 변경됐습니다. 새로고침 후 다시 선택하세요.')
        pair.append(Path(current['path']))
    if pair[1].parent != (pair[0].parent / 'fin').resolve():
        raise ValueError('선택한 2K 원본 바로 옆 fin 폴더의 4K 결과를 선택하세요.')
    return tuple(pair)


def viewer_command(original, result):
    command = [sys.executable]
    if not getattr(sys, 'frozen', False):
        command += ['-m', 'resolve_cut_tool']
    return command + ['compare', str(original), str(result)]


def open_scene(store, key, number, body):
    from .scene_actions import enforce
    enforce(store,key,number,'compare')
    original, result = selected_pair(store, key, number, body)
    # The first explicit compare request prepares the pinned native player.
    from .comparison_player import ensure_player
    ensure_player()
    # Fail missing codec/runtime dependencies before accepting the launch.
    find_ffmpeg(); find_ffprobe()
    from .comparison_viewer import Image
    if Image is None:
        raise RuntimeError('비교 런타임(Pillow)이 없습니다. 최신 포터블을 다시 설치하세요.')
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    directory = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent.parent
    child = subprocess.Popen(viewer_command(original, result), stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             # A standalone viewer can outlive its one-file web server.
                             env={**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT':'1'},
                             creationflags=flags, cwd=str(directory))
    return dict(opening=True, pid=child.pid, engine='d3d11', requested_output_bits=10, physical_output_verified=False)


def diagnose_preview(original, result):
    """Real probe/decode check with no Tk root, windows, Resolve, or file writes."""
    from .comparison_viewer import Media, common_range, PreviewSession, compose, MODES
    a, b = (Media.probe(str(video_path(p))) for p in (original, result))
    start, end = common_range(a, b, 0)
    decoder = PreviewSession()
    try:
        frames = []
        for media in (a, b):
            iterator = decoder.reader(media, start, (320, 180), 15, False)
            try:
                frames.append(next(iterator))
            finally:
                iterator.close()
        for mode in MODES.values():
            image = compose(*frames, mode, .5)
            image.load()
        return dict(comparison_support=True, gui_window_created=False, preview_bits=8,
                    original=dict(width=a.width, height=a.height, codec=a.codec),
                    result=dict(width=b.width, height=b.height, codec=b.codec),
                    common_range_seconds=[start, end], decoded_frames=len(frames), comparison_modes=list(MODES.values()))
    finally:
        decoder.cancel()


def show(original, result):
    import tkinter as tk
    original, result = video_path(original), video_path(result)
    from .comparison_player import ensure_player
    ensure_player()
    from .precision_comparison import PrecisionComparisonWindow as ComparisonWindow
    root = tk.Tk()
    root.withdraw()
    try:
        viewer = ComparisonWindow(root, str(original), str(result))
        # Waiting on this window also lets its close() stop decoder processes;
        # the hidden root must not keep a windowless worker alive afterwards.
        root.wait_window(viewer.window)
    finally:
        root.destroy()


def diagnose(original, result):
    from .comparison_player import diagnose_precision
    return diagnose_precision(video_path(original), video_path(result))
