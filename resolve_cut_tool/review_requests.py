"""An explicit, revision-bound handoff before 4K confirmation is permitted."""
import json
import time
from . import scene_ids
from .web_state import fingerprint,ACTIVE


def auxiliary_busy(store,key,number):
    tables={r['name'] for r in store.query("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('preview_jobs','scene_chats')")}
    if 'preview_jobs' in tables and store.query("SELECT id FROM preview_jobs WHERE project_id=? AND scene=? AND phase IN ('queued','running') LIMIT 1",(key,number),one=True):return True
    return bool('scene_chats' in tables and store.query("SELECT id FROM scene_chats WHERE project_id=? AND scene=? AND status='thinking' LIMIT 1",(key,str(number)),one=True))


def init_schema(store):
    store.query('CREATE TABLE IF NOT EXISTS review_state(project_id TEXT,root TEXT,document TEXT,PRIMARY KEY(project_id,root))')


def local(store,key,db=None):
    root=store.project(key)['root']
    row=(db.execute('SELECT document FROM review_state WHERE project_id=? AND root=?',(key,root)).fetchone() if db else
         store.query('SELECT document FROM review_state WHERE project_id=? AND root=?',(key,root),one=True))
    return json.loads(row['document']) if row else {}


def cache(store,key,records,db=None):
    root=store.project(key)['root'];old=local(store,key,db)
    if old==records:return
    args=(key,root,json.dumps(records,ensure_ascii=False,sort_keys=True))
    if db:db.execute('INSERT OR REPLACE INTO review_state VALUES(?,?,?)',args)
    else:store.query('INSERT OR REPLACE INTO review_state VALUES(?,?,?)',args)


def work(store,key,number,data=None,db=None):
    if data is not None:
        jobs=[j for j in data['jobs'].values() if j['scene']==number]
        reset=data.get('resets',{}).get(str(number),{})
    else:
        jobs=(list(db.execute('SELECT * FROM jobs WHERE project_id=? AND scene=?',(key,number))) if db else
              store.query('SELECT * FROM jobs WHERE project_id=? AND scene=?',(key,number)))
        jobs=[dict(j) for j in jobs]
        for j in jobs:
            if isinstance(j.get('details'),str):j['details']=json.loads(j['details'])
        row=(db.execute('SELECT record FROM scene_resets WHERE project_id=? AND scene=?',(key,number)).fetchone() if db else
             store.query('SELECT record FROM scene_resets WHERE project_id=? AND scene=?',(key,number),one=True))
        reset=json.loads(row['record']) if row else {}
    busy=any(j['phase'] in ACTIVE and not (j.get('hidden') or j.get('details',{}).get('hidden_after_reset')) for j in jobs)
    return fingerprint(jobs,reset),busy


def effective(row,record,revision,work_revision):
    if record is None:
        # Keep real pre-upgrade confirmations/revocations; discovery alone is not a handoff.
        return bool(row.get('last_confirmation'))
    return bool(record.get('requested') is True and record.get('revision')==revision and record.get('work_revision')==work_revision)


def output_snapshot(row,root):
    from .team_sync import relative,signature
    return {relative(item['path'],root):signature(item['path'],root) for item in row['finals']}


def is_reworking(row,record,root,busy=False):
    if not record or record.get('reworking') is not True:return False
    baseline=record.get('outputs')
    if not isinstance(baseline,dict) or any(not isinstance(k,str) or not isinstance(v,str) for k,v in baseline.items()):raise ValueError('재작업 기준 파일 기록을 확인하세요.')
    if busy:return True
    movies=[a for a in row['finals'] if str(a.get('format','')).upper()=='MOV']
    preferred=movies if movies or any(k.endswith('.mov') for k in baseline) else row['finals']
    from .team_sync import relative,signature
    # Removing a file or generating a preview of the old MOV is not a new grade.
    return not any(baseline.get(relative(a['path'],root))!=signature(a['path'],root) for a in preferred)


