"""Per-user Windows logon startup. Runs a windowless executable, never a shell."""
import json
import os
import struct
import subprocess
import sys
from pathlib import Path
from .session import config_path

RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
VALUE = 'ResolveCutWeb'
OWNER = 'resolve-cut-web-startup'


def supported(): return os.name == 'nt'


def registration_path(): return config_path().parent/'web-startup.json'


def read_registration():
    try:
        data=json.loads(registration_path().read_text(encoding='utf-8'))
        return data if data.get('managed_by')==OWNER else {}
    except (OSError,ValueError,AttributeError):return {}


def read_run():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,RUN_KEY) as key:
            value,kind=winreg.QueryValueEx(key,VALUE)
            if kind!=winreg.REG_SZ:raise ValueError('다른 형식의 자동 시작 항목은 변경하지 않습니다.')
            return value
    except FileNotFoundError:return None


def write_run(command):
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,RUN_KEY,0,winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key,VALUE,0,winreg.REG_SZ,command)


def delete_run():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,RUN_KEY,0,winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key,VALUE)
    except FileNotFoundError:pass


def windowless(path):
    try:
        with Path(path).open('rb') as stream:
            if stream.read(2)!=b'MZ':return False
            stream.seek(0x3c);offset=struct.unpack('<I',stream.read(4))[0]
            stream.seek(offset)
            if stream.read(4)!=b'PE\0\0':return False
            stream.seek(offset+4+20+68)
            return struct.unpack('<H',stream.read(2))[0]==2
    except (OSError,struct.error):return False


def launcher():
    current=Path(sys.executable).resolve()
    root=Path(__file__).resolve().parent.parent
    candidates=[current.with_name('ResolveCutWeb.exe'),current.parent/'ResolveCut8/ResolveCutWeb.exe']
    if getattr(sys,'frozen',False):candidates.append(current)
    else:candidates.extend([root/'dist/ResolveCut8/ResolveCutWeb.exe',root/'dist/ResolveCut-8Nodes.exe'])
    for candidate in candidates:
        if windowless(candidate):return candidate.resolve()
    raise ValueError('창 없는 서버 실행 파일이 없습니다. 최신 CLI ZIP 전체 또는 GUI EXE를 사용하세요.')


def status():
    if not supported():return dict(supported=False,enabled=False,registered=False)
    data=read_registration();current=read_run()
    owned=bool(current and data.get('command')==current)
    valid=bool(owned and data.get('argv') and windowless(data['argv'][0]))
    return dict(supported=True,enabled=valid,registered=owned,
                url=f'http://127.0.0.1:{data.get("port",8970)}',
                error=('등록된 실행 파일이 없습니다. 자동 시작을 다시 등록하세요.' if owned and not valid else
                       '같은 이름의 다른 자동 시작 항목이 있어 변경하지 않았습니다.' if current and not owned else ''))


def enable(directory,port=8970):
    if not supported():raise ValueError('자동 시작 등록은 Windows에서 지원합니다.')
    if type(port) is not int or not 1<=port<=65535:raise ValueError('고정 포트 1~65535를 지정하세요.')
    target=launcher();directory=Path(directory).resolve();directory.mkdir(parents=True,exist_ok=True)
    argv=[str(target),'web','--port',str(port),'--data-dir',str(directory)]
    command=subprocess.list2cmdline(argv)
    if len(command)>260:raise ValueError('자동 시작 경로가 너무 깁니다. 더 짧은 설치·데이터 경로를 사용하세요.')
    old=read_registration();existing=read_run()
    if existing and old.get('command')!=existing:
        raise ValueError('같은 이름의 다른 자동 시작 항목을 덮어쓰지 않습니다.')
    data=dict(managed_by=OWNER,command=command,argv=argv,port=port,directory=str(directory))
    path=registration_path();path.parent.mkdir(parents=True,exist_ok=True)
    # Write a recoverable registration first, then the one owned registry value.
    temporary=path.with_suffix('.tmp');temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    os.replace(temporary,path);write_run(command)
    if read_run()!=command:raise RuntimeError('Windows 자동 시작 등록을 읽어 확인하지 못했습니다.')
    return status()


def disable():
    if not supported():raise ValueError('자동 시작 등록은 Windows에서 지원합니다.')
    existing=read_run();data=read_registration()
    if existing and data.get('command')!=existing:
        raise ValueError('이 도구가 등록하지 않은 항목은 삭제하지 않습니다.')
    if existing:delete_run()
    if read_run() is not None:raise RuntimeError('자동 시작 해제를 확인하지 못했습니다.')
    return status()


def start_now():
    data=read_registration()
    if not status()['enabled']:raise ValueError('자동 시작을 먼저 등록하세요.')
    directory=Path(data['directory'])
    with (directory/'startup.log').open('ab') as log:
        process=subprocess.Popen(data['argv'],stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                                 creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    return process.pid
