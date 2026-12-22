import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock,patch
from . import resolve_runtime as runtime,resolve_capabilities as api


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        settings=patch.dict(os.environ,{'RESOLVE_CUT_CONFIG':str(Path(folder.name)/'settings.json')})
        settings.start();self.addCleanup(settings.stop)

    def test_frozen_home_is_temporary_and_restored_on_error(self):
        before={key:os.environ.get(key) for key in ('PYTHONHOME','PYTHON3HOME')}
        with patch.object(sys,'platform','win32'),patch.object(sys,'_MEIPASS',str(Path.cwd()/'fixture-runtime'),create=True):
            with self.assertRaises(ValueError):
                with runtime.python_home():
                    self.assertEqual(os.environ['PYTHONHOME'],str((Path.cwd()/'fixture-runtime').resolve()))
                    self.assertEqual(os.environ['PYTHONHOME'],os.environ['PYTHON3HOME'])
                    os.environ.pop('PYTHON3HOME')
                    raise ValueError('fixture')
        self.assertEqual(before,{key:os.environ.get(key) for key in before})

    def test_nonfrozen_home_uses_running_interpreter(self):
        with patch.object(sys,'platform','win32'),patch.object(sys,'base_prefix',str(Path.cwd()/'python-home')):
            with runtime.python_home():self.assertEqual(os.environ['PYTHONHOME'],str(Path(sys.base_prefix).resolve()))

    def test_connect_restores_environment_before_external_children(self):
        module=Mock();module.scriptapp.return_value='resolve'
        before=os.environ.get('PYTHONHOME')
        with patch.dict(sys.modules,{'DaVinciResolveScript':module}):self.assertEqual(runtime.connect(),'resolve')
        self.assertEqual(os.environ.get('PYTHONHOME'),before)

    def test_doctor_reports_native_crash_without_importing_in_parent(self):
        from .__main__ import isolated_connection_details
        with patch('subprocess.run',return_value=Mock(returncode=-1073741819,stderr=b'',stdout=b'')), \
             patch('resolve_cut_tool.__main__.resolve_connection') as connect:
            with self.assertRaisesRegex(RuntimeError,'C0000005'):isolated_connection_details()
        connect.assert_not_called()

    def test_doctor_timeout_does_not_terminate_resolve(self):
        from .__main__ import isolated_connection_details
        with patch('subprocess.run',side_effect=subprocess.TimeoutExpired('fixture',45)):
            with self.assertRaisesRegex(RuntimeError,'시간 초과'):isolated_connection_details()

    def test_system_error_during_native_import_is_explained(self):
        from .__main__ import resolve_connection
        with patch.object(runtime,'connect',side_effect=SystemError('initialization failed')):
            with self.assertRaisesRegex(RuntimeError,'Python 런타임 충돌'):resolve_connection()

    def test_removed_cli_switch_and_probe_rejected_before_connection(self):
        from .__main__ import main
        for args in (['run','fixture.mp4','--compatibility'],['apply','fixture','--compatibility'],['probe-scene-cuts']):
            with self.subTest(args=args),patch('sys.argv',['resolve-cut',*args]), \
                 patch('resolve_cut_tool.__main__.resolve_connection') as connect,contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as result:main()
                self.assertEqual(result.exception.code,2)
            connect.assert_not_called()

    def test_removed_analysis_is_preserved_and_rejected_before_project_selection(self):
        from .resolve_bridge import apply
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);template=root/'seed.drx';template.touch()
            original=json.dumps(dict(execution_mode='compatibility'))
            (root/'analysis.json').write_text(original,encoding='utf-8')
            resolve=Mock()
            with self.assertRaisesRegex(ValueError,'제거된'):apply(resolve,root,template)
            resolve.GetProjectManager.assert_not_called()
            self.assertEqual((root/'analysis.json').read_text(encoding='utf-8'),original)

    def test_legacy_queued_job_is_failed_without_ai_or_resolve_calls(self):
        from .web_catalog import Store
        from .web_jobs import run_worker
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'S1_2D_2K.mp4';source.touch();store=Store(root/'data')
            key=store.add_project('Fixture',str(root),1)['id'];job=store.enqueue(key,1,source,'codex',1)
            store.update_job(job['id'],compatibility=True);store.claim()
            agent=Mock();grade=Mock()
            with patch('resolve_cut_tool.__main__.resolve_connection') as connect:
                self.assertEqual(run_worker(job['id'],store.directory,agent=agent,grade=grade),1)
            agent.assert_not_called();grade.assert_not_called();connect.assert_not_called()
            failed=store.job(job['id']);self.assertEqual(failed['phase'],'failed')
            self.assertIn('제거된',failed['details']['error']);self.assertTrue(source.exists())
            from .web_progress import failure_code
            self.assertEqual(failure_code(failed['details']['error']),'removed_mode')

    def fixture(self):
        p=Mock();p.GetDetectSceneCutsStatus.return_value=dict(JobStatus='Inactive')
        clip=Mock();p.GetCurrentTimeline.return_value.GetItemListInTrack.return_value=[clip]
        return p,clip

    def test_doctor_lists_missing_measurement_apis_without_executing_grades(self):
        p,clip=self.fixture();clip.ExportFrame=None;clip.GetCDL=None;clip.GetNodeGraph.return_value.GetNodeEnabled=None
        result=api.diagnostics(p)
        for key in ('frame_export','cdl_readback','node_enabled'):
            self.assertEqual(result['checks'][key]['state'],'unverified')
        self.assertEqual(result['automatic_grading'],'unsupported')
        self.assertNotIn('compatibility_option',result)
        clip.ApplyAutoColor.assert_not_called();clip.SetCDL.assert_not_called()

    def test_known_measurement_api_missing_blocks_new_project(self):
        from .workflow import generate_drt
        p,clip=self.fixture();clip.ExportFrame=None
        resolve=Mock();resolve.GetProjectManager.return_value.GetCurrentProject.return_value=p
        with tempfile.TemporaryDirectory() as folder:
            template=Path(folder)/'seed.drx';template.touch()
            with patch('resolve_cut_tool.timeline_grade.validate_config'), \
                 patch('resolve_cut_tool.workflow.select_target_project') as select, \
                 self.assertRaisesRegex(RuntimeError,'ExportFrame'):
                generate_drt(resolve,'fixture.mp4',template=template)
            select.assert_not_called()
