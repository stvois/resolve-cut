import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from .workflow import generate_drt


class WorkflowTests(unittest.TestCase):
    def test_one_call_runs_analysis_then_nodes_and_drt(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp);template=folder/'seed.drx';template.write_text('seed')
            resolve=Mock();project=resolve.GetProjectManager.return_value.GetCurrentProject.return_value
            project.GetUniqueId.return_value='original-project';project.GetName.return_value='Test'
            expected={'status':'complete','timeline_drt':str(folder/'timeline.drt')}
            prepared=[]
            with patch('resolve_cut_tool.workflow.export',return_value=folder) as analyze, patch('resolve_cut_tool.workflow.apply',return_value=expected) as apply:
                bundle,report=generate_drt(resolve,'source.mp4',folder,template=template,log=lambda _:None,on_prepared=prepared.append)
            self.assertEqual(bundle,folder);self.assertEqual(report,expected)
            self.assertEqual(prepared,[folder]);analyze.assert_called_once()
            apply.assert_called_once_with(resolve,folder,template,expected_project_id='original-project')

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
                    generate_drt(resolve,'source.mp4',folder,template=template,log=lambda _:None,on_prepared=prepared.append)
                apply.assert_not_called()
            self.assertEqual(prepared,[folder])

    def test_no_project_fails_before_analysis(self):
        with tempfile.TemporaryDirectory() as temp:
            template=Path(temp)/'seed.drx';template.write_text('seed')
            resolve=Mock();resolve.GetProjectManager.return_value.GetCurrentProject.return_value=None
            with patch('resolve_cut_tool.workflow.export') as analyze:
                with self.assertRaisesRegex(RuntimeError,'대상 프로젝트'):
                    generate_drt(resolve,'source.mp4',temp,template=template)
                analyze.assert_not_called()


if __name__=='__main__':
    unittest.main()
