import unittest
from unittest.mock import Mock,patch
from .resolve_cuts import detect


class ResolveCutsTests(unittest.TestCase):
    def fixture(self):
        r=Mock();p=r.GetProjectManager.return_value.GetCurrentProject.return_value
        p.GetUniqueId.return_value='owned-project';r.GetVersion.return_value=[21,2,0,6]
        t=p.GetMediaPool.return_value.ImportTimelineFromFile.return_value
        t.GetUniqueId.return_value='owned-timeline';p.GetCurrentTimeline.return_value=t
        p.GetDetectSceneCutsStatus.side_effect=[dict(JobStatus='Inactive'),dict(JobStatus='Analyzing',CompletionPercentage=50),dict(JobStatus='Complete',CompletionPercentage=100)]
        t.GetStartFrame.return_value=86400
        clips=[]
        for a,b in [(0,48),(48,96)]:
            c=Mock();c.GetStart.return_value=86400+a;c.GetDuration.return_value=b-a;clips.append(c)
        t.GetItemListInTrack.side_effect=[[Mock()],clips]
        return r,p,t

    def test_native_api_wait_and_exact_boundaries(self):
        r,p,t=self.fixture()
        with patch('resolve_cut_tool.resolve_cuts.write_xml'),patch('resolve_cut_tool.resolve_cuts.time.sleep'):
            ranges,report,timeline=detect(r,p,'source.mov',dict(frames=96),log=Mock())
        self.assertEqual(ranges,[(0,48),(48,96)]);self.assertIs(timeline,t)
        self.assertEqual(report['method'],'resolve_detect_scene_cuts');t.DetectSceneCuts.assert_called_once()

    def test_scene_detection_reports_progress_through_callback(self):
        r,p,t=self.fixture();updates=[]
        with patch('resolve_cut_tool.resolve_cuts.write_xml'),patch('resolve_cut_tool.resolve_cuts.time.sleep'):
            detect(r,p,'source.mov',dict(frames=96),log=Mock(),on_progress=updates.append)
        self.assertEqual(updates[0],dict(stage='scene_detection',percent=0))
        self.assertTrue(any(u.get('percent')==50 for u in updates))

    def test_cancelled_analysis_never_returns_partial_cuts(self):
        r,p,t=self.fixture();p.GetDetectSceneCutsStatus.side_effect=None;p.GetDetectSceneCutsStatus.return_value=dict(JobStatus='Cancelled')
        with patch('resolve_cut_tool.resolve_cuts.write_xml'),self.assertRaisesRegex(RuntimeError,'취소'):
            detect(r,p,'source.mov',dict(frames=96),log=Mock())

    def test_start_failure_never_polls_or_uses_another_detector(self):
        r,p,t=self.fixture();t.DetectSceneCuts.return_value=False
        with patch('resolve_cut_tool.resolve_cuts.write_xml'),self.assertRaisesRegex(RuntimeError,'시작하지 못했습니다'):
            detect(r,p,'source.mov',dict(frames=96),log=Mock())
        self.assertEqual(p.GetDetectSceneCutsStatus.call_count,1)  # Read-only preflight only.

    def test_versions_do_not_replace_actual_api_results(self):
        for version in ('21.0.0.20','21.1.0','21.2','20.0'):
            with self.subTest(version=version):
                r,p,t=self.fixture();r.GetVersion.side_effect=AssertionError('No numeric version gate')
                r.GetVersionString.return_value=version
                with patch('resolve_cut_tool.resolve_cuts.write_xml'),patch('resolve_cut_tool.resolve_cuts.time.sleep'):
                    ranges,report,_=detect(r,p,'source.mov',dict(frames=96),log=Mock())
                self.assertEqual(len(ranges),2);self.assertEqual(report['resolve_version'],version)
                self.assertFalse(report['api_validation']['version_gate'])

    def test_missing_or_invalid_status_is_rejected_before_timeline_creation(self):
        for response in (None,{},dict(JobStatus='Unknown')):
            r,p,t=self.fixture();p.GetDetectSceneCutsStatus.side_effect=None
            p.GetDetectSceneCutsStatus.return_value=response
            with patch('resolve_cut_tool.resolve_cuts.write_xml') as xml,self.assertRaisesRegex(RuntimeError,'GetDetectSceneCutsStatus'):
                detect(r,p,'source.mov',dict(frames=96))
            xml.assert_not_called();t.DetectSceneCuts.assert_not_called()

    def test_missing_detector_never_falls_back_or_returns_partial_cuts(self):
        r,p,t=self.fixture();t.DetectSceneCuts=None
        with patch('resolve_cut_tool.resolve_cuts.write_xml'),self.assertRaisesRegex(RuntimeError,'Timeline.DetectSceneCuts'):
            detect(r,p,'source.mov',dict(frames=96))
        self.assertEqual(p.GetDetectSceneCutsStatus.call_count,1)

    def test_existing_detection_is_not_restarted(self):
        r,p,t=self.fixture();p.GetDetectSceneCutsStatus.side_effect=None
        p.GetDetectSceneCutsStatus.return_value=dict(JobStatus='Analyzing')
        with patch('resolve_cut_tool.resolve_cuts.write_xml') as xml,self.assertRaisesRegex(RuntimeError,'이미 진행'):
            detect(r,p,'source.mov',dict(frames=96))
        xml.assert_not_called();t.DetectSceneCuts.assert_not_called()

    def test_changed_project_never_calls_detector(self):
        r,p,t=self.fixture();other=Mock();other.GetUniqueId.return_value='user-project'
        r.GetProjectManager.return_value.GetCurrentProject.return_value=other
        with self.assertRaisesRegex(RuntimeError,'프로젝트가 바뀌어'):detect(r,p,'source.mov',dict(frames=96))
        t.DetectSceneCuts.assert_not_called()

    def test_incomplete_coverage_is_rejected(self):
        r,p,t=self.fixture();c=Mock();c.GetStart.return_value=86400;c.GetDuration.return_value=47
        t.GetItemListInTrack.side_effect=[[Mock()],[c]]
        with patch('resolve_cut_tool.resolve_cuts.write_xml'),patch('resolve_cut_tool.resolve_cuts.time.sleep'),self.assertRaisesRegex(RuntimeError,'누락'):
            detect(r,p,'source.mov',dict(frames=96),log=Mock())
