"""Execution policy follows the actual scene state, never the selected UI filter."""
def permissions(row):
    state=row.get('status')
    if state=='complete':return dict(grade=False,chat=False,preview=True,compare=False,monitor=False,reset=False)
    if state in ('review','approved'):return dict(grade=False,chat=False,preview=False,compare=True,monitor=False,reset=False)
    return dict(grade=True,chat=True,preview=True,compare=True,monitor=True,reset=True)


def require(row,action):
    if not row or not permissions(row).get(action,False):
        raise ValueError('작업완료는 영상변환만, 컨펌전·컨펌완료는 비교만 가능합니다. 수정하려면 컨펌완료를 취소한 뒤 작업중으로 되돌리세요.')


def enforce(store,key,number,action):
    from .web_catalog import scan
    from .scene_ids import require as scene_id
    number=scene_id(number);catalog=scan(store,key)
    row=next((r for r in catalog['scenes'] if r['number']==number),None)
    if catalog.get('team',{}).get('enabled') and not catalog['team'].get('connected'):
        raise ValueError('공유 상태를 확인할 수 없어 작업을 실행하지 않습니다. 연결을 복구하세요.')
    require(row,action);return row
