"""Project-scoped timeline looks and a bundled default. No Resolve UI access."""
import hashlib
import os
import re
from pathlib import Path, PureWindowsPath
from . import timeline_grade

ASSETS=Path(__file__).with_name('templates')/'lut'
CUBE=Path('down/05_Teal_and_Orange_LUTs_Orange_Tint/5_Teal and Orange LUTs_Orange Tint.cube')


def lut_root():
    if os.name!='nt':raise ValueError('Resolve LUT 자동 설치는 Windows에서 지원합니다.')
    return Path(os.environ.get('PROGRAMDATA',r'C:\ProgramData'))/'Blackmagic Design/DaVinci Resolve/Support/LUT'


def install(directory=None):
    root=Path(directory) if directory else lut_root()
    target=root/CUBE
    if not target.resolve().is_relative_to(root.resolve()):raise ValueError('LUT 설치 경로가 폴더 밖을 가리킵니다.')
    if target.exists():
        if not target.is_file():raise ValueError('CUBE 설치 위치에 파일이 아닌 항목이 있습니다: '+str(target))
        return dict(status='existing',file=str(target))
    target.parent.mkdir(parents=True,exist_ok=True)
    try:
        with target.open('xb') as stream:stream.write((ASSETS/CUBE).read_bytes())
    except FileExistsError:return dict(status='existing',file=str(target))
    except PermissionError as exc:
        raise PermissionError('Resolve LUT 폴더 쓰기 권한이 필요합니다. lut install 명령을 권한 있는 터미널에서 실행하세요: '+str(target.parent)) from exc
    return dict(status='installed',file=str(target))


def prepared(path):
    path=Path(path)
    if path.suffix.lower()!='.drx' or path.stat().st_size>16*1024*1024:raise ValueError('16MB 이하 DRX를 선택하세요.')
    neutral=Path(__file__).with_name('templates')/'neutral_two_serial.drx'
    xml,info=timeline_grade.extract_timeline(path.read_text(encoding='utf-8'),neutral.read_text(encoding='utf-8'))
    data=xml.encode('utf-8')
    return data,dict(label=path.name,sha256=hashlib.sha256(data).hexdigest(),**info)


def references(data):
    body=bytes.fromhex(re.search(r'<pTrackVer>[\s\S]*?<Body>([0-9a-fA-F]+)</Body>',data.decode('utf-8'))[1])
    codec=timeline_grade.codec();found=set()
    def visit(blob,depth=0):
        if depth>20:return False
        try:items=codec.fields(blob)
        except (ValueError,KeyError,IndexError):items=[]
        located=False
        for _,wire,value in items:
            if wire!=2:continue
            if visit(value,depth+1):located=True;continue
            try:text=value.decode('utf-8')
            except UnicodeError:text=''
            if text.lower().endswith('.cube') and all(c.isprintable() for c in text):found.add(text);located=True
        return located
    visit(codec.decompress(body[1:]))
    return sorted(found)


def check_dependencies(data,directory=None):
    root=Path(directory) if directory else lut_root()
    missing=[]
    for name in references(data):
        relative=PureWindowsPath(name)
        if relative.is_absolute() or '..' in relative.parts:raise ValueError('DRX는 Resolve LUT 폴더 기준 상대 CUBE 경로를 사용해야 합니다: '+name)
        if not (root/Path(*relative.parts)).is_file():missing.append(name)
    if missing:raise ValueError('Resolve LUT 폴더에 필요한 CUBE가 없습니다: '+', '.join(missing))


def catalog(root):
    root=Path(root).resolve();folder=root/'lut';options=[];rejected=[]
    data,info=prepared(ASSETS/'default_timeline.drx')
    options.append(dict(id='default',label='기본 LUT',revision=info['sha256'],node_count=info['node_count']))
    if folder.is_dir() and folder.resolve().is_relative_to(root):
        for path in sorted(folder.iterdir(),key=lambda p:p.name.casefold()):
            if path.suffix.lower()!='.drx' or not path.is_file() or not path.resolve().is_relative_to(folder.resolve()):continue
            try:
                _,info=prepared(path)
                options.append(dict(id=hashlib.sha256(path.name.encode('utf-8')).hexdigest(),label=path.name,revision=info['sha256'],node_count=info['node_count']))
            except Exception as exc:rejected.append(dict(name=path.name,error=str(exc)))
    return dict(options=options,rejected=rejected)


def select(root,identifier='default',revision=None):
    identifier=identifier or 'default';root=Path(root).resolve()
    current=catalog(root)
    choice=next((o for o in current['options'] if o['id']==identifier),None)
    if not choice:raise ValueError('선택한 LUT DRX가 없습니다. 새로고침 후 다시 선택하세요.')
    path=ASSETS/'default_timeline.drx' if identifier=='default' else root/'lut'/choice['label']
    data,info=prepared(path)
    if info['sha256']!=choice['revision'] or (revision and revision!=info['sha256']):raise ValueError('선택한 LUT DRX가 변경됐습니다. 새로고침 후 다시 선택하세요.')
    return data,{**info,'label':choice['label'],'id':identifier}


def freeze(store,key,root,identifier='default',revision=None):
    data,info=select(root,identifier,revision)
    folder=store.directory/'job-luts';folder.mkdir(exist_ok=True)
    path=folder/(key+'.drx')
    with path.open('xb') as stream:stream.write(data)
    return {**info,'file':str(path)}


def validate_snapshot(info):
    data=Path(info['file']).read_bytes()
    if hashlib.sha256(data).hexdigest()!=info['sha256']:raise ValueError('작업에 고정한 LUT DRX가 변경됐습니다.')
    install();check_dependencies(data)
    return info['file']


def for_path(path):
    default=str(path)=='default'
    path=ASSETS/'default_timeline.drx' if default else Path(path)
    data,info=prepared(path)
    if default:info['label']='기본 LUT · Teal_Orange_1.39.1.T.drx'
    install();check_dependencies(data)
    return {**info,'_data':data}