def decorate(store,key,catalog,data=None,available=True):
    records=data.get('review_requests',{}) if data is not None else local(store,key)
    if not isinstance(records,dict):raise ValueError('공유 컨펌 요청 기록을 확인하세요.')
    if data is not None:cache(store,key,records)
    jobs=list(data['jobs'].values()) if data is not None else store.jobs(key)
    for row in catalog['scenes']:
        record=records.get(str(row['number']))
        if record is not None and (not isinstance(record,dict) or type(record.get('version')) is not int):raise ValueError('컨펌 요청 기록 형식이 올바르지 않습니다.')
        revision=row.get('team_revision',row['revision']) if data is not None else row['revision']
        current_work=row['work_revision']
        busy=any(j['scene']==row['number'] and j['phase'] in ACTIVE and not (j.get('hidden') or j.get('details',{}).get('hidden_after_reset')) for j in jobs)
        authorized=bool(available and row['finals'] and (row['approved'] or effective(row,record,revision,current_work)))
        reworking=not row['approved'] and is_reworking(row,record,catalog['project']['root'],busy)
        if reworking:authorized=False
        row.update(review_requested=authorized,review_request_version=record['version'] if record else 0,
                   reworking=reworking,
                   review_available=available,review_busy=busy,
                   review_request=dict(actor=record.get('actor',''),created=record.get('created'),version=record['version']) if record and authorized else None)
        if reworking and row['sources']:row['status']='working'
        elif row['finals']:row['status']='approved' if row['approved'] else 'review' if authorized else 'complete'
        else:row['status']='missing' if not row['sources'] else 'working' if row['project'] else 'ready'
        from .scene_actions import permissions
        row['actions']=permissions(row)
    return catalog


def guard(store,key,row,records,previous,revision,approved,data=None,db=None,expected_request_version=None):
    record=records.get(str(row['number']));version=record.get('version',0) if record else 0
    if expected_request_version is not None and (type(expected_request_version) is not int or expected_request_version!=version):raise ValueError('컨펌 요청이 변경되었습니다. 새로고침 후 확인하세요.')
    current_work,busy=work(store,key,row['number'],data,db)
    valid_legacy=bool(previous and previous['revision']==revision)
    legacy_row={**row,'last_confirmation':previous if valid_legacy else None}
    if not row['finals'] or not (valid_legacy and previous['approved'] or effective(legacy_row,record,revision,current_work)):
        raise ValueError('작업자의 컨펌 요청 전에는 컨펌할 수 없습니다. 먼저 컨펌 요청을 보내세요.')
    if approved and busy:raise ValueError('씬 작업이 진행 중입니다. 작업 종료 후 컨펌 요청 상태를 확인하세요.')


def request(store,key,number,revision,expected,requested=True,expected_work=None):
    from .web_catalog import scan
    from . import team_sync
    number=scene_ids.require(number)
    if type(requested) is not bool or type(expected) is not int or expected<0:raise ValueError('컨펌 요청 상태·버전을 확인하세요.')
    with store.lock:
        row=next((r for r in scan(store,key)['scenes'] if r['number']==number),None)
        if not row or row['revision']!=revision:raise ValueError('4K 파일이 변경되었습니다. 새로고침하세요.')
        if requested and not row['finals']:raise ValueError('컨펌 요청할 4K 결과가 없습니다.')
        if requested and row.get('reworking'):raise ValueError('재작업 중입니다. 새로 생성되거나 교체된 4K 결과를 저장한 뒤 컨펌 요청하세요.')
        if requested and auxiliary_busy(store,key,number):raise ValueError('영상 변환 또는 에이전트 응답이 끝난 뒤 컨펌 요청하세요.')
        if row['approved']:raise ValueError('컨펌완료 상태입니다. 먼저 컨펌을 취소한 뒤 요청 상태를 변경하세요.')
        def mutate(records,scope_revision,current_work,busy,actor):
            old=records.get(str(number));version=old['version'] if old else 0
            if version!=expected:raise ValueError('다른 사용자가 컨펌 요청을 변경했습니다. 새로고침하세요.')
            if current_work!=row['work_revision'] or expected_work is not None and expected_work!=current_work:raise ValueError('씬 작업 상태가 변경됐습니다. 새로고침하세요.')
            if requested and busy:raise ValueError('씬 작업이 진행 중입니다. 작업 종료 후 컨펌 요청을 보내세요.')
            records[str(number)]=dict(requested=requested,revision=scope_revision,work_revision=current_work,version=version+1,actor=actor,created=time.time())
        if team_sync.link(store,key):
            with team_sync.transaction(store,key) as (data,config):
                _,current_revision=team_sync.final_identity(row,store.project(key)['root'])
                if current_revision!=row['team_revision']:raise ValueError('4K 파일이 변경되었습니다.')
                previous=data['approvals'].get(str(number))
                if previous and previous['revision']==current_revision and previous['approved']:raise ValueError('컨펌 상태가 변경됐습니다. 새로고침하세요.')
                records=data.setdefault('review_requests',{})
                mutate(records,current_revision,*work(store,key,number,data),config['actor'])
            cache(store,key,records)
        else:
            db=store.connect()
            try:
                with db:
                    db.execute('BEGIN IMMEDIATE');records=local(store,key,db)
                    previous=db.execute('SELECT revision,approved FROM approvals WHERE project_id=? AND scene=?',(key,number)).fetchone()
                    if previous and previous['revision']==revision and previous['approved']:raise ValueError('컨펌 상태가 변경됐습니다. 새로고침하세요.')
                    mutate(records,revision,*work(store,key,number,db=db),'작업 PC')
                    cache(store,key,records,db)
            finally:db.close()
    return dict(ok=True)


