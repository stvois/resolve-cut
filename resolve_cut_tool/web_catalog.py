"""Local DI catalog: strict filenames, filesystem evidence, and revisioned approvals."""
import hashlib
import json
import os
import math
import re
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path
from .session import config_path
from . import scene_ids

VIDEO = scene_ids.VIDEO
SCENE = scene_ids.SCENE
EXCLUDE = {'drt', 'drx', 'cache', 'renders', 'render', '.git', '_internal', 'node_modules','old','_old','archive','.resolve-cut-team',
           '.resolve-cut-demo','시퀀스_클로드실행_분석보정','시퀀스_리졸브실행_분석보정'}
ACTIVE = ('queued', 'agent', 'running', 'project_created')


def data_directory():
    return Path(os.environ.get('RESOLVE_CUT_WEB_DATA') or config_path().parent / 'webapp')


def stamp(path):
    path = Path(path).resolve(strict=True)
    stat = path.stat()
    return hashlib.sha256(f'{path}\0{stat.st_size}\0{stat.st_mtime_ns}'.encode()).hexdigest()


def asset(path, root):
    path = path.resolve(strict=True)
    if not path.is_relative_to(root):
        raise ValueError('등록한 루트 밖의 파일은 사용할 수 없습니다.')
    return dict(id=hashlib.sha256(str(path).encode()).hexdigest(), path=str(path), name=path.name,
                format=path.suffix[1:].upper(), revision=stamp(path), bytes=path.stat().st_size)


