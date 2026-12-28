"""One-use, short-lived deletion grants; never persisted with project settings."""
import hashlib
import json
import secrets
import time


class DeleteLock:
    def __init__(self):self.grants={}

    @staticmethod
    def fingerprint(project):
        return hashlib.sha256(json.dumps(project,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

    def change(self,project,locked,token=None):
        if type(locked) is not bool:raise ValueError('삭제 잠금 상태를 확인하세요.')
        now=time.time();self.grants={k:v for k,v in self.grants.items() if v['expires']>now}
        if locked:
            grant=self.grants.get(token) if isinstance(token,str) else None
            if grant and grant['project_id']==project['id']:self.grants.pop(token,None)
            return dict(locked=True)
        token=secrets.token_urlsafe(32);expires=now+180
        self.grants[token]=dict(project_id=project['id'],fingerprint=self.fingerprint(project),expires=expires)
        return dict(locked=False,token=token,expires=expires)

    def consume(self,project,token):
        grant=self.grants.pop(token,None) if isinstance(token,str) else None
        if not grant or grant['project_id']!=project['id'] or grant['expires']<=time.time() or grant['fingerprint']!=self.fingerprint(project):
            raise ValueError('등록 삭제가 잠겨 있습니다. 이 프로젝트의 삭제 잠금을 먼저 해제하세요.')
