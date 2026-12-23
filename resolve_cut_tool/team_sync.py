"""Opt-in collaboration through a shared media folder; each PC keeps its own DB.

Only cooperative JSON metadata is shared. SMB byte-range locks serialize writes;
the local web/Resolve worker is never exposed on the network by this module.
"""
import contextlib
import hashlib
import json
import os
import socket
import threading
import time
import uuid
from pathlib import Path

FOLDER = '.resolve-cut-team'
ACTIVE = ('queued', 'agent', 'running', 'project_created')


@contextlib.contextmanager
def file_lock(path, timeout=4):
    stream = open(path, 'a+b')
    until = time.monotonic() + timeout
    try:
        while True:
            try:
                stream.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= until:
                    raise ValueError('공유 기록을 다른 PC가 사용 중이거나 잠글 수 없습니다. 잠시 후 다시 시도하세요.') from None
                time.sleep(.05)
        yield
    finally:
        stream.close()


def init_schema(store):
    store.query('CREATE TABLE IF NOT EXISTS team_links(project_id TEXT PRIMARY KEY,team_id TEXT,actor TEXT,device TEXT)')


def link(store, key):
    return store.query('SELECT * FROM team_links WHERE project_id=?', (key,), one=True)


def folder(store, key):
    root = Path(store.project(key)['root']).resolve(strict=True)
    path = root / FOLDER
    if path.is_symlink() or (path.exists() and not path.resolve().is_relative_to(root)):
        raise ValueError('공유 기록 폴더가 영상 루트 밖을 가리킵니다.')
    return path


def read(path, expected=None):
    target = path / 'state.json'
    if target.stat().st_size > 16 * 1024 * 1024:
        raise ValueError('공유 기록 크기가 너무 큽니다. 관리자 확인이 필요합니다.')
    value = json.loads(target.read_text(encoding='utf-8'))
    if (value.get('schema') != 1 or not isinstance(value.get('jobs'), dict)
            or not isinstance(value.get('approvals'), dict) or not isinstance(value.get('events'), list)
            or not isinstance(value.get('id'), str) or expected and value['id'] != expected):
        raise ValueError('공유 기록의 버전 또는 프로젝트가 달라졌습니다. 연결을 확인하세요.')
    return value


def write(path, value):
    # Same-directory replace; readers take the same lock and never consume a temp file.
    temp = path / (uuid.uuid4().hex + '.tmp')
    try:
        with temp.open('x', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False)
            stream.flush(); os.fsync(stream.fileno())
        os.replace(temp, path / 'state.json')
    finally:
        temp.unlink(missing_ok=True)


@contextlib.contextmanager
def transaction(store, key):
    config = link(store, key)
    if not config:
        raise ValueError('공유 폴더 동기화를 먼저 연결하세요.')
    path = folder(store, key)
    with file_lock(path / 'state.lock'):
        data = read(path, config['team_id'])
        yield data, config
        write(path, data)


def snapshot(store, key):
    config = link(store, key)
    if not config:
        return None
    path = folder(store, key)
    with file_lock(path / 'state.lock'):
        return read(path, config['team_id'])


def relative(path, root):
    return Path(path).resolve(strict=True).relative_to(Path(root).resolve(strict=True)).as_posix().casefold()


def signature(path, root):
    stat=Path(path).stat()
    return hashlib.sha256(json.dumps((relative(path,root),stat.st_size,stat.st_mtime_ns)).encode()).hexdigest()


def final_identity(row, root):
    items = {}
    for item in row['finals']:
        path = Path(item['path']); stat = path.stat()
        name = relative(path, root)
        items[item['id']] = (name, stat.st_size, stat.st_mtime_ns)
    revision = hashlib.sha256(json.dumps(sorted(items.values())).encode()).hexdigest()
    return items, revision


