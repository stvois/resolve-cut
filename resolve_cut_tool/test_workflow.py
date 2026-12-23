import tempfile
import contextlib
import io
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from .workflow import generate_drt
from .resolve_bridge import select_target_project


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        preflight=patch('resolve_cut_tool.workflow.preflight_native')
        preflight.start();self.addCleanup(preflight.stop)
        self.config_temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.config_temp.cleanup)
        setting=patch.dict('os.environ',{'RESOLVE_CUT_CONFIG':str(Path(self.config_temp.name)/'settings.json')})
        setting.start();self.addCleanup(setting.stop)

    def test_cli_omitted_level_defaults_to_one_without_terminal(self):
        from .__main__ import main
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'video.mp4';source.touch()
            for command in ('analyze','run','apply'):
                with patch('sys.argv',['resolve-cut',command,str(source)]), \
                     patch('builtins.input',side_effect=AssertionError('unexpected prompt')), \
                     patch('resolve_cut_tool.__main__.resolve_connection'), \
                     patch('resolve_cut_tool.__main__.export') as export, \
                     patch('resolve_cut_tool.__main__.apply') as apply, \
                     patch('resolve_cut_tool.__main__.generate_drt') as generate:
                    self.assertEqual(main(),0)
                called={'analyze':export,'run':generate,'apply':apply}[command]
                self.assertEqual(called.call_args.kwargs['processing_level'],1)

    def test_cli_invalid_level_fails_before_resolve(self):
        from .__main__ import main
        for command in ('analyze','run','apply'):
            with patch('sys.argv',['resolve-cut',command,'does-not-exist']), \
                 patch('resolve_cut_tool.__main__.resolve_connection') as connect, \
                 contextlib.redirect_stderr(io.StringIO()) as errors:
                # Invalid input still stops; omitted level itself is valid.
                with patch('sys.argv',['resolve-cut',command,'does-not-exist','--level','0']):
                    with self.assertRaises(SystemExit):main()
            connect.assert_not_called()

    def test_cli_explicit_level_passes_to_workflow_without_prompt(self):
        from .__main__ import main
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'video.mp4';source.touch()
            with patch('sys.argv',['resolve-cut','run',str(source),'--level','2']), \
                 patch('builtins.input',side_effect=AssertionError('unexpected prompt')), \
                 patch('resolve_cut_tool.__main__.resolve_connection'), \
                 patch('resolve_cut_tool.__main__.generate_drt') as generate:
                self.assertEqual(main(),0)
            self.assertEqual(generate.call_args.kwargs['processing_level'],2)

    def test_workflow_rejects_invalid_level_before_project_selection(self):
        resolve=Mock()
        with self.assertRaisesRegex(ValueError,'처리 단계'):
            generate_drt(resolve,'video.mp4',processing_level=0)
        resolve.GetProjectManager.assert_not_called()

    def test_missing_source_never_connects(self):
        from .__main__ import main
        with patch('sys.argv',['resolve-cut','run','does-not-exist.mp4']), \
             patch('resolve_cut_tool.__main__.resolve_connection') as connect, \
             contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(),1)
        connect.assert_not_called()

    def test_gui_level_defaults_to_one_without_opening_window(self):
        from .gui import App
        form=Mock();form.processing_level.get.return_value=''
        self.assertEqual(App.selected_level(form),1)
        for level,label in ((1,'1단계 빠르게'),(2,'2단계 밸런스'),(3,'3단계 꼼꼼히')):
            form.processing_level.get.return_value=label
            self.assertEqual(App.selected_level(form),level)

    def test_gui_start_without_level_never_starts_worker_or_connects(self):
        from .gui import App
        form=Mock();form.selected_level.side_effect=ValueError('처리 단계를 먼저 선택하세요')
        with patch('resolve_cut_tool.gui.messagebox.showerror') as error, \
             patch('resolve_cut_tool.gui.threading.Thread') as worker, \
             patch('resolve_cut_tool.gui.resolve_connection') as connect:
            App.begin(form)
        error.assert_called_once();worker.assert_not_called();connect.assert_not_called()
        form.target_options.assert_not_called()

    def test_cli_folder_defaults_to_one_new_project_per_video(self):
        from .__main__ import main
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            for name in ('B.mp4','A.mov','ignore.txt'):(folder/name).touch()
            with patch('sys.argv',['resolve-cut','run',temp,'--level','3']),patch('resolve_cut_tool.__main__.resolve_connection') as connect,patch('resolve_cut_tool.__main__.generate_drt') as generate:
                self.assertEqual(main(),0)
            connect.assert_called_once_with(require_project=False)
            self.assertEqual([call.args[1].name for call in generate.call_args_list],['A.mov','B.mp4'])
            for call in generate.call_args_list:
                self.assertIsNone(call.args[2])
                self.assertIsNone(call.args[3])
                self.assertIsNone(call.kwargs['project_name'])
                self.assertFalse(call.kwargs['use_current_project'])
            with patch('sys.argv',['resolve-cut','run',temp,'--project-name','Shared','--level','3']),patch('resolve_cut_tool.__main__.resolve_connection') as connect,contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(),1)
                connect.assert_not_called()

    def test_gui_defaults_to_automatic_new_project(self):
        from .gui import App
        form=Mock();form.use_current_project.get.return_value=False;form.project_name.get.return_value=' '
        self.assertEqual(App.target_options(form),dict(project_name=None,use_current_project=False))
        form.project_name.get.return_value=' New '
        self.assertEqual(App.target_options(form),dict(project_name='New',use_current_project=False))
        form.use_current_project.get.return_value=True
        self.assertEqual(App.target_options(form),dict(project_name=None,use_current_project=True))

    def test_one_call_runs_analysis_then_nodes_and_drt(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp);template=folder/'seed.drx';template.write_text('seed')
            resolve=Mock();project=resolve.GetProjectManager.return_value.GetCurrentProject.return_value
            project.GetUniqueId.return_value='original-project';project.GetName.return_value='Test'
            expected={'status':'complete','timeline_drt':str(folder/'timeline.drt')}
            prepared=[]
            timeline=Mock()
            def exported(*args,**kwargs):
                kwargs['cut_detector']({})
                return folder
            with patch('resolve_cut_tool.resolve_cuts.detect',return_value=([],{},timeline)),patch('resolve_cut_tool.workflow.export',side_effect=exported) as analyze, patch('resolve_cut_tool.workflow.apply',return_value=expected) as apply:
                bundle,report=generate_drt(resolve,'source.mp4',folder,template=template,log=lambda _:None,on_prepared=prepared.append,use_current_project=True,processing_level=3)
            self.assertEqual(bundle,folder);self.assertEqual(report,expected)
            self.assertEqual(prepared,[folder]);analyze.assert_called_once()
            apply.assert_called_once_with(resolve,folder,template,expected_project_id='original-project',processing_level=3,prepared_timeline=timeline,recovery_method='balanced')

    def test_project_change_during_analysis_does_not_apply(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp);template=folder/'seed.drx';template.write_text('seed')
            resolve=Mock();before=Mock();after=Mock()
            before.GetUniqueId.return_value='before';after.GetUniqueId.return_value='after'
            before.GetName.return_value='Test'
            resolve.GetProjectManager.return_value.GetCurrentProject.side_effect=[before,after]
            prepared=[]
            with patch('resolve_cut_tool.workflow.export',return_value=folder),patch('resolve_cut_tool.workflow.apply') as apply:
                with self.assertRaisesRegex(RuntimeError,'프로젝트가 바뀌어'):
                    generate_drt(resolve,'source.mp4',folder,template=template,log=lambda _:None,on_prepared=prepared.append,use_current_project=True,processing_level=3)
                apply.assert_not_called()
            self.assertEqual(prepared,[folder])

    def test_no_project_fails_before_analysis(self):
        with tempfile.TemporaryDirectory() as temp:
            template=Path(temp)/'seed.drx';template.write_text('seed')
            resolve=Mock();resolve.GetProjectManager.return_value.GetCurrentProject.return_value=None
            with patch('resolve_cut_tool.workflow.export') as analyze:
                with self.assertRaisesRegex(RuntimeError,'대상 프로젝트'):
                    generate_drt(resolve,'source.mp4',temp,template=template,use_current_project=True,processing_level=3)
                analyze.assert_not_called()

    def test_destination_is_required_before_any_project_mutation(self):
        resolve=Mock()
        for options in ({}, {'project_name':'  '}, {'project_name':'new','use_current_project':True}):
            with self.assertRaises(ValueError):
                select_target_project(resolve,**options)
        resolve.GetProjectManager.assert_not_called()

    def test_duplicate_name_never_saves_or_switches_existing_project(self):
        resolve=Mock();manager=resolve.GetProjectManager.return_value
        manager.GetProjectListInCurrentFolder.return_value=['Existing']
        with self.assertRaisesRegex(ValueError,'이미'):
            select_target_project(resolve,'existing')
        manager.SaveProject.assert_not_called();manager.CreateProject.assert_not_called()

    def test_failed_save_or_create_never_falls_back_to_existing(self):
        for save_ok, create_ok in ((False,True),(True,False)):
            resolve=Mock();manager=resolve.GetProjectManager.return_value
            manager.GetProjectListInCurrentFolder.return_value=[]
            manager.SaveProject.return_value=save_ok
            if not create_ok:manager.CreateProject.return_value=None
            with self.assertRaises(RuntimeError):
                select_target_project(resolve,'New')
            if not save_ok:manager.CreateProject.assert_not_called()

    def test_new_project_workflow_pins_created_id_and_preserves_old_media(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp);template=folder/'seed.drx';template.write_text('seed')
            resolve=Mock();manager=resolve.GetProjectManager.return_value
            old=Mock();old.GetUniqueId.return_value='old'
            new=Mock();new.GetUniqueId.return_value='new';new.GetName.return_value='New'
            manager.GetCurrentProject.side_effect=[old,new,new]
            manager.GetProjectListInCurrentFolder.return_value=['Old']
            manager.CreateProject.return_value=new
            timeline=Mock()
            def exported(*args,**kwargs):
                kwargs['cut_detector']({})
                return folder
            with patch('resolve_cut_tool.resolve_cuts.detect',return_value=([],{},timeline)),patch('resolve_cut_tool.workflow.export',side_effect=exported),patch('resolve_cut_tool.workflow.apply',return_value={'timeline_drt':'test.drt'}) as apply:
                generate_drt(resolve,'source.mp4',folder,template=template,project_name='New',log=lambda _:None,processing_level=3)
            manager.SaveProject.assert_called_once();manager.CreateProject.assert_called_once_with('New')
            old.GetMediaPool.assert_not_called()
            apply.assert_called_once_with(resolve,folder,template,expected_project_id='new',processing_level=3,prepared_timeline=timeline,recovery_method='balanced')

    def test_new_project_works_without_an_open_project(self):
        resolve=Mock();manager=resolve.GetProjectManager.return_value;new=Mock()
        new.GetName.return_value='New';new.GetUniqueId.return_value='new'
        manager.GetProjectListInCurrentFolder.return_value=[]
        manager.CreateProject.return_value=new;manager.GetCurrentProject.side_effect=[None,new]
        self.assertIs(select_target_project(resolve,'New'),new)
        manager.SaveProject.assert_not_called()

    def test_incorrect_created_project_cannot_be_used(self):
        resolve=Mock();manager=resolve.GetProjectManager.return_value
        manager.GetProjectListInCurrentFolder.return_value=[]
        manager.CreateProject.return_value=manager.GetCurrentProject.return_value
        with self.assertRaisesRegex(RuntimeError,'고유 ID'):
            select_target_project(resolve,'New')

    def test_automatic_name_uses_video_stem_and_never_reuses_collision(self):
        resolve=Mock();manager=resolve.GetProjectManager.return_value;new=Mock()
        new.GetName.return_value='Scene_ResolveCut_3';new.GetUniqueId.return_value='new'
        old=Mock();old.GetUniqueId.return_value='old'
        manager.GetCurrentProject.side_effect=[old,new]
        manager.CreateProject.return_value=new
        manager.GetProjectListInCurrentFolder.return_value=['scene_resolvecut','Scene_ResolveCut_2']
        self.assertIs(select_target_project(resolve,source='Scene.mov'),new)
        manager.CreateProject.assert_called_once_with('Scene_ResolveCut_3')
        manager.LoadProject.assert_not_called()


if __name__=='__main__':
    unittest.main()
