import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from . import session


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        env=patch.dict(os.environ,RESOLVE_CUT_CONFIG=str(self.root/'settings.json'))
        env.start();self.addCleanup(env.stop)

    def video(self,name):
        path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True);path.touch();return path

    def test_scene_library_survives_reload_and_filters_generated_outputs(self):
        first=self.video('project/s012/mov/first.mov')
        target=self.video('project/S021/2d/final.mp4')
        self.video('project/S021/drt/render.mp4')
        session.remember_source(first)
        for number in ('21','s21','S021','S#21','21씬','씬21'):
            self.assertEqual(session.resolve_scene(number),target.resolve())
        self.assertEqual(Path(session.load()['active_root']),first.parent.parent.parent.resolve())

    def test_duplicate_scene_or_video_is_not_selected_arbitrarily(self):
        self.video('project/s21/a.mov');self.video('project/s21/b.mp4')
        session.set_root(self.root/'project')
        with self.assertRaisesRegex(ValueError,'하나로'):session.resolve_scene('s21')
        (self.root/'project/021').mkdir()
        with self.assertRaisesRegex(ValueError,'여러 개'):session.resolve_scene('21')

    def test_new_project_changes_context_and_missing_scene_does_not_fallback(self):
        first=self.video('one/s12/a.mov');second=self.video('two/s12/b.mov')
        session.remember_source(first);session.remember_source(second)
        self.assertEqual(session.resolve_scene('12'),second.resolve())
        with self.assertRaises(ValueError):session.resolve_scene('99')
        self.assertEqual(len(session.load()['libraries']),2)
        session.remember_source(self.video('unstructured/movie.mov'))
        with self.assertRaisesRegex(ValueError,'저장소가 없습니다'):session.resolve_scene('12')

    def test_scene_ambiguity_stops_before_resolve_and_failed_work_does_not_remember(self):
        from .__main__ import main
        self.video('project/s21/a.mov');self.video('project/s21/b.mov');session.set_root(self.root/'project')
        before=session.config_path().read_bytes()
        with patch('sys.argv',['rc','run','s21']),patch('resolve_cut_tool.__main__.resolve_connection') as connect,contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(),1)
        connect.assert_not_called()
        source=self.video('other/s12/a.mov')
        with patch('sys.argv',['rc','run',str(source)]),patch('resolve_cut_tool.__main__.resolve_connection'),patch('resolve_cut_tool.__main__.generate_drt',side_effect=RuntimeError('test failure')),contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(),1)
        self.assertEqual(session.config_path().read_bytes(),before)

    def test_setup_registers_local_install_without_touching_existing_custom_skill(self):
        target=self.root/'skills'
        result=session.install_agent(target)
        self.assertTrue(Path(result['skill']).is_file())
        self.assertTrue(session.load()['cli_command'])
        session.install_agent(target)
        Path(result['skill']).write_text('my own skill')
        with self.assertRaisesRegex(ValueError,'덮어쓰지'):session.install_agent(target)
        self.assertEqual(Path(result['skill']).read_text(),'my own skill')

    def test_context_commands_have_no_resolve_side_effects(self):
        from .__main__ import main
        target=self.video('project/s21/a.mov');session.set_root(self.root/'project')
        with patch('sys.argv',['rc','scene','s21']),patch('resolve_cut_tool.__main__.resolve_connection') as connect,contextlib.redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(main(),0)
        connect.assert_not_called();self.assertEqual(json.loads(stdout.getvalue())['source'],str(target.resolve()))
