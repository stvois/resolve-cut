"""Keep the existing desktop shortcut linked to the exact published GUI EXE."""
import argparse
import base64
import json
from pathlib import Path
import subprocess
import shutil
from datetime import datetime


def publish_gui(staged, preferred):
    staged=Path(staged).resolve(strict=True); preferred=Path(preferred).resolve()
    try:
        shutil.copy2(staged,preferred)
        release=preferred
    except PermissionError:
        # Do not close an older GUI the user is still running.
        release=preferred.with_name(preferred.stem+'-'+datetime.now().strftime('%Y%m%d-%H%M%S')+preferred.suffix)
        shutil.copy2(staged,release)
    shortcut=update_desktop_shortcut(release)
    manifest=preferred.parent/'resolve_cut_latest.json'
    manifest.write_text(json.dumps(dict(executable=str(release),shortcut=shortcut),ensure_ascii=False,indent=2),encoding='utf-8')
    return dict(executable=str(release),shortcut=shortcut)


def update_desktop_shortcut(executable):
    target = Path(executable).resolve(strict=True)
    if not target.is_file() or target.suffix.lower() != '.exe':
        raise ValueError('GUI EXE 파일을 지정하세요.')
    # Encode the script to preserve Unicode paths in Windows PowerShell 5.1.
    # Single-quoted PowerShell literals escape apostrophes by doubling them.
    quoted_target = "'" + str(target).replace("'", "''") + "'"
    script = """$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$taskTarget = __TARGET__
$taskDesktop = [Environment]::GetFolderPath('Desktop')
if ([string]::IsNullOrEmpty($taskDesktop)) { throw 'Desktop folder unavailable' }
$taskShortcutPath = Join-Path $taskDesktop 'ResolveCut.exe - 바로 가기.lnk'
$taskShell = New-Object -ComObject WScript.Shell
$taskShortcut = $taskShell.CreateShortcut($taskShortcutPath)
$taskShortcut.TargetPath = $taskTarget
$taskShortcut.Arguments = ''
$taskShortcut.WorkingDirectory = Split-Path -LiteralPath $taskTarget
$taskShortcut.IconLocation = $taskTarget + ',0'
$taskShortcut.Description = 'Resolve Cut - latest GUI release'
$taskShortcut.Save()
$taskVerified = $taskShell.CreateShortcut($taskShortcutPath)
if ($taskVerified.TargetPath -ne $taskTarget) { throw 'Shortcut target verification failed' }
if (-not (Test-Path -LiteralPath $taskVerified.TargetPath -PathType Leaf)) { throw 'Shortcut target missing' }
[ordered]@{shortcut=$taskShortcutPath;target=$taskVerified.TargetPath;verified=$true} | ConvertTo-Json -Compress
""".replace('__TARGET__', quoted_target)
    command = base64.b64encode(script.encode('utf-16-le')).decode('ascii')
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand', command],
                            capture_output=True, encoding='utf-8', errors='replace', timeout=30,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError('EXE 빌드 후 바탕화면 바로 가기 갱신 실패: ' + result.stderr[-2500:])
    report = json.loads(result.stdout.strip())
    if not report.get('verified') or Path(report['target']) != target:
        raise RuntimeError('바탕화면 바로 가기 연결 검증 실패')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='최신 Resolve Cut GUI EXE에 바탕화면 바로 가기 연결')
    parser.add_argument('executable')
    args = parser.parse_args()
    print(json.dumps(update_desktop_shortcut(args.executable), ensure_ascii=True))
