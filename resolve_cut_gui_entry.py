"""Frozen GUI entry point, including a noninteractive startup diagnostic."""
import json
import sys
from pathlib import Path


def main():
    if len(sys.argv)==3 and sys.argv[1]=='--connection-check':
        from resolve_cut_tool.__main__ import connection_details
        result=connection_details();result['gui_window_created']=False
        Path(sys.argv[2]).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        return
    if len(sys.argv)>1 and sys.argv[1] in ('web','--web-worker','compare','comparison-player','timeline-grade','preview','flow'):
        from resolve_cut_tool.__main__ import main as cli_main
        raise SystemExit(cli_main())
    if len(sys.argv)==3 and sys.argv[1]=='--runtime-check':
        # CLI-only package diagnostic: never creates a Tk window or connects
        # to Resolve. Safe to run when GUI automation is not authorized.
        from resolve_cut_tool.core import program
        from resolve_cut_tool.__main__ import DEFAULT_TEMPLATE
        from resolve_cut_tool.drx_native import inspect,WORKFLOW_LABELS
        import tkinter
        result=dict(frozen=bool(getattr(sys,'frozen',False)),
                    ffmpeg=program('ffmpeg'),ffprobe=program('ffprobe'),
                    neutral_nodes=len(inspect(DEFAULT_TEMPLATE.read_text(encoding='utf-8'))),
                    workflow_labels=list(WORKFLOW_LABELS),tk_version=tkinter.TkVersion,
                    gui_window_created=False)
        from resolve_cut_tool import skin_tone
        from resolve_cut_tool import native_grade
        result['color_quality_audit_support']=callable(native_grade.metrics.audit)
        result['skin_hue_support']=True
        result['body_skin_fallback_support']=callable(native_grade.skin.body_skin_masks)
        result['profile_skin_fallback_support']=callable(native_grade.skin.profile_skin_masks)
        result['processing_levels']=native_grade.processing.LABELS
        result['default_processing_level']=native_grade.processing.require_level(None)
        from resolve_cut_tool import webapp
        result['webapp_support']=callable(webapp.serve)
        from resolve_cut_tool import timeline_grade
        result['timeline_grade_support']=callable(timeline_grade.apply_disabled)
        from resolve_cut_tool import lut_profiles
        result['default_timeline_lut_nodes']=lut_profiles.prepared(lut_profiles.ASSETS/'default_timeline.drx')[1]['node_count']
        result['default_cube_bundled']=(lut_profiles.ASSETS/lut_profiles.CUBE).is_file()
        from resolve_cut_tool import comparison_viewer
        result['comparison_support']=callable(comparison_viewer.ComparisonWindow) and comparison_viewer.Image is not None
        from resolve_cut_tool import precision_comparison
        result['comparison_engine']='d3d11'
        result['comparison_requested_bits']=10
        result['comparison_physical_output_verified']=False
        result['comparison_pipeline_bits']=16
        try:
            boxes=skin_tone.detect_faces([DEFAULT_TEMPLATE.with_suffix('.png').read_bytes()]*2)
            result['windows_face_detector_available']=len(boxes)==2
        except (OSError,RuntimeError,ValueError):
            result['windows_face_detector_available']=False
        Path(sys.argv[2]).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        return
    from resolve_cut_tool.gui import App
    if (len(sys.argv) == 3 and sys.argv[1] == '--smoke-test') or (len(sys.argv) == 5 and sys.argv[1] == '--verify-onefile'):
        from resolve_cut_tool.core import program, ROOT, export
        from resolve_cut_tool.__main__ import DEFAULT_TEMPLATE
        app = App()
        app.withdraw()
        app.update_idletasks()
        report = dict(gui_initialized=True, frozen=bool(getattr(sys, 'frozen', False)),
                      template_exists=DEFAULT_TEMPLATE.is_file(), ffmpeg=program('ffmpeg'),
                      ffprobe=program('ffprobe'), output_root=str(ROOT),
                      default_template=app.template.get())
        report['auto_drt_button'] = 'DRT 자동' in str(app.start['text'])
        from resolve_cut_tool.drx_native import inspect, WORKFLOW_LABELS
        report['native_runtime'] = len(inspect(DEFAULT_TEMPLATE.read_text(encoding='utf-8'))) == 2
        report['workflow_labels'] = list(WORKFLOW_LABELS)
        if sys.argv[1] == '--verify-onefile':
            from resolve_cut_tool.drop_check import check_drop
            report['file_drop'] = check_drop(app, sys.argv[2])
        app.destroy()
        report['drop_cleanup'] = app.file_drop.closed and not app.file_drop.handles
        if sys.argv[1] == '--verify-onefile':
            folder = export(sys.argv[2], sys.argv[3], threshold=.08, log=lambda _: None)
            analysis = json.loads((folder / 'analysis.json').read_text(encoding='utf-8'))
            report['analysis'] = dict(shots=len(analysis['shots']), bundle=str(folder),
                                      xml=(folder / 'timeline.xml').is_file(),
                                      bridge=(folder / 'apply_in_resolve.py').is_file())
            output = Path(sys.argv[4])
        else:
            output = Path(sys.argv[2])
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
        return
    App().mainloop()


if __name__ == '__main__':
    try:
        main()
    except Exception:
        import traceback
        testing = len(sys.argv) > 1 and sys.argv[1] in ('--smoke-test', '--verify-onefile','--runtime-check')
        output = Path(sys.argv[-1]) if testing else Path(sys.executable).with_name('ResolveCut-error.log')
        output.write_text(traceback.format_exc(), encoding='utf-8')
        if not testing:
            from tkinter import messagebox
            messagebox.showerror('Resolve Cut 시작 실패', f'오류 기록: {output}')
        raise SystemExit(1)