def return_to_work(store,key,number,revision,expected,expected_work):
    return _transition_rework(store,key,number,revision,expected,expected_work)


def cancel_rework(store,key,number,revision,expected,expected_work):
    return _transition_rework(store,key,number,revision,expected,expected_work,cancel=True)


def _transition_rework(store,key,number,revision,expected,expected_work,cancel=False):
    from .web_catalog import scan
    from . import team_sync,preview
    number=scene_ids.require(number)
    if type(expected) is not int or expected<0:raise ValueError('재작업 상태 버전을 확인하세요.')
    with store.lock:
        catalog=scan(store,key);row=next((r for r in catalog['scenes'] if r['number']==number),None)
        if not row or row['revision']!=revision or row['work_revision']!=expected_work:raise ValueError('영상 또는 작업 상태가 바뀌었습니다. 새로고침하세요.')
        if row['approved']:raise ValueError('먼저 컨펌완료를 취소한 뒤 작업중으로 되돌리세요.')
        if cancel:
            if not row.get('reworking') or not row['finals']:raise ValueError('기존 4K 결과가 남아 있는 재작업중 씬만 작업완료로 되돌릴 수 있습니다. 새로고침하세요.')
        elif row['status'] not in ('complete','review') or not row['sources']:raise ValueError('원본이 있는 작업완료/컨펌전 씬만 작업중으로 되돌릴 수 있습니다.')
        if auxiliary_busy(store,key,number):raise ValueError('영상 변환 또는 에이전트 응답이 끝난 뒤 재작업으로 전환하세요.')
        baseline=output_snapshot(row,catalog['project']['root'])
        def mutate(records,scope_revision,current_work,busy,previous,actor):
            old=records.get(str(number));version=old['version'] if old else 0
            if version!=expected or current_work!=expected_work:raise ValueError('다른 사용자가 요청/작업 상태를 변경했습니다. 새로고침하세요.')
            if busy:raise ValueError('실행·대기·일시정지 중에는 재작업으로 전환할 수 없습니다.')
            if previous and previous['revision']==scope_revision and previous['approved']:raise ValueError('컨펌 상태가 바뀌었습니다. 먼저 컨펌을 취소하세요.')
            if output_snapshot(row,catalog['project']['root'])!=baseline:raise ValueError('4K 파일이 변경됐습니다. 새로고침하세요.')
            if cancel and (not old or old.get('reworking') is not True):raise ValueError('재작업 상태가 변경됐습니다. 새로고침하세요.')
            records[str(number)]=dict(requested=False,reworking=not cancel,outputs=baseline,revision=scope_revision,
                work_revision=current_work,version=version+1,actor=actor,created=time.time(),
                action='rework_cancelled' if cancel else 'rework_started')
        if team_sync.link(store,key):
            with team_sync.transaction(store,key) as (data,config):
                scope_revision=team_sync.final_identity(row,catalog['project']['root'])[1]
                if scope_revision!=row.get('team_revision'):raise ValueError('공유 4K 파일이 변경됐습니다.')
                records=data.setdefault('review_requests',{})
                mutate(records,scope_revision,*work(store,key,number,data),data['approvals'].get(str(number)),config['actor'])
            cache(store,key,records)
        else:
            db=store.connect()
            try:
                with db:
                    db.execute('BEGIN IMMEDIATE');records=local(store,key,db)
                    previous=db.execute('SELECT revision,approved FROM approvals WHERE project_id=? AND scene=?',(key,number)).fetchone()
                    mutate(records,revision,*work(store,key,number,db=db),previous,'작업 PC');cache(store,key,records,db)
            finally:db.close()
    return dict(ok=True)


def seed_shared(store,key,catalog,data):
    from .team_sync import final_identity
    records=local(store,key);result={}
    for row in catalog['scenes']:
        record=records.get(str(row['number']))
        if record:
            result[str(row['number'])]={**record,'revision':final_identity(row,catalog['project']['root'])[1],
                                      'requested':bool(row.get('review_requested') and not row['approved']),
                                      'work_revision':work(store,key,row['number'],data)[0]}
    return result


def detach(store,key,catalog):
    records={}
    for row in catalog['scenes']:
        if row.get('review_request_version') or row.get('review_requested') and not row['approved']:
            old=local(store,key).get(str(row['number']),{})
            records[str(row['number'])]={**old,'requested':bool(row.get('review_requested')),'revision':row['revision'],
                                       'work_revision':work(store,key,row['number'])[0],
                                       'version':row.get('review_request_version',0),'actor':old.get('actor','작업 PC'),'created':old.get('created',time.time())}
    cache(store,key,records)
