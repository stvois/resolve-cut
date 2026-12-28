"""Export only reviewed Resolve Cut source into its dedicated GitHub checkout.

Never stages files, publishes, copies user media, or changes the parent Git repo.
Existing .git in the destination is preserved; removed source files need explicit
review in the dedicated checkout rather than recursive deletion here.
"""
import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path

ROOT=Path(__file__).resolve().parent
FILES=(
    'AGENTS.md','requirements-resolve-cut.txt','requirements-resolve-cut-dev.txt',
    'resolve_cut.cmd','resolve_cut_cli_entry.py','resolve_cut_gui_entry.py',
    'build_resolve_cut.py','build_resolve_cut_onefile.py','resolve_cut_release.py',
    'windows_file_drop.py','prepare_resolve_cut_repo.py',
    'package_resolve_cut_release.py','THIRD_PARTY_NOTICES.md',
    'third_party/FFmpeg-GPL-3.0.txt','third_party/FFmpeg-build.txt',
    'third_party/ffmpeg.exe.build.txt','third_party/ffprobe.exe.build.txt',
    'third_party/Python-LICENSE.txt','third_party/NumPy-LICENSE.txt',
    'third_party/PyInstaller-COPYING.txt','third_party/zstd-LICENSE.txt',
    'third_party/Tcl-license.terms','third_party/Tk-license.terms',
    'resolve_cut_tool/__init__.py','resolve_cut_tool/__main__.py',
    'resolve_cut_tool/core.py','resolve_cut_tool/workflow.py',
    'resolve_cut_tool/resolve_bridge.py','resolve_cut_tool/native_grade.py',
    'resolve_cut_tool/drx_native.py','resolve_cut_tool/gui.py','resolve_cut_tool/drop_check.py',
    'resolve_cut_tool/skin_tone.py',
    'resolve_cut_tool/color_metrics.py',
    'resolve_cut_tool/demo.py','resolve_cut_tool/test_demo.py','resolve_cut_tool/web_assets/demo.js',
    'resolve_cut_tool/work_monitor.py','resolve_cut_tool/test_work_monitor.py','resolve_cut_tool/test_work_monitor_ui.py','resolve_cut_tool/web_assets/monitor.js',
    'resolve_cut_tool/scene_actions.py','resolve_cut_tool/test_scene_stages.py',
    'resolve_cut_tool/project_delete_lock.py','resolve_cut_tool/test_project_delete_lock.py',
    'resolve_cut_tool/scene_chat.py','resolve_cut_tool/chat_grading.py','resolve_cut_tool/test_scene_chat.py','resolve_cut_tool/test_scene_chat_http.py','resolve_cut_tool/test_scene_chat_ui.py',
    'resolve_cut_tool/recovery_joint.py','resolve_cut_tool/test_joint_recovery.py','resolve_cut_tool/test_agent_methods.py',
    'resolve_cut_tool/balanced_recovery.py','resolve_cut_tool/recovery_options.py','resolve_cut_tool/test_balanced_recovery.py',
    'resolve_cut_tool/processing.py',
    'resolve_cut_tool/gui_theme.py','resolve_cut_tool/test_theme.py','resolve_cut_tool/web_assets/theme.js',
    'resolve_cut_tool/review_requests.py','resolve_cut_tool/test_review_requests.py',
    'resolve_cut_tool/staffing.py','resolve_cut_tool/test_staffing.py',
    'resolve_cut_tool/preview.py','resolve_cut_tool/fin_media.py','resolve_cut_tool/flow.py','resolve_cut_tool/test_preview.py',
    'resolve_cut_tool/lut_profiles.py','resolve_cut_tool/test_lut_profiles.py',
    'resolve_cut_tool/templates/lut/default_timeline.drx',
    'resolve_cut_tool/templates/lut/down/05_Teal_and_Orange_LUTs_Orange_Tint/5_Teal and Orange LUTs_Orange Tint.cube',
    'resolve_cut_tool/timeline_grade.py','resolve_cut_tool/test_timeline_grade.py',
    'resolve_cut_tool/session.py','resolve_cut_tool/test_session.py',
    'resolve_cut_tool/scene_ids.py','resolve_cut_tool/test_scene_ids.py',
    'skills/resolve-cut/SKILL.md',
    'resolve_cut_tool/web_catalog.py','resolve_cut_tool/web_jobs.py','resolve_cut_tool/webapp.py',
    'resolve_cut_tool/web_startup.py',
    'resolve_cut_tool/lan_security.py','resolve_cut_tool/lan_share.py','resolve_cut_tool/test_lan.py',
    'resolve_cut_tool/team_sync.py','resolve_cut_tool/test_team_sync.py',
    'resolve_cut_tool/resolve_cuts.py','resolve_cut_tool/test_resolve_cuts.py',
    'resolve_cut_tool/resolve_capabilities.py','resolve_cut_tool/test_capabilities.py',
    'resolve_cut_tool/resolve_runtime.py','resolve_cut_tool/test_resolve_runtime.py',
    'resolve_cut_tool/web_metadata.py','resolve_cut_tool/web_state.py','resolve_cut_tool/test_web_state.py',
    'resolve_cut_tool/web_progress.py','resolve_cut_tool/web_control.py','resolve_cut_tool/test_web_progress.py',
    'resolve_cut_tool/precision_comparison.py','resolve_cut_tool/comparison_player.py',
    'resolve_cut_tool/comparison_gpu.glsl','resolve_cut_tool/comparison_pointer.lua',
    'resolve_cut_tool/test_precision.py',
    'resolve_cut_tool/comparison.py','resolve_cut_tool/comparison_viewer.py',
    'resolve_cut_tool/comparison_widgets.py','resolve_cut_tool/test_comparison.py','third_party/Pillow-LICENSE.txt',
    'resolve_cut_tool/web_start_lock.py','resolve_cut_tool/test_start_lock.py',
    'resolve_cut_tool/provider_paths.py','resolve_cut_tool/test_provider_paths.py',
    'resolve_cut_tool/web_assets/share.html','resolve_cut_tool/web_assets/share.js',
    'third_party/cryptography-LICENSES.txt','third_party/cffi-LICENSES.txt','third_party/pycparser-LICENSES.txt',
    'third_party/OpenSSL-crypto-LICENSE.txt',
    'resolve_cut_tool/test_webapp.py',
    'resolve_cut_tool/web_assets/index.html','resolve_cut_tool/web_assets/app.css','resolve_cut_tool/web_assets/app.js','resolve_cut_tool/web_assets/chat.js',
    'resolve_cut_tool/manual_document.py',
    'resolve_cut_tool/web_assets/manual.html','resolve_cut_tool/web_assets/manual.css','resolve_cut_tool/web_assets/manual.js','resolve_cut_tool/test_manual.py',
    'resolve_cut_tool/cut_detection.py',
    'resolve_cut_tool/test_tool.py','resolve_cut_tool/test_workflow.py',
    'resolve_cut_tool/test_layout.py','resolve_cut_tool/test_recovery.py',
    'resolve_cut_tool/fixtures/native_cleanup_graph.drx',
    'resolve_cut_tool/fixtures/native_cleanup_nine.drx',
    'resolve_cut_tool/templates/native_cleanup_layout.json',
    'resolve_cut_tool/templates/neutral_two_serial.png',
    'bin/libzstd.dll','bin/libzstd.LICENSE.txt',
)
IGNORE='''__pycache__/
*.py[cod]
.venv/
venv/
.env
.env.*
!.env.example
build/
dist/
*.spec
tmp/
output/
publish/
.color_tool_deps/
.web_share_deps/
.compressor-build-deps/
bin/*.exe
*.mp4
*.mov
*.mkv
*.drp
*.drt
*.log
Thumbs.db
'''


