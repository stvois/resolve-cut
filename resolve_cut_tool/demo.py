"""Explicit, local-only demonstration playback. Never calls Resolve or an AI CLI."""
import hashlib
import json
import math
import os
import re
import subprocess
import threading
import time
import uuid
from pathlib import Path

SCENE = '56_2'
FOLDERS = {'claude': ('시퀀스_클로드실행_분석보정', 'claude_run_'),
           'resolve': ('시퀀스_리졸브실행_분석보정', 'resolve_run_')}
PREFILL = 'S56_2 씬을 1단계 빠르게 · ai애니노드버전2 · 기본 LUT로 분석·보정하는 시연을 시작해줘.'


def fps_value(value):
    if type(value) not in (int, float) or not math.isfinite(value) or not 1 <= value <= 60:
        raise ValueError('시연 시퀀스 FPS는 1~60으로 입력하세요.')
    return float(value)


def create(store, name, root, count=0, fps=30):
    """Own registration and state, even when a real project uses the same media root."""
    fps = fps_value(fps)
    path = Path(root).expanduser()
    if not path.is_absolute() or not path.resolve(strict=True).is_dir():
        raise ValueError('시연할 영상 루트 폴더의 절대 경로를 입력하세요.')
    # The unique projects.root is an empty local registration directory. All public
    # project views expose media_root instead; no links or user files are created.
    local = store.directory/'demo-projects'/uuid.uuid4().hex
    local.mkdir(parents=True)
    project = store.add_project(name, str(local), count)
    store.query('INSERT INTO project_demos VALUES(?,?,?)', (project['id'], str(path.resolve()), fps))
    return store.project(project['id'])


def locate(root):
    """Search only this registered root; never another drive or a result archive."""
    from . import scene_ids
    root = Path(root).resolve(strict=True)
    matches = []
    visited = 0
    for directory, dirs, _ in os.walk(root, followlinks=False):
        visited += 1
        if visited > 20000:
            raise ValueError('검색 범위가 너무 큽니다. S56_2에 가까운 영상 루트를 지정하세요.')
        parent = Path(directory)
        dirs[:] = [d for d in dirs if d.casefold() not in
                   {'drt', 'drx', 'fin', '.resolve-cut-demo', '.resolve-cut-team', '.git', 'node_modules'}
                   and not d.startswith('시퀀스_') and not (parent/d).is_symlink()]
        if scene_ids.folder(parent.name) == SCENE and parent.resolve().is_relative_to(root):
            if all((parent/name).is_dir() for name, _ in FOLDERS.values()) or (parent/'.resolve-cut-demo').is_dir():
                matches.append(parent)
    if not matches:
        raise ValueError('등록 루트에서 시퀀스 또는 .resolve-cut-demo 캐시가 있는 S56_2 씬을 찾지 못했습니다.')
    if len(matches) != 1:
        raise ValueError('S56_2 시연 폴더가 여러 개입니다. 사용할 씬에 가까운 루트로 수정하세요.')
    return matches[0]


def sequence(folder, prefix):
    if folder.is_symlink(): raise ValueError('시퀀스 폴더에 외부 링크를 사용할 수 없습니다.')
    pattern = re.compile(re.escape(prefix)+r'([0-9]{5})\.jpg$', re.I)
    files = sorted((p for p in folder.iterdir() if pattern.fullmatch(p.name)), key=lambda p: p.name)
    if not files:
        raise ValueError('시연 JPG 시퀀스가 없습니다: '+folder.name)
    numbers = [int(pattern.fullmatch(p.name)[1]) for p in files]
    if numbers != list(range(numbers[0], numbers[0]+len(files))):
        raise ValueError('시연 시퀀스에 빠진 프레임이 있습니다: '+folder.name)
    root = folder.resolve(strict=True)
    signature = hashlib.sha256()
    for p in files:
        if p.is_symlink() or not p.resolve(strict=True).is_relative_to(root):
            raise ValueError('시퀀스에 외부 링크를 사용할 수 없습니다.')
        st = p.stat()
        if not st.st_size: raise ValueError('빈 시연 프레임이 있습니다.')
        signature.update(f'{p.name}:{st.st_size}:{st.st_mtime_ns}\n'.encode())
    return dict(count=len(files), start=numbers[0], signature=signature.hexdigest())