def configure(store, key, enabled, actor=None):
    if type(enabled) is not bool:
        raise ValueError('동기화 상태를 확인하세요.')
    if any(j['phase'] in ACTIVE for j in store.jobs(key)):
        raise ValueError('이 PC에 대기·진행 중인 작업이 있어 동기화 설정을 바꿀 수 없습니다.')
    if not enabled:
        current=None
        if link(store,key):
            from .web_catalog import scan
            current=scan(store,key)
            if not current['team'].get('connected'):
                raise ValueError('공유 기록을 읽을 수 없습니다. 연결 복구 후 해제하세요. 기존 기록은 보존했습니다.')
            with store.lock:
                db=store.connect()
                try:
                    with db:
                        for row in current['scenes']:
                            if row['last_confirmation']:
                                event=row['last_confirmation']; now=time.time()
                                db.execute('INSERT OR REPLACE INTO approvals VALUES(?,?,?,?,?,?)',
                                           (key,row['number'],row['approved_asset'] or '',row['revision'],int(row['approved']),now))
                            else:
                                db.execute('DELETE FROM approvals WHERE project_id=? AND scene=?',(key,row['number']))
                finally: db.close()
        store.query('DELETE FROM team_links WHERE project_id=?', (key,))
        if current is not None:
            from . import review_requests
            review_requests.detach(store,key,current)
        return dict(enabled=False)
    actor = str(actor or socket.gethostname()).strip()
    if not actor or len(actor) > 80:
        raise ValueError('담당자 이름을 1~80자로 입력하세요.')
    from .web_catalog import scan
    local = scan(store, key)
    from . import staffing
    local_staff=staffing.local(store,key)
    path = folder(store, key); path.mkdir(exist_ok=True)
    old = link(store, key)
    with file_lock(path / 'state.lock'):
        if (path / 'state.json').exists():
            data = read(path, old['team_id'] if old else None)
        else:
            data = dict(schema=1, id=uuid.uuid4().hex, jobs={}, approvals={}, events=[])
            # Migrate existing confirmations only when creating a new team record.
            for row in local['scenes']:
                if not row['approved']:
                    continue
                items, revision = final_identity(row, local['project']['root'])
                event = dict(scene=row['number'], asset=items[row['approved_asset']][0], revision=revision,
                             approved=True, version=1, actor=actor+' (기존 기록)', created=time.time())
                data['approvals'][str(row['number'])] = event; data['events'].append(event)
            write(path, data)
        if 'staffing' not in data or (data['staffing']==staffing.empty() and local_staff!=staffing.empty()):
            data['staffing']=local_staff
            write(path,data)
        if 'review_requests' not in data:
            from . import review_requests
            data['review_requests']=review_requests.seed_shared(store,key,local,data)
            write(path,data)
        store.query('INSERT OR REPLACE INTO team_links VALUES(?,?,?,?)',
                    (key, data['id'], actor, old['device'] if old else uuid.uuid4().hex))
    return dict(enabled=True, actor=actor, team_id=data['id'])


