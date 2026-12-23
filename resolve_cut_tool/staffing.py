"""Project member names and per-scene assignments; optional shared-folder sync."""
import json
import re
import time
import uuid
from . import scene_ids


def empty():return dict(schema=1,members_version=0,members=[],assignments={})


def init_schema(store):
    store.query('CREATE TABLE IF NOT EXISTS project_staffing(project_id TEXT,root TEXT,document TEXT,PRIMARY KEY(project_id,root))')


def validate(data):
    if not isinstance(data,dict) or data.get('schema')!=1 or type(data.get('members_version')) is not int or not isinstance(data.get('assignments'),dict):raise ValueError('프로젝트 멤버 기록 형식을 확인하세요.')
    members=data.get('members')
    if not isinstance(members,list) or len(members)>100:raise ValueError('프로젝트 멤버는 최대 100명입니다.')
    identifiers=set();names=set()
    for member in members:
        if not isinstance(member,dict):raise ValueError('멤버 형식을 확인하세요.')
        identifier=member.get('id');name=member.get('name')
        if not isinstance(identifier,str) or not re.fullmatch('[a-f0-9]{32}',identifier) or identifier in identifiers:raise ValueError('멤버 ID를 확인하세요.')
        if not isinstance(name,str) or not name.strip() or len(name)>60 or any(ord(c)<32 for c in name):raise ValueError('멤버 이름은 줄바꿈 없는 1~60자로 입력하세요.')
        if name.casefold() in names:raise ValueError('같은 멤버 이름을 중복 등록할 수 없습니다.')
        identifiers.add(identifier);names.add(name.casefold())
    for key,value in data['assignments'].items():
        if str(scene_ids.require(key))!=key or not isinstance(value,dict) or type(value.get('version')) is not int:raise ValueError('씬 담당자 기록 형식을 확인하세요.')
        if value.get('member_id') is not None and value['member_id'] not in identifiers:raise ValueError('씬 담당자가 멤버 목록에 없습니다.')
    return data


def local(store,key):
    root=store.project(key)['root']
    row=store.query('SELECT document FROM project_staffing WHERE project_id=? AND root=?',(key,root),one=True)
    return validate(json.loads(row['document'])) if row else empty()


def cache(store,key,document):
    validate(document);root=store.project(key)['root']
    old=store.query('SELECT document FROM project_staffing WHERE project_id=? AND root=?',(key,root),one=True)
    if not old and document==empty():return
    serialized=json.dumps(document,ensure_ascii=False,sort_keys=True)
    if not old or old['document']!=serialized:store.query('INSERT OR REPLACE INTO project_staffing VALUES(?,?,?)',(key,root,serialized))


def decorate(store,key,catalog,document=None,shared=False,available=True,error=''):
    doc=validate(document if document is not None else empty()) if shared else local(store,key)
    if shared:cache(store,key,doc)
    catalog['staffing']=dict(members=doc['members'],members_version=doc['members_version'],available=available,shared=shared,error=error)
    by_id={m['id']:m['name'] for m in doc['members']}
    for row in catalog['scenes']:
        assignment=doc['assignments'].get(str(row['number']),{})
        identifier=assignment.get('member_id')
        row['assignee']=dict(member_id=identifier,name=by_id.get(identifier,''),version=assignment.get('version',0),available=available)
    return catalog


def mutate(store,key,operation):
    from . import team_sync
    with store.lock:
        if team_sync.link(store,key):
            with team_sync.transaction(store,key) as (data,config):
                document=validate(data.get('staffing',empty()))
                operation(document);validate(document);data['staffing']=document
            cache(store,key,document)
        else:
            root=store.project(key)['root'];db=store.connect()
            try:
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    row=db.execute('SELECT document FROM project_staffing WHERE project_id=? AND root=?',(key,root)).fetchone()
                    document=validate(json.loads(row['document'])) if row else empty()
                    operation(document);validate(document)
                    db.execute('INSERT OR REPLACE INTO project_staffing VALUES(?,?,?)',(key,root,json.dumps(document,ensure_ascii=False,sort_keys=True)))
            finally:db.close()
    return document


def save_members(store,key,members,expected):
    if type(expected) is not int or expected<0:raise ValueError('멤버 목록 버전을 확인하세요.')
    if not isinstance(members,list) or len(members)>100:raise ValueError('멤버는 최대 100명입니다.')
    def operation(doc):
        if doc['members_version']!=expected:raise ValueError('다른 사용자가 멤버 목록을 변경했습니다. 새로고침 후 다시 저장하세요.')
        current={m['id'] for m in doc['members']};updated=[]
        for member in members:
            if not isinstance(member,dict) or not isinstance(member.get('name'),str):raise ValueError('멤버 이름을 확인하세요.')
            identifier=member.get('id') or uuid.uuid4().hex
            if member.get('id') and identifier not in current:raise ValueError('멤버 목록이 변경됐습니다. 새로고침하세요.')
            updated.append(dict(id=identifier,name=member['name'].strip()))
        remaining={m['id'] for m in updated}
        if any(a.get('member_id') and a['member_id'] not in remaining for a in doc['assignments'].values()):raise ValueError('담당 중인 씬이 있는 멤버는 삭제할 수 없습니다. 먼저 씬 담당자를 변경하거나 미지정으로 바꾸세요.')
        doc['members']=updated;doc['members_version']+=1
    return mutate(store,key,operation)


def assign(store,key,number,identifier,expected):
    number=scene_ids.require(number)
    if type(expected) is not int or expected<0:raise ValueError('씬 담당자 버전을 확인하세요.')
    if identifier is not None and not isinstance(identifier,str):raise ValueError('담당자를 선택하세요.')
    def operation(doc):
        if identifier is not None and identifier not in {m['id'] for m in doc['members']}:raise ValueError('선택한 멤버가 없습니다. 새로고침하세요.')
        previous=doc['assignments'].get(str(number),{})
        if previous.get('version',0)!=expected:raise ValueError('다른 사용자가 이 씬 담당자를 변경했습니다. 새로고침하세요.')
        doc['assignments'][str(number)]=dict(member_id=identifier,version=expected+1,updated=time.time())
    return mutate(store,key,operation)