def layout(project):
    scene = locate(project['root'])
    fps = fps_value(project['demo_fps'])
    cache = scene/'.resolve-cut-demo'/('fps-'+format(fps, 'g'))
    # Reject redirection of derived files outside the scene.
    if cache.parent.is_symlink() or cache.is_symlink() or not cache.resolve().is_relative_to(scene.resolve()):
        raise ValueError('시연 캐시 경로에 외부 링크를 사용할 수 없습니다.')
    present = [(scene/name).is_dir() for name,_ in FOLDERS.values()]
    if not any(present):
        # A portable scene needs only this small prepared cache, not thousands of JPGs.
        try: saved = json.loads((cache/'manifest.json').read_text(encoding='utf-8'))['source']
        except (OSError,ValueError,KeyError):raise ValueError('JPG 시퀀스와 완성된 시연 캐시가 없습니다.') from None
        tracks=saved.get('tracks',{})
        if saved.get('format')!=1 or saved.get('fps')!=fps or set(tracks)!=set(FOLDERS) or any(
            not isinstance(t,dict) or type(t.get('count')) is not int or not 1<=t['count']<=1000000
            or type(t.get('start')) is not int or t['start']<0 or not isinstance(t.get('signature'),str) for t in tracks.values()):
            raise ValueError('시연 캐시 정보가 올바르지 않습니다. 원본 시퀀스로 다시 준비하세요.')
    else:
        if not all(present):raise ValueError('두 JPG 시퀀스 폴더를 함께 보관하거나 완성된 캐시만 사용하세요.')
        tracks = {key: sequence(scene/name, prefix) for key, (name, prefix) in FOLDERS.items()}
    spec = dict(format=1, fps=fps, tracks=tracks)
    return scene, cache, spec


