import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from . import provider_paths as paths


class ProviderPathsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.addCleanup(setattr,paths,'_APPX',None)
        self.home=patch.object(paths.Path,'home',return_value=self.root/'home');self.home.start();self.addCleanup(self.home.stop)
        self.environment=patch.dict(os.environ,{'APPDATA':str(self.root/'roaming')});self.environment.start();self.addCleanup(self.environment.stop)

    def file(self,name):
        p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'owned test fixture');return p

    def test_process_path_native_has_priority(self):
        native=self.file('cli/codex.exe')
        with patch.object(paths,'registered_path',return_value='registered'),patch.object(paths.shutil,'which',return_value=str(native)),patch.object(paths,'appx_codex') as appx:
            value=paths.discover('codex')
        self.assertEqual(value['source'],'path');self.assertEqual(value['command'],[str(native)])
        appx.assert_not_called()

    def test_registered_windows_path_works_without_process_path(self):
        native=self.file('registered/codex.exe')
        def which(name,path=None):return str(native) if name=='codex.exe' and path=='registered' else None
        with patch.object(paths,'registered_path',return_value='registered'),patch.object(paths.shutil,'which',side_effect=which):
            value=paths.discover('codex')
        self.assertEqual(value['source'],'registered_path');self.assertEqual(value['command'],[str(native)])

    def test_npm_script_uses_registered_node_without_executing_shell_shim(self):
        shim=self.file('roaming/npm/codex.cmd');node=self.file('node/node.exe')
        script=self.file('roaming/npm/node_modules/@openai/codex/bin/codex.js')
        def which(name,path=None):
            if name=='codex':return str(shim)
            if name=='node.exe' and path=='registered':return str(node)
        with patch.object(paths,'registered_path',return_value='registered'),patch.object(paths.shutil,'which',side_effect=which):
            value=paths.discover('codex')
        self.assertEqual(value['source'],'npm_script');self.assertEqual(value['command'],[str(node),str(script)])
        self.assertNotIn(str(shim),value['command'])

    def test_desktop_app_fallback_is_independent_of_launch_environment(self):
        native=self.file('windows-app/app/resources/codex.exe')
        with patch.object(paths,'registered_path',return_value=''),patch.object(paths.shutil,'which',return_value=None),patch.object(paths,'appx_codex',return_value=[str(native)]) as appx:
            value=paths.discover('codex')
        self.assertEqual(value['source'],'windows_app');self.assertEqual(value['command'],[str(native)])
        appx.assert_called_once()

    def test_claude_still_uses_user_local_native_and_does_not_search_codex_app(self):
        native=self.file('home/.local/bin/claude.exe')
        with patch.object(paths,'registered_path',return_value=''),patch.object(paths.shutil,'which',return_value=None),patch.object(paths,'appx_codex') as appx:
            value=paths.discover('claude')
        self.assertEqual(value['command'],[str(native)]);appx.assert_not_called()

    def test_app_update_invalidates_deleted_path_and_cache_expires(self):
        first=self.file('v1/codex.exe');second=self.file('v2/codex.exe');paths._APPX=None
        with patch.object(paths,'_query_appx_codex',side_effect=[[str(first)],[str(second)],[str(second)]]) as query,patch.object(paths.time,'monotonic',side_effect=[0,1,2,65]):
            self.assertEqual(paths.appx_codex(),[str(first)])
            self.assertEqual(paths.appx_codex(),[str(first)])
            first.unlink();self.assertEqual(paths.appx_codex(),[str(second)])
            self.assertEqual(paths.appx_codex(),[str(second)])
        self.assertEqual(query.call_count,3)

    @unittest.skipUnless(os.name=='nt','Windows app registration')
    def test_appx_query_reads_current_user_registration_only(self):
        shell=self.file('Windows/System32/WindowsPowerShell/v1.0/powershell.exe')
        package=self.root/'registered app'
        with patch.dict(os.environ,{'SystemRoot':str(self.root/'Windows')}),patch.object(paths.subprocess,'run',return_value=subprocess.CompletedProcess([],0,json.dumps(str(package)).encode())) as run:
            found=paths._query_appx_codex()
        self.assertEqual(found,[str(package/'app/resources/codex.exe')])
        args=run.call_args.args[0];self.assertEqual(args[0],str(shell))
        self.assertIn('-NoProfile',args);self.assertIn('Get-AppxPackage -Name OpenAI.Codex',args[-1])
        self.assertNotIn('-AllUsers',args[-1]);self.assertNotIn('-User ',args[-1])

    @unittest.skipUnless(os.name=='nt','Windows app registration')
    def test_appx_timeout_or_invalid_response_is_a_safe_missing_result(self):
        self.file('Windows/System32/WindowsPowerShell/v1.0/powershell.exe')
        with patch.dict(os.environ,{'SystemRoot':str(self.root/'Windows')}):
            with patch.object(paths.subprocess,'run',side_effect=subprocess.TimeoutExpired('powershell',8)):
                self.assertEqual(paths._query_appx_codex(),[])
            with patch.object(paths.subprocess,'run',return_value=subprocess.CompletedProcess([],0,b'not-json')):
                self.assertEqual(paths._query_appx_codex(),[])

    def test_missing_cli_is_reported_and_invalid_engine_is_rejected(self):
        with patch.object(paths,'registered_path',return_value=''),patch.object(paths.shutil,'which',return_value=None),patch.object(paths,'appx_codex',return_value=[]):
            self.assertFalse(paths.discover('codex')['available'])
            with self.assertRaises(ValueError):paths.command('codex')
        with self.assertRaises(ValueError):paths.discover('arbitrary-command')

    def test_cli_diagnostics_do_not_connect_to_resolve_or_change_settings(self):
        from .__main__ import main
        config=self.root/'settings.json'
        with patch.dict(os.environ,{'RESOLVE_CUT_CONFIG':str(config)}),patch('sys.argv',['resolve-cut','providers']),patch.object(paths,'diagnostics',return_value={'codex':dict(available=True,source='windows_app',command=['fixture.exe'])}),patch('resolve_cut_tool.__main__.resolve_connection') as connect,contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(),0)
        self.assertTrue(json.loads(output.getvalue())['codex']['available']);connect.assert_not_called()
        self.assertFalse(config.exists())