def prepare(destination):
    destination=Path(destination).resolve()
    if destination==ROOT or ROOT in destination.parents and destination.relative_to(ROOT).parts[0] in ('resolve_cut_tool','bin'):
        raise ValueError('소스나 bin 폴더를 내보내기 대상으로 사용할 수 없습니다.')
    for name in FILES:
        source=ROOT/name
        if not source.is_file():raise FileNotFoundError(source)
    destination.mkdir(parents=True,exist_ok=True)
    for name in FILES:
        target=destination/name;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(ROOT/name,target)
    readme=(ROOT/'resolve_cut_tool/README.md').read_text(encoding='utf-8')
    for target in (destination/'README.md',destination/'resolve_cut_tool/README.md'):
        target.write_text(readme,encoding='utf-8')
    # Synthetic neutral QA template. Redact this machine's gallery path only;
    # the binary grade Body and the synthetic preview remain byte-for-byte.
    template=(ROOT/'resolve_cut_tool/templates/neutral_two_serial.drx').read_text(encoding='utf-8')
    template=re.sub(r'<GalleryPath>[^<]*</GalleryPath>','<GalleryPath/>',template)
    (destination/'resolve_cut_tool/templates/neutral_two_serial.drx').write_text(template,encoding='utf-8')
    (destination/'.gitignore').write_text(IGNORE,encoding='utf-8')
    # Preserve the manifest's byte hashes across Windows/Linux Git checkouts.
    (destination/'.gitattributes').write_text('* text eol=lf\n*.dll binary\n*.png binary\n',encoding='utf-8')
    (destination/'bin/README.md').write_text('''# Runtime binaries

`libzstd.dll` (Windows x64) is redistributed with `libzstd.LICENSE.txt`.
Upstream: https://github.com/facebook/zstd

Place matching Windows x64 `ffmpeg.exe` and `ffprobe.exe` here, or add them to PATH.
They are not committed to Git. Download guidance: https://ffmpeg.org/download.html
To build bundled EXEs, both programs must be present in this directory.

The Blackmagic Resolve SDK is not redistributed; use the installed Resolve SDK.
''',encoding='utf-8')
    names=list(FILES)+['README.md','resolve_cut_tool/README.md','.gitignore','.gitattributes',
        'bin/README.md','resolve_cut_tool/templates/neutral_two_serial.drx']
    for name in names:
        target=destination/name
        if target.suffix not in ('.dll','.png'):
            target.write_bytes(target.read_bytes().replace(b'\r\n',b'\n'))
    manifest={name:hashlib.sha256((destination/name).read_bytes()).hexdigest() for name in sorted(names)}
    # Relative paths and hashes only; no personal workstation paths in Git.
    (destination/'source-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    return destination,manifest


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',default=str(ROOT/'publish/resolve-cut'))
    args=parser.parse_args()
    folder,manifest=prepare(args.output)
    print(f'Prepared {len(manifest)+1} files: {folder}')
    print('Review this checkout before committing. Authentication and push are separate steps.')