def overlay(store, key, catalog):
    from . import staffing,review_requests
    config = link(store, key)
    if not config:
        catalog['team'] = dict(enabled=False)
        return review_requests.decorate(store,key,staffing.decorate(store,key,catalog))
    try:
        data = snapshot(store, key)
    except (OSError, ValueError) as exc:
        catalog['team'] = dict(enabled=True, connected=False, actor=config['actor'], error=str(exc))
        # Do not present old local approvals as shared truth during an outage.
        for row in catalog['scenes']:
            row['approved'] = False; row['approved_asset'] = None
            row['last_confirmation'] = None; row['confirmation_version'] = 0
            if row['finals']: row['status'] = 'review'
        staffing.decorate(store,key,catalog,available=False,error='공유 연결을 복구한 뒤 담당자를 변경하세요.')
        catalog['staffing']['shared']=True
        return review_requests.decorate(store,key,catalog,available=False)
    catalog['team'] = dict(enabled=True, connected=True, actor=config['actor'], team_id=data['id'])
    root = catalog['project']['root']
    for row in catalog['scenes']:
        from . import web_state
        all_jobs=[j for j in data['jobs'].values() if j['scene']==row['number']]
        reset=data.get('resets',{}).get(str(row['number']),{})
        row['work_revision']=web_state.fingerprint(all_jobs,reset)
        ignored=reset.get('ignored_dirs',[])
        hidden_ids={j['id'] for j in all_jobs if j.get('hidden')}
        if row['job'] and row['job']['id'] in hidden_ids:
            row['job']=None;row['project']=None
        if row['project'] and row['project'].get('report') and not web_state.allowed(row['project']['report'],root,ignored):
            row['project']=None
        items, revision = final_identity(row, root)
        row['team_revision'] = revision
        event = data['approvals'].get(str(row['number']))
        chosen = next((local for local, item in items.items() if event and item[0] == event['asset']), None)
        valid = event and event['revision'] == revision
        row['approved'] = bool(row['finals'] and valid and event['approved'] and chosen)
        row['approved_asset'] = chosen if row['approved'] else None
        row['confirmation_version'] = event['version'] if event else 0
        row['last_confirmation'] = event if valid else None
        jobs = [j for j in all_jobs if not j.get('hidden')
                and any(relative(a['path'], root) == j['source'] and signature(a['path'],root)==j['source_revision']
                        for a in row['sources'])]
        if jobs:
            # Active work takes priority; versions are per shared transaction, not PC clocks.
            remote = max(jobs, key=lambda j:(j['phase'] in ACTIVE, j['order']))
            stale = remote['phase'] in ACTIVE and time.time() - remote['updated'] > 120
            if remote['device'] != config['device'] or not row['job']:
                row['job'] = dict(id=remote['id'], engine=remote['engine'], level=remote['level'],
                                  phase=remote['phase'], shared=True, actor=remote['actor'], stale=stale,
                                  progress=remote.get('progress'),elapsed_seconds=remote.get('elapsed_seconds'),
                                  failure_code=remote.get('failure_code'),paused=bool(remote.get('paused')),
                                  pause_requested=bool(remote.get('pause_requested')),pause_reason=remote.get('pause_reason'),
                                  details=dict(project=remote.get('project'),recovery_method=remote.get('recovery_method','current')))
            row['team_job'] = dict(id=remote['id'], actor=remote['actor'], phase=remote['phase'], stale=stale)
            output=remote.get('artifact')
            valid_output=bool(output and web_state.artifact(Path(root)/output,root,ignored))
            if remote.get('project') and (remote['phase'] in ACTIVE or valid_output):
                row['project'] = remote['project']
            elif remote['phase']=='complete' and not row['project']:
                row['result_missing']=True
        row['status'] = ('missing' if not row['sources'] else
                         ('approved' if row['approved'] else 'review') if row['finals'] else
                         'working' if row['project'] else 'ready')
    return review_requests.decorate(store,key,staffing.decorate(store,key,catalog,document=data.get('staffing',staffing.empty()),shared=True),data=data)


def approve(store, key, row, asset_id, approved, expected, actor,expected_request_version=None):
    root = store.project(key)['root']
    with transaction(store, key) as (data, config):
        items, revision = final_identity(row, root)
        if row.get('team_revision') != revision:
            raise ValueError('4K 파일 또는 공유 연결이 변경되었습니다. 새로고침 후 확인하세요.')
        previous = data['approvals'].get(str(row['number']))
        version = previous['version'] if previous else 0
        if expected is None or expected != version:
            raise ValueError('다른 사용자가 컨펌을 변경했습니다. 새로고침 후 확인하세요.')
        from . import review_requests
        review_requests.guard(store,key,row,data.get('review_requests',{}),previous,revision,approved,data=data,expected_request_version=expected_request_version)
        event = dict(scene=row['number'], asset=items[asset_id][0] if asset_id in items else '',
                     revision=revision, approved=approved, version=version+1,
                     actor=config['actor'] if actor == '작업 PC' else actor, created=time.time())
        data['approvals'][str(row['number'])] = event
        data['events'].append(event)


