"""Build the standalone GUI without modifying the existing CLI distribution."""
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
    PyInstaller.__main__.run([
        '--noconfirm', '--onefile', '--windowed', '--noupx',
        '--name', 'ResolveCut', '--distpath', str(ROOT / 'dist/eight_nodes'),
        '--workpath', str(ROOT / 'build/resolve_cut_onefile/work'),
        '--specpath', str(ROOT / 'build/resolve_cut_onefile'),
        '--paths', str(ROOT / '.color_tool_deps'),
        '--paths', str(ROOT / '.web_share_deps'),
        '--hidden-import', 'resolve_cut_tool.native_grade',
        '--hidden-import', 'resolve_cut_tool.drx_native',
        '--add-data', str(ROOT / 'resolve_cut_tool/comparison_gpu.glsl') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/comparison_pointer.lua') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'THIRD_PARTY_NOTICES.md') + ';.',
        '--add-data', str(ROOT / 'resolve_cut_tool/web_assets') + ';resolve_cut_tool/web_assets',
        '--add-data', str(ROOT / 'skills/resolve-cut/SKILL.md') + ';skills/resolve-cut',
        '--add-data', str(ROOT / 'third_party') + ';third_party',
        '--add-binary', str(ROOT / 'bin/ffmpeg.exe') + ';bin',
        '--add-binary', str(ROOT / 'bin/ffprobe.exe') + ';bin',
        '--add-binary', str(ROOT / 'bin/libzstd.dll') + ';bin',
        '--add-data', str(ROOT / 'bin/libzstd.LICENSE.txt') + ';bin',
        '--add-data', str(ROOT / 'resolve_cut_tool/templates/neutral_two_serial.drx') + ';resolve_cut_tool/templates',
        '--add-data', str(ROOT / 'resolve_cut_tool/templates/neutral_two_serial.png') + ';resolve_cut_tool/templates',
        '--add-data', str(ROOT / 'resolve_cut_tool/resolve_bridge.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/native_grade.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/drx_native.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/skin_tone.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/color_metrics.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/balanced_recovery.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/recovery_joint.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/scene_chat.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/project_delete_lock.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/scene_actions.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/work_monitor.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/manual_document.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/demo.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/chat_grading.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/recovery_options.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/processing.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/templates/lut') + ';resolve_cut_tool/templates/lut',
        '--add-data', str(ROOT / 'resolve_cut_tool/timeline_grade.py') + ';resolve_cut_tool',
        '--add-data', str(ROOT / 'resolve_cut_tool/resolve_capabilities.py') + ';resolve_cut_tool',
        '--exclude-module', 'pytest', '--exclude-module', 'matplotlib',
        '--exclude-module', 'scipy', '--exclude-module', 'pandas', '--exclude-module', 'IPython',
        str(ROOT / 'resolve_cut_gui_entry.py'),
    ])
    from resolve_cut_release import publish_gui
    print(publish_gui(ROOT / 'dist/eight_nodes/ResolveCut.exe', ROOT / 'dist/ResolveCut-8Nodes.exe'))