class Store:
    def __init__(self, directory=None):
        self.directory = Path(directory or data_directory()).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / 'catalog.sqlite3'
        self.lock = threading.RLock()
        with closing(self.connect()) as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,name TEXT,root TEXT UNIQUE,scene_count INTEGER);
            CREATE TABLE IF NOT EXISTS project_demos(project_id TEXT PRIMARY KEY,media_root TEXT,fps REAL);
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,project_id TEXT,scene INTEGER,source TEXT,
              source_stamp TEXT,engine TEXT,level INTEGER,phase TEXT,pid INTEGER,created REAL,updated REAL,details TEXT);
            CREATE UNIQUE INDEX IF NOT EXISTS one_scene_job ON jobs(project_id,scene)
              WHERE phase IN ('queued','agent','running','project_created');
            CREATE TABLE IF NOT EXISTS approvals(project_id TEXT,scene INTEGER,asset_id TEXT,revision TEXT,
              approved INTEGER,updated REAL,PRIMARY KEY(project_id,scene));
            CREATE TABLE IF NOT EXISTS approval_events(id INTEGER PRIMARY KEY,project_id TEXT,scene INTEGER,
              actor TEXT,approved INTEGER,asset_id TEXT,revision TEXT,created REAL);
            ''')
        from . import team_sync
        team_sync.init_schema(self)
        from . import web_state,web_metadata
        web_state.init_schema(self);web_metadata.init_schema(self)
        from . import web_control
        web_control.init_schema(self)
        from . import staffing
        staffing.init_schema(self)
        from . import review_requests
        review_requests.init_schema(self)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def query(self, sql, args=(), one=False):
        with self.lock:
            db = self.connect()
            try:
                with db:
                    result = db.execute(sql, args)
                    rows = [dict(row) for row in result.fetchall()] if result.description else []
                return (rows[0] if rows else None) if one else rows
            finally:
                db.close()

    def projects(self):
        return [self.project(p['id']) for p in self.query('SELECT id FROM projects ORDER BY rowid')]

    def project(self, key):
        project = self.query('SELECT * FROM projects WHERE id=?', (key,), one=True)
        if not project:
            raise ValueError('등록되지 않은 프로젝트입니다.')
        demo = self.query('SELECT * FROM project_demos WHERE project_id=?', (key,), one=True)
        if demo:
            project.update(root=demo['media_root'],demo=True,demo_fps=demo['fps'])
        return project

    def add_project(self, name, root, count=0):
        if not isinstance(name, str) or not name.strip() or len(name) > 100:
            raise ValueError('프로젝트 이름을 1~100자로 입력하세요.')
        path = Path(root).expanduser()
        if not path.is_absolute():
            raise ValueError('루트 폴더는 절대 경로로 입력하세요.')
        path = path.resolve(strict=True)
        if not path.is_dir():
            raise ValueError('영상이 있는 루트 폴더를 지정하세요.')
        count = int(count or 0)
        if not 0 <= count <= 5000:
            raise ValueError('전체 씬 수는 자동(0) 또는 1~5000으로 입력하세요.')
        key = uuid.uuid4().hex
        try:
            self.query('INSERT INTO projects VALUES(?,?,?,?)', (key, name.strip(), str(path), count))
        except sqlite3.IntegrityError:
            raise ValueError('이미 등록된 루트입니다.') from None
        return self.project(key)

    def edit_project(self,key,name,root,count=0):
        with self.lock:
            old=self.project(key)
            if not isinstance(name,str) or not name.strip() or len(name)>100:
                raise ValueError('프로젝트 이름을 1~100자로 입력하세요.')
            path=Path(root).expanduser()
            if not path.is_absolute():raise ValueError('루트 폴더는 절대 경로로 입력하세요.')
            changed=path.resolve()!=Path(old['root'])
            if changed and not path.resolve(strict=True).is_dir():raise ValueError('영상 루트 폴더를 지정하세요.')
            count=int(count or 0)
            if not 0<=count<=5000:raise ValueError('전체 씬 수는 0~5000으로 입력하세요.')
            db=self.connect()
            try:
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    if db.execute("SELECT 1 FROM jobs WHERE project_id=? AND phase IN ('queued','agent','running','project_created')",(key,)).fetchone():
                        raise ValueError('대기·진행 중인 작업이 있어 프로젝트를 수정할 수 없습니다.')
                    if old.get('demo'):
                        db.execute('UPDATE projects SET name=?,scene_count=? WHERE id=?',(name.strip(),count,key))
                        db.execute('UPDATE project_demos SET media_root=? WHERE project_id=?',(str(path.resolve()),key))
                    else:
                        db.execute('UPDATE projects SET name=?,root=?,scene_count=? WHERE id=?',
                                   (name.strip(),str(path.resolve()) if changed else old['root'],count,key))
                    if changed:
                        db.execute('DELETE FROM approvals WHERE project_id=?',(key,))
                        db.execute('DELETE FROM team_links WHERE project_id=?',(key,))
            except sqlite3.IntegrityError:
                raise ValueError('이미 다른 프로젝트에 등록된 루트입니다.') from None
            finally:db.close()
            return self.project(key)

    def delete_project(self,key):
        with self.lock:
            self.project(key);db=self.connect()
            try:
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    if db.execute("SELECT 1 FROM jobs WHERE project_id=? AND phase IN ('queued','agent','running','project_created')",(key,)).fetchone():
                        raise ValueError('대기·진행 중인 작업이 있어 등록을 삭제할 수 없습니다.')
                    # Keep job/approval history and all filesystem/Resolve objects.
                    db.execute('DELETE FROM projects WHERE id=?',(key,))
                    db.execute('DELETE FROM team_links WHERE project_id=?',(key,))
            finally:db.close()

    def jobs(self, project_id=None):
        rows = self.query('SELECT * FROM jobs' + (' WHERE project_id=?' if project_id else '') + ' ORDER BY created DESC',
                          (project_id,) if project_id else ())
        for row in rows:
            row['details'] = json.loads(row['details'])
        from . import web_control
        controls={c['job_id']:c for c in self.query('SELECT * FROM job_controls')}
        for row in rows:
            c=controls.get(row['id'],{})
            row['control']=dict(requested=bool(c.get('requested')),paused=bool(c.get('paused')),reason=c.get('reason'))
        return rows

    def job(self, key):
        row = self.query('SELECT * FROM jobs WHERE id=?', (key,), one=True)
        if not row:
            raise ValueError('작업 기록이 없습니다.')
        row['details'] = json.loads(row['details'])
        from .web_control import get
        row['control']=get(self,key)
        return row

    def update_job(self, key, phase=None, **details):
        with self.lock:
            row = self.job(key)
            row['details'].update(details)
            self.query('UPDATE jobs SET phase=?,updated=?,details=? WHERE id=?',
                       (phase or row['phase'], time.time(), json.dumps(row['details'], ensure_ascii=False), key))
            from . import team_sync
            try:
                team_sync.publish(self, self.job(key))
            except (OSError, ValueError) as exc:
                # The local outcome stays truthful; retain the shared reservation on failure.
                row = self.job(key); row['details']['sync_error'] = str(exc)
                self.query('UPDATE jobs SET details=? WHERE id=?', (json.dumps(row['details'],ensure_ascii=False),key))

    def enqueue(self, project_id, number, source, engine, level,lut=None,recovery_method="balanced",chat_link=None):
        if self.project(project_id).get('demo'):
            raise ValueError('시연용 프로젝트는 실제 보정 작업을 실행하지 않습니다. 시연 채팅의 보내기를 사용하세요.')
        number=scene_ids.require(number)
        from .recovery_options import require
        recovery_method=require(recovery_method)
        if engine not in ('local','claude', 'codex') or type(level) is not int or level not in (1, 2, 3):
            raise ValueError('실행할 AI와 처리 단계를 확인하세요.')
        now = time.time(); key = uuid.uuid4().hex
        with self.lock:
            db=self.connect()
            try:
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    project=db.execute('SELECT root FROM projects WHERE id=?',(project_id,)).fetchone()
                    if not project or not Path(source).resolve().is_relative_to(Path(project['root']).resolve()):
                        raise ValueError('프로젝트 루트가 변경되거나 등록이 삭제되었습니다. 새로고침하세요.')
                    details={'recovery_method':recovery_method}
                    if chat_link is not None:details['chat_link']=chat_link
                    if lut is not None:
                        from . import lut_profiles
                        details['timeline_lut']=lut_profiles.freeze(self,key,project['root'],lut.get('id'),lut.get('revision'))
                    db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                               (key,project_id,number,str(source),stamp(source),engine,level,'queued',0,now,now,json.dumps(details)))
                    from . import team_sync
                    team_sync.reserve(self,dict(id=key,project_id=project_id,scene=number,source=str(source),
                                                engine=engine,level=level,phase='queued',recovery_method=recovery_method))
            except sqlite3.IntegrityError:
                raise ValueError('이 씬은 이미 작업 대기 또는 실행 중입니다.') from None
            finally:db.close()
        return self.job(key)

    def claim(self):
        with self.lock:
            if any(row['phase'] in ACTIVE[1:] for row in self.jobs()):
                return None
            row = next((row for row in reversed(self.jobs()) if row['phase'] == 'queued'), None)
            if row:
                self.update_job(row['id'], 'agent')
            return row


def imported_project(source, root, ignored=()):
    """Read only matching Resolve Cut results; a filename guess is not project evidence."""
    folder = source.parent / 'drt'
    if not folder.is_dir():
        return None
    for report_path in sorted(folder.glob('*/resolve_result.json'), key=lambda p: p.stat().st_mtime_ns, reverse=True):
        try:
            if not report_path.resolve().is_relative_to(root):
                continue
            from .web_state import allowed,artifact
            if not allowed(report_path,root,ignored):continue
            analysis = json.loads(report_path.with_name('analysis.json').read_text(encoding='utf-8'))
            if Path(analysis['metadata']['source']).resolve() != source:
                continue
            report = json.loads(report_path.read_text(encoding='utf-8'))
            if (report.get('status')=='complete' and artifact(report.get('timeline_drt'),root,ignored)
                    and isinstance(report.get('project_id'), str) and report['project_id'] and report.get('project')):
                return dict(id=report['project_id'], name=report['project'], evidence='result', report=str(report_path))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


def scan(store, project_id):
    project = store.project(project_id); root = Path(project['root']).resolve(strict=True)
    from . import web_state
    try:resets,hidden=web_state.context(store,project_id)
    except (OSError,ValueError):resets,hidden={},set()
    seen = set(); sources = {}; fin_directories={}
    if (number:=scene_ids.folder(root.name)) is not None:
        seen.add(number)
    for directory, dirs, files in os.walk(root, followlinks=False):
        folder=Path(directory)
        if folder.name.casefold()=='fin':
            ancestor=next((p for p in (folder.parent,*folder.parents) if p.is_relative_to(root) and scene_ids.folder(p.name) is not None),None)
            if ancestor:fin_directories.setdefault(scene_ids.folder(ancestor.name),set()).add(folder)
        dirs[:] = [d for d in dirs if d.casefold() not in EXCLUDE and not (Path(directory)/d).is_symlink()]
        if Path(directory)==root:
            scene_dirs=[d for d in dirs if scene_ids.folder(d) is not None]
            if scene_dirs:dirs[:]=scene_dirs
        for d in dirs:
            number=scene_ids.folder(d)
            if number is not None: seen.add(number)
        for name in files:
            match = VIDEO.fullmatch(name)
            if match and match[2].upper()=='4K' and folder.name.casefold()=='fin':
                number=scene_ids.require(match[1]);seen.add(number);fin_directories.setdefault(number,set()).add(folder)
            if not match or match[2].upper() != '2K':
                continue
            number = scene_ids.require(match[1]); path = Path(directory) / name
            try:
                if not path.resolve().is_relative_to(root): continue
                item = asset(path, root)
            except OSError:
                continue
            seen.add(number); sources.setdefault(number, []).append(item)
    jobs = store.jobs(project_id)
    from . import staffing
    seen.update(scene_ids.require(k) for k,a in staffing.local(store,project_id)['assignments'].items() if a.get('member_id'))
    approvals = {r['scene']:r for r in store.query('SELECT * FROM approvals WHERE project_id=?', (project_id,))}
    for job in jobs:
        if Path(job['source']).resolve().is_relative_to(root) and scene_ids.parse(job['scene']) is not None:
            seen.add(scene_ids.require(job['scene']))
    seen.update(scene_ids.require(k) for k in approvals if scene_ids.parse(k) is not None)
    maximum = max(project['scene_count'],max((scene_ids.base_number(n) for n in seen),default=0))
    if maximum > 5000:
        raise ValueError('씬 번호가 5000을 넘습니다. 프로젝트 루트와 파일명을 확인하세요.')
    if maximum > project['scene_count']:
        store.query('UPDATE projects SET scene_count=? WHERE id=?',(maximum,project_id))
        project['scene_count']=maximum
    numbers = sorted(set(range(1, maximum + 1)) | seen,key=scene_ids.sort_key)
    events={}
    for event in store.query('SELECT * FROM approval_events WHERE project_id=? ORDER BY id DESC',(project_id,)):
        events.setdefault(event['scene'],event)
    rows = []
    for number in numbers:
        reset=resets.get(str(number),{})
        ignored=reset.get('ignored_dirs',[])
        originals = sorted(sources.get(number, []), key=lambda a:a['path'].casefold())
        finals = {}; recorded = None; media_folders=set(fin_directories.get(number,()))
        for original in originals:
            source = Path(original['path']); parent = source.parent
            fin_folders = [parent] if parent.name.casefold() == 'fin' else [p for p in parent.iterdir() if p.is_dir() and p.name.casefold() == 'fin']
            media_folders.update(fin_folders)
            for fin in fin_folders:
                if not fin.resolve().is_relative_to(root): continue
                for path in fin.iterdir():
                    match = VIDEO.fullmatch(path.name)
                    if path.is_file() and match and scene_ids.parse(match[1]) == number and match[2].upper() == '4K':
                        item = asset(path, root); finals[item['id']] = item
            if not recorded: recorded = imported_project(source, root,ignored)
        finals = sorted(finals.values(), key=lambda a:a['path'].casefold())
        revision = hashlib.sha256(json.dumps(sorted((a['id'],a['revision']) for a in finals)).encode()).hexdigest()
        approval = approvals.get(number)
        approved = bool(finals and approval and approval['approved'] and approval['revision'] == revision
                        and any(a['id'] == approval['asset_id'] for a in finals))
        source_paths={a['path'] for a in originals}
        all_jobs=[j for j in jobs if j['scene']==number]
        row_jobs = [j for j in all_jobs if j['source'] in source_paths and j['id'] not in hidden
                    and not j['details'].get('hidden_after_reset')]
        created = next((p for j in row_jobs if (p:=web_state.local_project(j,root,ignored))),recorded)
        status = 'missing' if not originals else ('approved' if approved else 'review') if finals else 'working' if created else 'ready'
        from .fin_media import inventory
        media=inventory(root,number,media_folders)
        rows.append(dict(number=number, name=scene_ids.label(number), sources=originals, finals=finals,**media,
                         revision=revision, approved=approved, approved_asset=approval['asset_id'] if approved else None,
                         confirmation_version=approval['updated'] if approval else 0,
                         last_confirmation=events.get(number) if events.get(number,{}).get('revision')==revision else None,
                         work_revision=web_state.fingerprint(all_jobs,reset),
                         result_missing=bool(row_jobs and row_jobs[0]['phase']=='complete' and not created),
                         status=status, project=created, job=row_jobs[0] if row_jobs else None))
    from . import team_sync
    return team_sync.overlay(store,project_id,dict(project=project, scenes=rows))


def choose_source(catalog, number, source_id):
    number=scene_ids.require(number)
    row = next((row for row in catalog['scenes'] if row['number'] == number), None)
    if not row:
        raise ValueError('씬이 없습니다.')
    candidates = row['sources']
    selected = next((s for s in candidates if s['id'] == source_id), None) if source_id else candidates[0] if len(candidates) == 1 else None
    if not selected:
        raise ValueError('처리할 2K 원본을 하나 선택하세요.')
    return Path(selected['path'])


def approve(store, project_id, number, asset_id, revision, approved,actor='작업 PC',expected_version=None,expected_request_version=None):
    number=scene_ids.require(number)
    row = next((r for r in scan(store, project_id)['scenes'] if r['number'] == number), None)
    if not row or row['revision'] != revision:
        raise ValueError('4K 파일 구성이 변경되었습니다. 새로고침 후 다시 확인하세요.')
    if approved and not any(a['id'] == asset_id for a in row['finals']):
        raise ValueError('컨펌할 4K 영상을 선택하세요.')
    if expected_version is not None and (type(expected_version) not in (int,float) or not math.isfinite(expected_version)):
        raise ValueError('컨펌 버전을 확인하세요.')
    from . import team_sync
    if team_sync.link(store,project_id):
        return team_sync.approve(store,project_id,row,asset_id,approved,expected_version,actor,expected_request_version)
    with store.lock:
        db=store.connect()
        try:
            with db:
                db.execute('BEGIN IMMEDIATE')
                previous=db.execute('SELECT updated,revision,approved FROM approvals WHERE project_id=? AND scene=?',(project_id,number)).fetchone()
                version=previous['updated'] if previous else 0
                if expected_version is not None and expected_version!=version:
                    raise ValueError('다른 사용자가 컨펌을 변경했습니다. 새로고침 후 확인하세요.')
                from . import review_requests
                review_requests.guard(store,project_id,row,review_requests.local(store,project_id,db),previous,revision,approved,db=db,expected_request_version=expected_request_version)
                now=max(time.time(),version+.000001)
                db.execute('INSERT OR REPLACE INTO approvals VALUES(?,?,?,?,?,?)',
                           (project_id,number,asset_id or '',revision,int(approved),now))
                db.execute('INSERT INTO approval_events(project_id,scene,actor,approved,asset_id,revision,created) VALUES(?,?,?,?,?,?,?)',
                           (project_id,number,actor,int(approved),asset_id or '',revision,now))
        finally:db.close()