class Demos:
    def __init__(self, app):
        self.app = app
        self.store = app.store
        self.lock = threading.RLock()
        self.states = {}
        self.threads = {}
        self.cancelled = {}
        self.store.query('CREATE TABLE IF NOT EXISTS demo_playbacks(project_id TEXT PRIMARY KEY,text TEXT,position REAL,updated REAL,status TEXT)')
        self.store.query("UPDATE demo_playbacks SET status='paused' WHERE status='playing'")

    def project(self, key):
        project = self.store.project(key)
        if not project.get('demo'): raise ValueError('시연용 프로젝트에서만 사용할 수 있습니다.')
        return project

    def view(self, key):
        self.project(key)
        with self.lock:
            state = dict(self.states.get(key, dict(phase='unprepared')))
        row = self.store.query('SELECT * FROM demo_playbacks WHERE project_id=?', (key,), one=True)
        elapsed = row['position'] if row else 0
        status = row['status'] if row else 'idle'
        # Server restart never resumes or invents processing. Playback position is
        # driven by the browser, not a simulated Resolve worker or wall-clock job.
        return dict(demo=True, scene=SCENE, prefill=PREFILL, **state,
                    playback=dict(status=status, position=elapsed, text=row['text'] if row else ''))

    def prepare(self, key):
        project = self.project(key)
        with self.lock:
            if self.threads.get(key) and self.threads[key].is_alive(): return self.view(key)
            self.states[key] = dict(phase='preparing', track=None, done=0, total=None)
            cancel = threading.Event(); self.cancelled[key] = cancel
            thread = threading.Thread(target=self._prepare, args=(project, cancel), daemon=True)
            self.threads[key] = thread; thread.start()
        return self.view(key)

    def _prepare(self, project, cancel):
        key = project['id']; process = None
        try:
            from .core import program
            from .web_jobs import exclusive
            scene, cache, spec = layout(project)
            cache.mkdir(parents=True, exist_ok=True)
            manifest = cache/'manifest.json'
            if any((cache/name).is_symlink() for name in ('manifest.json','prepare.log','prepare.lock','claude.mp4','resolve.mp4')):
                raise ValueError('시연 캐시 파일에 링크를 사용할 수 없습니다.')
            try: previous = json.loads(manifest.read_text(encoding='utf-8'))
            except (OSError, ValueError): previous = {}
            valid = previous.get('source') == spec and all((cache/(k+'.mp4')).is_file() and
                    (cache/(k+'.mp4')).stat().st_size > 0 and (cache/(k+'.mp4')).stat().st_size == previous.get('bytes', {}).get(k)
                    for k in FOLDERS)
            if not valid:
                if not all((scene/name).is_dir() for name,_ in FOLDERS.values()):
                    raise ValueError('시연 캐시가 손상됐고 원본 JPG가 없습니다. 완성된 캐시 또는 두 시퀀스 폴더를 복사하세요.')
                with exclusive(cache/'prepare.lock'):
                    for track, (name, prefix) in FOLDERS.items():
                        if cancel.is_set() or self.app.stop.is_set():raise InterruptedError('시연 캐시 준비를 중지했습니다.')
                        info = spec['tracks'][track]
                        with self.lock: self.states[key] = dict(phase='preparing', track=track, done=0, total=info['count'])
                        temp = cache/(uuid.uuid4().hex+'.mp4')
                        try:
                            args = [program('ffmpeg'), '-v', 'error', '-nostdin', '-y', '-framerate', str(spec['fps']),
                                    '-start_number', str(info['start']), '-i', str(scene/name/(prefix+'%05d.jpg')),
                                    '-frames:v', str(info['count']), '-an', '-c:v', 'libx264', '-preset', 'veryfast',
                                    '-crf', '20', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-threads', '4',
                                    '-progress', 'pipe:1', '-nostats', str(temp)]
                            # stderr goes to a local bounded-on-disk log, never to team/AI.
                            with (cache/'prepare.log').open('wb') as log:
                                process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=log,
                                    stdin=subprocess.DEVNULL, encoding='utf-8', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                                def stop_process():
                                    while process.poll() is None:
                                        if cancel.wait(.2) or self.app.stop.is_set():
                                            if process.poll() is None: process.terminate()
                                            return
                                watcher = threading.Thread(target=stop_process, daemon=True); watcher.start()
                                for line in process.stdout:
                                    if line.startswith('frame='):
                                        with self.lock: self.states[key]['done'] = min(int(line.split('=',1)[1]), info['count'])
                                code = process.wait(); watcher.join(timeout=1)
                            if cancel.is_set() or self.app.stop.is_set(): raise InterruptedError('시연 캐시 준비를 중지했습니다.')
                            if code or not temp.is_file() or not temp.stat().st_size:
                                raise ValueError('시연 영상 준비 실패. 씬의 .resolve-cut-demo/prepare.log를 확인하세요.')
                            os.replace(temp, cache/(track+'.mp4'))
                        finally:
                            if temp.is_file(): temp.unlink()
                    # No absolute source paths; this cache can move with S56_2.
                    manifest.write_text(json.dumps(dict(source=spec, bytes={k:(cache/(k+'.mp4')).stat().st_size for k in FOLDERS}), ensure_ascii=False), encoding='utf-8')
            duration = max(i['count']/spec['fps'] for i in spec['tracks'].values())
            with self.lock: self.states[key] = dict(phase='ready', duration=duration, fps=spec['fps'], cached=valid)
        except Exception as exc:
            with self.lock: self.states[key] = dict(phase='failed', error=str(exc))
        finally:
            if process and process.poll() is None: process.terminate(); process.wait(timeout=10)

    def busy(self, key=None):
        with self.lock:
            return any(t.is_alive() for k,t in self.threads.items() if key is None or k==key)

    def save(self, key, body):
        state = self.view(key)
        action = body.get('action')
        if action == 'cancel-prepare':
            if key in self.cancelled: self.cancelled[key].set()
            return self.view(key)
        if action not in ('send', 'pause', 'play', 'position', 'complete', 'restart'):
            raise ValueError('시연 재생 명령을 확인하세요.')
        if state['phase'] != 'ready': raise ValueError('시연 영상 준비가 끝난 뒤 재생하세요.')
        old = state['playback']; text = body.get('text') if action=='send' else old['text']
        if action == 'send' and (not isinstance(text, str) or not text.strip() or len(text) > 8000):
            raise ValueError('시연 시작 메시지를 입력하세요.')
        if action!='send' and not old['text']:raise ValueError('시연 시작 메시지를 먼저 보내세요.')
        position = body.get('position', old['position'])
        if type(position) not in (int, float) or not math.isfinite(position) or not 0 <= position <= state['duration']+.5:
            raise ValueError('시연 재생 위치가 잘못됐습니다.')
        status = {'send':'playing', 'play':'playing', 'pause':'paused', 'complete':'complete', 'restart':'playing'}.get(action, old['status'])
        if action in ('send', 'restart'): position = 0
        self.store.query('INSERT OR REPLACE INTO demo_playbacks VALUES(?,?,?,?,?)', (key, text, position, time.time(), status))
        return self.view(key)

    def media(self, key, track):
        project = self.project(key)
        if track not in FOLDERS or self.view(key)['phase'] != 'ready': raise ValueError('준비된 시연 영상이 없습니다.')
        # Resolve again from the registered root after a move. Never trust a URL path.
        scene = locate(project['root'])
        file = scene/'.resolve-cut-demo'/('fps-'+format(project['demo_fps'], 'g'))/(track+'.mp4')
        from .web_catalog import asset
        if file.is_symlink(): raise ValueError('시연 영상에 외부 링크를 사용할 수 없습니다.')
        return asset(file, scene.resolve())
