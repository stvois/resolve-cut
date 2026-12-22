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
from . import drx_native as drx,resolve_runtime as runtime
from . import resolve_capabilities as api
from .workflow import generate_drt


class CompatibilityTests(unittest.TestCase):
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
                    os.environ.pop('PYTHON3HOME')  # Newer official loaders remove this themselves.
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

    def test_doctor_reports_native_crash_code_instead_of_importing_in_parent(self):
        from .__main__ import isolated_connection_details
        with patch('subprocess.run',return_value=Mock(returncode=-1073741819,stderr=b'',stdout=b'')), \
             patch('resolve_cut_tool.__main__.resolve_connection') as connect:
            with self.assertRaisesRegex(RuntimeError,'C0000005'):isolated_connection_details()
        connect.assert_not_called()

    def test_doctor_timeout_names_connection_and_does_not_touch_resolve(self):
        from .__main__ import isolated_connection_details
        with patch('subprocess.run',side_effect=subprocess.TimeoutExpired('fixture',45)):
            with self.assertRaisesRegex(RuntimeError,'시간 초과'):isolated_connection_details()

    def test_system_error_during_native_import_is_explained(self):
        from .__main__ import resolve_connection
        with patch.object(runtime,'connect',side_effect=SystemError('initialization failed')):
            with self.assertRaisesRegex(RuntimeError,'Python 런타임 충돌'):resolve_connection()

    def test_neutral_workflow_has_no_auto_payload_and_retains_serial_layout(self):
        template=Path(__file__).with_name('templates')/'neutral_two_serial.drx'
        result=drx.compose_workflow(template.read_text(encoding='utf-8'),neutral_first=True)
        nodes=drx.inspect(result)
        self.assertEqual(len(nodes),9);self.assertFalse(any(n['auto_payload'] for n in nodes))
        self.assertEqual([n['label'] for n in nodes],list(drx.workflow_labels(True)))
        self.assertEqual(sorted(drx.serial_connections(result)),[(i,i+1) for i in range(1,9)])
        self.assertEqual(drx.layout_info(result)['positions'],drx.cleanup_positions())
        from .native_grade import verify_neutral_cdl
        for saturation in (1.,'1.0'):
            verify_neutral_cdl(dict(Slope='1 1 1',Offset='0 0 0',Power='1 1 1',Saturation=saturation))
        with self.assertRaises(RuntimeError):
            verify_neutral_cdl(dict(Slope='1 1 1',Offset='0 0 0',Power='1 1 1',Saturation=float('nan')))

    def test_native_workflow_still_requires_real_auto_payload(self):
        template=Path(__file__).with_name('templates')/'neutral_two_serial.drx'
        with self.assertRaisesRegex(ValueError,'Auto Color'):drx.compose_workflow(template.read_text(encoding='utf-8'))

    def test_native_missing_status_rejected_before_project_creation(self):
        r=Mock();p=r.GetProjectManager.return_value.GetCurrentProject.return_value
        p.GetDetectSceneCutsStatus=None
        with tempfile.TemporaryDirectory() as folder:
            template=Path(folder)/'seed.drx';template.touch()
            with patch('resolve_cut_tool.workflow.select_target_project') as select, \
                 patch('resolve_cut_tool.timeline_grade.validate_config'), \
                 self.assertRaisesRegex(RuntimeError,'GetDetectSceneCutsStatus'):
                generate_drt(r,'fixture.mp4',template=template,processing_level=1)
            select.assert_not_called()

    def test_compatibility_explicitly_uses_ffmpeg_and_no_prepared_resolve_timeline(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);template=root/'seed.drx';template.touch();p=Mock();p.GetUniqueId.return_value='owned';p.GetName.return_value='Fixture'
            r=Mock();r.GetProjectManager.return_value.GetCurrentProject.return_value=p
            with patch('resolve_cut_tool.workflow.preflight_native') as preflight, \
                 patch('resolve_cut_tool.workflow.select_target_project',return_value=p), \
                 patch('resolve_cut_tool.timeline_grade.validate_config'), \
                 patch('resolve_cut_tool.workflow.export',return_value=root) as analyze, \
                 patch('resolve_cut_tool.workflow.apply',return_value={'timeline_drt':'fixture.drt'}) as apply:
                generate_drt(r,'fixture.mp4',template=template,compatibility=True,log=Mock())
            preflight.assert_not_called();self.assertTrue(analyze.call_args.kwargs['compatibility'])
            self.assertNotIn('cut_detector',analyze.call_args.kwargs)
            self.assertIsNone(apply.call_args.kwargs['prepared_timeline']);self.assertTrue(apply.call_args.kwargs['compatibility'])

    def test_cli_flag_is_explicitly_forwarded(self):
        from .__main__ import main
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'fixture.mp4';source.touch()
            with patch('sys.argv',['resolve-cut','run',str(source),'--compatibility']), \
                 patch('resolve_cut_tool.__main__.resolve_connection'), \
                 patch('resolve_cut_tool.__main__.generate_drt') as run:
                self.assertEqual(main(),0)
            self.assertTrue(run.call_args.kwargs['compatibility'])

    def test_web_queue_freezes_explicit_compatibility_choice(self):
        from .web_catalog import Store
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'S1_2D_2K.mp4';source.touch();store=Store(root/'data')
            key=store.add_project('Fixture',str(root),1)['id']
            job=store.enqueue(key,1,source,'codex',1,compatibility=True)
            self.assertTrue(store.job(job['id'])['details']['compatibility'])
            with self.assertRaises(ValueError):store.enqueue(key,1,source,'codex',1,compatibility='true')
