"""Owner-server session grants for explicitly restarting an existing project.

These grants are local and single-use. They never release a running job or the
shared scene reservation. Restarting the server restores the default lock.
Application.lock serializes state changes and enqueue/consume operations.
"""
import hashlib
import json
import uuid

from .web_catalog import ACTIVE


class StartLock:
    def __init__(self):
        self.entries={}

    def state(self,key,row,local_active=False):
        required=bool(row.get('project') or row['status']=='working' and not row.get('reworking'))
        active=bool(local_active or (row.get('job') or {}).get('phase') in ACTIVE
                    or (row.get('team_job') or {}).get('phase') in ACTIVE)
        job=row.get('job') or {}
        evidence=hashlib.sha256(json.dumps([row.get('project'),row.get('work_revision'),
            [(a['id'],a['revision']) for a in row['sources']],job.get('id'),job.get('phase'),row['status'],bool(row.get('reworking'))],
            sort_keys=True).encode()).hexdigest()
        identity=(key,row['number']);entry=self.entries.get(identity)
        if not entry or entry['evidence']!=evidence:
            entry=dict(evidence=evidence,unlocked=False,revision=uuid.uuid4().hex)
            self.entries[identity]=entry
        if (active or not required) and entry['unlocked']:
            entry.update(unlocked=False,revision=uuid.uuid4().hex)
        return dict(required=required,active=active,locked=active or (required and not entry['unlocked']),
                    can_toggle=required and not active,revision=entry['revision'])

    def decorate(self,store,catalog):
        key=catalog['project']['id']
        active={j['scene'] for j in store.jobs(key) if j['phase'] in ACTIVE}
        for row in catalog['scenes']:
            row['start_lock']=self.state(key,row,row['number'] in active)
        return catalog

    def change(self,key,row,state,locked,expected):
        if type(locked) is not bool:raise ValueError('잠금 상태를 확인하세요.')
        if state['active']:raise ValueError('실행·대기·일시정지 중인 작업은 잠금 해제할 수 없습니다.')
        if not state['required']:raise ValueError('잠금 대상인 기존 작업 프로젝트가 없습니다.')
        if not expected or expected!=state['revision']:
            raise ValueError('시작 잠금 상태가 변경되었습니다. 새로고침 후 확인하세요.')
        entry=self.entries[(key,row['number'])]
        if entry['unlocked']==locked:
            entry.update(unlocked=not locked,revision=uuid.uuid4().hex)

    def authorize(self,state,expected):
        if state['active']:raise ValueError('이 씬은 이미 작업 대기 또는 실행 중입니다.')
        if state['required']:
            if state['locked']:raise ValueError('기존 작업 프로젝트의 AI 시작이 잠겨 있습니다. 먼저 잠금 해제하세요.')
            if expected!=state['revision']:
                raise ValueError('시작 잠금 상태가 변경되었습니다. 새로고침 후 확인하세요.')

    def consume(self,key,number):
        self.entries[(key,number)].update(unlocked=False,revision=uuid.uuid4().hex)
