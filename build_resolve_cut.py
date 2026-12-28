"""Build GUI and CLI executables sharing one portable runtime folder."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / '.compressor-build-deps'))
sys.path.insert(0, str(ROOT / '.color_tool_deps'))
sys.path.insert(0, str(ROOT / '.web_share_deps'))

if __name__ == '__main__':
    os.chdir(ROOT)
    runtime = Path(sys.executable).parent
    for variable, folder in [('TCL_LIBRARY', 'tcl8.6'), ('TK_LIBRARY', 'tk8.6')]:
        candidate = runtime / 'tcl' / folder
        if candidate.is_dir():
            os.environ[variable] = str(candidate)
    import PyInstaller.__main__
    spec_dir = ROOT / 'build/resolve_cut'
    spec_dir.mkdir(parents=True, exist_ok=True)
    spec = spec_dir / 'ResolveCut.spec'
    spec.write_text('''from pathlib import Path
root = Path(SPECPATH).parent.parent
data = [(str(root / 'THIRD_PARTY_NOTICES.md'), '.'),
        (str(root / 'resolve_cut_tool/templates/lut'), 'resolve_cut_tool/templates/lut'),
        (str(root / 'resolve_cut_tool/comparison_gpu.glsl'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/comparison_pointer.lua'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/web_assets'), 'resolve_cut_tool/web_assets'),
        (str(root / 'skills/resolve-cut/SKILL.md'), 'skills/resolve-cut'),
        (str(root / 'third_party'), 'third_party'),
        (str(root / 'resolve_cut_tool/templates/neutral_two_serial.drx'), 'resolve_cut_tool/templates'),
        (str(root / 'bin/libzstd.LICENSE.txt'), 'bin'),
        (str(root / 'resolve_cut_tool/templates/neutral_two_serial.png'), 'resolve_cut_tool/templates'),
        (str(root / 'resolve_cut_tool/resolve_bridge.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/native_grade.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/drx_native.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/skin_tone.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/color_metrics.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/balanced_recovery.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/recovery_joint.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/scene_chat.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/project_delete_lock.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/scene_actions.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/work_monitor.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/manual_document.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/demo.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/chat_grading.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/recovery_options.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/processing.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/timeline_grade.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/resolve_capabilities.py'), 'resolve_cut_tool'),
        (str(root / 'resolve_cut_tool/README.md'), '.')]
binaries = [(str(root / 'bin/ffmpeg.exe'), 'bin'), (str(root / 'bin/ffprobe.exe'), 'bin'), (str(root / 'bin/libzstd.dll'), 'bin')]
paths = [str(root), str(root / '.color_tool_deps'), str(root / '.web_share_deps')]
gui = Analysis([str(root / 'resolve_cut_gui_entry.py')], pathex=paths, binaries=binaries, datas=data,
               hiddenimports=['resolve_cut_tool.native_grade', 'resolve_cut_tool.drx_native'], excludes=['pytest', 'matplotlib', 'scipy', 'pandas', 'IPython'])
cli = Analysis([str(root / 'resolve_cut_cli_entry.py')], pathex=paths, binaries=binaries, datas=data,
               hiddenimports=['resolve_cut_tool.native_grade', 'resolve_cut_tool.drx_native'], excludes=['pytest', 'matplotlib', 'scipy', 'pandas', 'IPython'])
gui_pyz = PYZ(gui.pure)
cli_pyz = PYZ(cli.pure)
gui_exe = EXE(gui_pyz, gui.scripts, [], exclude_binaries=True, name='ResolveCut', console=False)
cli_exe = EXE(cli_pyz, cli.scripts, [], exclude_binaries=True, name='ResolveCutCLI', console=True)
web_exe = EXE(cli_pyz, cli.scripts, [], exclude_binaries=True, name='ResolveCutWeb', console=False)
bundle = COLLECT(gui_exe, cli_exe, web_exe, gui.binaries, gui.datas, cli.binaries, cli.datas,
                 name='ResolveCut8', strip=False, upx=False)
''', encoding='utf-8')
    PyInstaller.__main__.run(['--noconfirm', '--clean', '--distpath', str(ROOT / 'dist'),
                              '--workpath', str(spec_dir / 'work'), str(spec)])
    import shutil
    shutil.copy2(ROOT / 'resolve_cut_tool/README.md', ROOT / 'dist/ResolveCut8/사용안내.md')
    shutil.copy2(ROOT / 'resolve_cut_tool/README.md', ROOT / 'dist/ResolveCut8/README.md')
    shutil.copy2(ROOT / 'AGENTS.md', ROOT / 'dist/ResolveCut8/AGENTS.md')
    (ROOT / 'dist/ResolveCut8/CLI.cmd').write_text('@echo off\n"%~dp0ResolveCutCLI.exe" %*\nexit /b %ERRORLEVEL%\n', encoding='ascii')
