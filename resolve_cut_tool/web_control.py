"""Cooperative web-job pause at safe boundaries, never mouse/menu hooks."""
import time

ACTIVE=('queued','agent','running','project_created')


def init_schema(store):
    store.query('CREATE TABLE IF NOT EXISTS job_controls(job_id TEXT PRIMARY KEY,requested INTEGER,paused INTEGER,reason TEXT)')


def get(store,job_id):
    row=store.query('SELECT requested,paused,reason FROM job_controls WHERE job_id=?',(job_id,),one=True)
    return dict(requested=bool(row['requested']),paused=bool(row['paused']),reason=row['reason']) if row else dict(requested=False,paused=False,reason=None)


def request(store,key,number,job_id,paused):
    if type(paused) is not bool:raise ValueError('일시정지 요청을 확인하세요.')
    with store.lock:
        job=store.job(job_id)
        if job['project_id']!=key or job['scene']!=number or job['phase'] not in ACTIVE:
            raise ValueError('이 PC에서 실행 중인 해당 작업만 제어할 수 있습니다.')
        store.query('INSERT INTO job_controls VALUES(?,?,0,NULL) ON CONFLICT(job_id) DO UPDATE SET requested=excluded.requested',
                    (job_id,int(paused)))
    return dict(ok=True,control=get(store,job_id))


def checkpoint(store,job_id,resolve,project,timeline=None):
    project_id=project.GetUniqueId();timeline_id=timeline.GetUniqueId() if timeline else None
    if not project_id or timeline and not timeline_id:raise RuntimeError('일시정지 대상의 고유 ID를 읽을 수 없습니다.')
    def shape():
        return [(c.GetUniqueId(),c.GetStart(),c.GetDuration()) for c in timeline.GetItemListInTrack('video',1) or []] if timeline else None
    original_shape=shape()
    def valid():
        current=resolve.GetProjectManager().GetCurrentProject()
        if not current or current.GetUniqueId()!=project_id:return False
        active=current.GetCurrentTimeline() if timeline_id else None
        return not timeline_id or bool(active and active.GetUniqueId()==timeline_id)
    def restore_timeline():
        current=resolve.GetProjectManager().GetCurrentProject()
        if not timeline_id or not current or current.GetUniqueId()!=project_id:return
        count=current.GetTimelineCount()
        if type(count) is not int:return
        for index in range(1,count+1):
            target=current.GetTimelineByIndex(index)
            if target and target.GetUniqueId()==timeline_id:
                current.SetCurrentTimeline(target);return
    cfg=get(store,job_id)
    if not valid():
        request(store,store.job(job_id)['project_id'],store.job(job_id)['scene'],job_id,True)
        store.query('UPDATE job_controls SET reason=? WHERE job_id=?',('target_changed',job_id))
        cfg=get(store,job_id)
    if not cfg['requested']:return
    # No grading/API loop is in flight when this acknowledgement is written.
    if valid() and not resolve.GetProjectManager().SaveProject():
        raise RuntimeError('일시정지 전 작업 프로젝트를 저장할 수 없습니다.')
    store.query('UPDATE job_controls SET paused=1 WHERE job_id=?',(job_id,))
    store.update_job(job_id,pause_target=dict(project=project.GetName(),timeline=timeline.GetName() if timeline else None))
    try:
        while True:
            job=store.job(job_id)
            if job['phase'] not in ACTIVE:raise RuntimeError('일시정지 작업의 실행 상태가 변경됐습니다.')
            cfg=get(store,job_id)
            if not cfg['requested']:
                if not valid():restore_timeline()
                if valid():
                    from .web_catalog import stamp
                    if stamp(job['source'])!=job['source_stamp']:raise RuntimeError('일시정지 중 원본이 변경되어 재개하지 않았습니다.')
                    if shape()!=original_shape:raise RuntimeError('일시정지 중 타임라인 편집점이 변경되어 재개하지 않았습니다.')
                    break
                request(store,job['project_id'],job['scene'],job_id,True)
                store.query('UPDATE job_controls SET reason=? WHERE job_id=?',('target_changed',job_id))
                store.update_job(job_id)
            time.sleep(.5)
    finally:
        store.query('UPDATE job_controls SET paused=0 WHERE job_id=?',(job_id,))
    store.query('UPDATE job_controls SET reason=NULL WHERE job_id=?',(job_id,))
    store.update_job(job_id)
