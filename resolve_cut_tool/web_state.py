"""Artifact-backed display state and audited, non-destructive task resets."""
import hashlib
import json
import time
import uuid
from pathlib import Path

ACTIVE=('queued','agent','running','project_created')


def init_schema(store):
    store.query('CREATE TABLE IF NOT EXISTS scene_resets(project_id TEXT,scene INTEGER,record TEXT,PRIMARY KEY(project_id,scene))')
    store.query('CREATE TABLE IF NOT EXISTS scene_reset_events(id INTEGER PRIMARY KEY,project_id TEXT,scene INTEGER,record TEXT)')


def context(store,key):
    from . import team_sync
    if team_sync.link(store,key):
        data=team_sync.snapshot(store,key)
        return data.get('resets',{}),{j['id'] for j in data['jobs'].values() if j.get('hidden')}
    rows=store.query('SELECT scene,record FROM scene_resets WHERE project_id=?',(key,))
    return {str(r['scene']):json.loads(r['record']) for r in rows},set()


def fingerprint(jobs,reset=None):
    return hashlib.sha256(json.dumps([sorted((j['id'],j['phase'],bool(j.get('hidden') or j.get('details',{}).get('hidden_after_reset'))) for j in jobs),
                                    (reset or {}).get('id')],sort_keys=True).encode()).hexdigest()


def allowed(path,root,ignored=()):
    try:
        path=Path(path).resolve();root=Path(root).resolve()
        if not path.is_relative_to(root):return False
        relative=path.relative_to(root).as_posix().casefold()
        return not any(relative==p.casefold() or relative.startswith(p.casefold().rstrip('/')+'/') for p in ignored)
    except (OSError,ValueError,TypeError):return False


def artifact(path,root,ignored=()):
    if not path or not allowed(path,root,ignored):return False
    try:return Path(path).is_file() and Path(path).stat().st_size>0
    except OSError:return False


def local_project(job,root,ignored):
    project=job['details'].get('project')
    if not project:return None
    if job['phase'] in ACTIVE:return project
    return project if artifact(job['details'].get('drt'),root,ignored) else None


def result_folder(catalog,number):
    row=next((r for r in catalog['scenes'] if r['number']==number),None)
    if not row:return None
    root=Path(catalog['project']['root']).resolve();sources={Path(a['path']).resolve() for a in row['sources']}
    candidates=[];bases=[]
    for source in sources:
        base=source.parent/'drt'
        if not allowed(base,root) or not base.is_dir():continue
        bases.append(base.resolve())
        for child in base.iterdir():
            if not child.is_dir() or not allowed(child,root):continue
            analysis=child/'analysis.json'
            try:
                if analysis.stat().st_size>4*1024*1024:continue
                value=json.loads(analysis.read_text(encoding='utf-8'))
                if Path(value['metadata']['source']).resolve() in sources:candidates.append(child.resolve())
            except (OSError,ValueError,KeyError,TypeError):continue
    return max(candidates or bases,key=lambda p:p.stat().st_mtime_ns) if candidates or bases else None


def open_result(store,key,number):
    import os
    from .web_catalog import scan
    folder=result_folder(scan(store,key),number)
    if not folder or not allowed(folder,store.project(key)['root']):raise ValueError('열 수 있는 결과 폴더가 없습니다.')
    if os.name!='nt':raise ValueError('결과 폴더 열기는 Windows에서 지원합니다.')
    os.startfile(str(folder),'explore')
    return dict(ok=True)


def reset(store,key,number,expected):
    from . import team_sync
    from .web_catalog import scan
    with store.lock:
        catalog=scan(store,key);row=next((r for r in catalog['scenes'] if r['number']==number),None)
        if not row:raise ValueError('등록된 씬이 아닙니다.')
        jobs=[j for j in store.jobs(key) if j['scene']==number]
        if any(j['phase'] in ACTIVE for j in jobs):raise ValueError('실행·대기 중인 작업은 초기화할 수 없습니다.')
        if not expected or expected!=row.get('work_revision'):raise ValueError('작업 상태가 변경되었습니다. 새로고침 후 확인하세요.')
        root=Path(catalog['project']['root']);ignored=set()
        for source in row['sources']:
            base=Path(source['path']).parent/'drt'
            if base.is_dir():
                for folder in base.iterdir():
                    if folder.is_dir() and allowed(folder,root):ignored.add(folder.relative_to(root).as_posix())
        old,_=context(store,key)
        ignored.update(old.get(str(number),{}).get('ignored_dirs',[]))
        record=dict(id=uuid.uuid4().hex,ignored_dirs=sorted(ignored),created=time.time(),actor='작업 PC')
        if team_sync.link(store,key):
            with team_sync.transaction(store,key) as (data,config):
                shared=[j for j in data['jobs'].values() if j['scene']==number]
                if fingerprint(shared,data.get('resets',{}).get(str(number)))!=expected:
                    raise ValueError('다른 PC에서 작업 상태가 변경되었습니다. 새로고침 후 확인하세요.')
                if any(j['phase'] in ACTIVE for j in shared):raise ValueError('다른 PC의 실행·대기 중인 작업은 초기화할 수 없습니다.')
                record['actor']=config['actor']
                data.setdefault('resets',{})[str(number)]=record
                data.setdefault('reset_events',[]).append(dict(scene=number,**record))
                for job in shared:job['hidden']=True
        db=store.connect()
        try:
            with db:
                for job in jobs:
                    job['details']['hidden_after_reset']=True
                    db.execute('UPDATE jobs SET details=? WHERE id=?',(json.dumps(job['details'],ensure_ascii=False),job['id']))
                payload=json.dumps(record,ensure_ascii=False)
                db.execute('INSERT OR REPLACE INTO scene_resets VALUES(?,?,?)',(key,number,payload))
                db.execute('INSERT INTO scene_reset_events(project_id,scene,record) VALUES(?,?,?)',(key,number,payload))
        finally:db.close()
        return dict(ok=True,files_deleted=False,resolve_projects_deleted=False)
