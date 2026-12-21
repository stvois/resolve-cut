"""Read-only AI CLI discovery across chat, Explorer and Windows logon launches."""
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

_LOCK=threading.Lock()
_APPX=None
SCRIPTS={'.cmd','.bat','.ps1'}


def registered_path():
    if os.name!='nt':return ''
    import winreg
    values=[]
    for hive,key in ((winreg.HKEY_CURRENT_USER,'Environment'),
                     (winreg.HKEY_LOCAL_MACHINE,r'SYSTEM\CurrentControlSet\Control\Session Manager\Environment')):
        try:
            with winreg.OpenKey(hive,key) as handle:value,kind=winreg.QueryValueEx(handle,'Path')
            if isinstance(value,str):values.append(os.path.expandvars(value))
        except OSError:pass
    return os.pathsep.join(values)


def _query_appx_codex():
    if os.name!='nt':return []
    root=os.environ.get('SystemRoot') or os.environ.get('WINDIR')
    if not root:return []
    shell=Path(root)/'System32/WindowsPowerShell/v1.0/powershell.exe'
    if not shell.is_file():return []
    script=("$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; "
            "[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false); "
            "@(Get-AppxPackage -Name OpenAI.Codex | Sort-Object {[version]$_.Version} -Descending | "
            "ForEach-Object {$_.InstallLocation}) | ConvertTo-Json -Compress")
    try:
        result=subprocess.run([str(shell),'-NoLogo','-NoProfile','-NonInteractive','-Command',script],
                              capture_output=True,timeout=8,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:return []
        data=json.loads(result.stdout.decode('utf-8-sig'))
        roots=[data] if isinstance(data,str) else data if isinstance(data,list) else []
        return [str(Path(root)/'app/resources/codex.exe') for root in roots if isinstance(root,str) and Path(root).is_absolute()]
    except (OSError,ValueError,subprocess.SubprocessError):return []


def appx_codex():
    global _APPX
    now=time.monotonic()
    with _LOCK:
        if _APPX:
            then,paths=_APPX
            if now-then<(60 if paths else 10) and (not paths or any(Path(p).is_file() for p in paths)):
                return paths[:]
        paths=[p for p in _query_appx_codex() if Path(p).is_file()]
        _APPX=(now,paths)
        return paths[:]


def _native(path):
    if not path:return None
    path=Path(path)
    return str(path.resolve()) if path.suffix.lower() not in SCRIPTS and path.is_file() else None


def discover(engine):
    if engine not in ('claude','codex'):raise ValueError('지원하지 않는 AI입니다.')
    registered=registered_path()
    searches=[('path',None),('registered_path',registered)]
    shims=[]
    for source,search in searches:
        if search=='':continue
        found=shutil.which(engine+'.exe',path=search) or shutil.which(engine,path=search)
        native=_native(found)
        if native:return dict(available=True,source=source,command=[native])
        if found:shims.append(Path(found).parent)
    shims.append(Path(os.environ.get('APPDATA',str(Path.home())))/'npm')
    packages=[base/'node_modules'/('@anthropic-ai/claude-code' if engine=='claude' else '@openai/codex')
              for base in dict.fromkeys(shims)]
    for package in packages:
        native=_native(package/'bin'/f'{engine}.exe')
        if native:return dict(available=True,source='npm_native',command=[native])
    native=_native(Path.home()/'.local/bin'/f'{engine}.exe')
    if native:return dict(available=True,source='user_local',command=[native])
    node=shutil.which('node.exe') or shutil.which('node')
    if not node and registered:node=shutil.which('node.exe',path=registered) or shutil.which('node',path=registered)
    if node:
        for package in packages:
            script=package/('cli.js' if engine=='claude' else 'bin/codex.js')
            if script.is_file():return dict(available=True,source='npm_script',command=[str(Path(node).resolve()),str(script.resolve())])
    if engine=='codex':
        for path in appx_codex():
            native=_native(path)
            if native:return dict(available=True,source='windows_app',command=[native])
    return dict(available=False,source=None,command=None,error=f'{engine} 실행 파일을 찾지 못했습니다. CLI 설치 또는 현재 Windows 사용자 계정의 앱 등록을 확인하세요.')


def command(engine):
    result=discover(engine)
    if not result['available']:raise ValueError(result['error'])
    return result['command']


def diagnostics():
    return {engine:discover(engine) for engine in ('claude','codex')}
