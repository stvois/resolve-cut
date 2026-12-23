"""Package already-built Windows artifacts; no GUI or Resolve automation."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
from datetime import datetime,timezone
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parent


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def package(version,gui=None,ffmpeg_source=None):
    if not re.fullmatch(r'v?\d+\.\d+\.\d+(?:[-.][A-Za-z0-9.-]+)?',version):
        raise ValueError('Expected a semantic version, e.g. v0.1.0')
    if gui is None:
        gui=json.loads((ROOT/'dist/resolve_cut_latest.json').read_text(encoding='utf-8'))['executable']
    gui=Path(gui).resolve(strict=True)
    cli=ROOT/'dist/ResolveCut8'
    for p in (cli/'ResolveCutCLI.exe',cli/'ResolveCutWeb.exe',cli/'_internal',ROOT/'third_party',ROOT/'THIRD_PARTY_NOTICES.md'):
        if not p.exists():raise FileNotFoundError(p)
    for name in ('ffmpeg.exe','ffprobe.exe'):
        result=subprocess.check_output([str(cli/'_internal/bin'/name),'-version'],encoding='utf-8',timeout=20,
                                       creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if not re.search(r'version 9\.0\.2-essentials_build',result.splitlines()[0]):
            raise ValueError(name+' must match the documented FFmpeg 9.0.2 essentials runtime and source archive')
    output=ROOT/'dist/releases'/version;output.mkdir(parents=True,exist_ok=True)
    standalone=output/'ResolveCut-GUI-Windows-x64.exe';shutil.copy2(gui,standalone)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')
    stage=ROOT/'build/release-stage'/stamp/'ResolveCut-CLI-Windows-x64';stage.mkdir(parents=True)
    shutil.copy2(cli/'ResolveCutCLI.exe',stage/'ResolveCutCLI.exe')
    shutil.copy2(cli/'ResolveCutWeb.exe',stage/'ResolveCutWeb.exe')
    shutil.copytree(cli/'_internal',stage/'_internal')
    for name in ('README.md','AGENTS.md','THIRD_PARTY_NOTICES.md'):
        shutil.copy2(ROOT/name,stage/name)
    (stage/'resolve_cut_tool').mkdir()
    shutil.copy2(ROOT/'resolve_cut_tool/README.md',stage/'resolve_cut_tool/README.md')
    shutil.copytree(ROOT/'third_party',stage/'third_party')
    wrapper=b'@echo off\r\n"%~dp0ResolveCutCLI.exe" %*\r\nexit /b %ERRORLEVEL%\r\n'
    for name in ('CLI.cmd','resolve_cut.cmd'):(stage/name).write_bytes(wrapper)
    archive=output/'ResolveCut-CLI-Windows-x64.zip'
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for path in sorted(stage.rglob('*')):
            if path.is_file():z.write(path,path.relative_to(stage.parent))
    assets=[standalone,archive]
    if ffmpeg_source is not None:
        source=Path(ffmpeg_source).resolve(strict=True)
        copied=output/'FFmpeg-946fcce07b-source.tar.gz'
        shutil.copy2(source,copied);assets.append(copied)
    info=dict(version=version,platform='Windows x64',node_count=10,
              node_counts={'current':9,'balanced':10},default_recovery_method='balanced',
              execution_modes={'native':'Resolve scene/status APIs and Auto Color'},
              gui_single_file=True,cli_requires_complete_extracted_folder=True,
              resolve_requirement='Resolve Studio with required official APIs; external scripting Local; runtime API validation, no numeric version gate',
              ffmpeg_version='9.0.2',assets={p.name:dict(bytes=p.stat().st_size,sha256=digest(p))
                                          for p in assets})
    (output/'release-manifest.json').write_text(json.dumps(info,indent=2)+'\n',encoding='utf-8')
    sums=''.join(f'{row["sha256"]}  {name}\n' for name,row in info['assets'].items())
    (output/'SHA256SUMS.txt').write_text(sums,encoding='ascii')
    return output,info


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version',required=True)
    parser.add_argument('--gui',type=Path)
    parser.add_argument('--ffmpeg-source',type=Path)
    args=parser.parse_args();folder,info=package(args.version,args.gui,args.ffmpeg_source)
    print(folder);print(json.dumps(info,indent=2))