def reserve(store, job):
    key = job['project_id']
    if not link(store, key): return
    with transaction(store, key) as (data, config):
        if any(j['scene'] == job['scene'] and j['phase'] in ACTIVE for j in data['jobs'].values()):
            raise ValueError('다른 PC에서 이 씬을 작업 중이거나 중단 확인이 필요합니다. 공유 상태를 확인하세요.')
        order = max((j['order'] for j in data['jobs'].values()), default=0) + 1
        data['jobs'][job['id']] = dict(id=job['id'], scene=job['scene'], source=relative(job['source'], store.project(key)['root']),
                                     source_revision=signature(job['source'],store.project(key)['root']),
                                     actor=config['actor'], device=config['device'], phase=job['phase'],
                                     engine=job['engine'], level=job['level'], updated=time.time(), order=order,
                                     recovery_method=job.get('recovery_method','current'))


def publish(store, job):
    if not link(store, job['project_id']): return
    with transaction(store, job['project_id']) as (data, config):
        target = data['jobs'].get(job['id'])
        if (not target or target['device'] != config['device'] or target.get('hidden')
                or target['phase'] not in ACTIVE and target['phase']!=job['phase']):
            raise ValueError('공유 작업 소유권이 바뀌었습니다. 자동 재시작하지 않습니다.')
        target['phase'] = job['phase']; target['updated'] = time.time() if job['phase'] in ACTIVE else job['updated']
        from .web_progress import metrics
        target.update(metrics(job))
        project = job['details'].get('project')
        if project: target['project'] = {k:project[k] for k in ('id','name')}
        drt=job['details'].get('drt')
        if drt:
            try:target['artifact']=relative(drt,store.project(job['project_id'])['root'])
            except (ValueError,OSError):pass


def enrich_history(store):
    from .web_progress import metrics
    for project in store.projects():
        key=project['id']
        if not link(store,key):continue
        jobs=[j for j in store.jobs(key) if j['phase'] not in ACTIVE and not j['details'].get('hidden_after_reset')]
        if not jobs:continue
        try:
            with transaction(store,key) as (data,config):
                for job in jobs:
                    target=data['jobs'].get(job['id'])
                    if target and target['device']==config['device'] and target['phase']==job['phase'] and not target.get('hidden'):
                        target.update(metrics(job))
        except (OSError,ValueError):pass


@contextlib.contextmanager
def worker_guard(store, job):
    if not link(store, job['project_id']):
        yield; return
    with file_lock(folder(store, job['project_id']) / f'scene-{job["scene"]}.lock', timeout=0):
        publish(store, store.job(job['id']))
        stop = threading.Event()
        def heartbeat():
            while not stop.wait(10):
                try:
                    current = store.job(job['id'])
                    if current['phase'] not in ACTIVE: return
                    publish(store,current)
                except (OSError,ValueError):
                    pass  # Do not release another PC's reservation during a network outage.
        thread=threading.Thread(target=heartbeat,daemon=True); thread.start()
        try: yield
        finally: stop.set(); thread.join(timeout=5)


def release(store, key, job_id):
    with transaction(store, key) as (data, config):
        job = data['jobs'].get(job_id)
        if not job or job['phase'] not in ACTIVE or time.time() - job['updated'] <= 120:
            raise ValueError('2분 이상 갱신되지 않은 작업만 중단 확인 후 해제할 수 있습니다.')
        with file_lock(folder(store, key) / f'scene-{job["scene"]}.lock', timeout=0):
            job.update(phase='interrupted', updated=time.time(), released_by=config['actor'])


def audit(store, key):
    data = snapshot(store, key)
    return list(reversed(data['events'][-100:])) if data else None
