import unittest
from unittest.mock import Mock
from . import resolve_capabilities as api
from .native_grade import apply_nodes
from .web_progress import failure_code


class CapabilityTests(unittest.TestCase):
    def test_callable_proxy_with_no_response_is_not_support(self):
        proxy=Mock();proxy.ApplyAutoColor.return_value=None
        with self.assertRaisesRegex(RuntimeError,'TimelineItem.ApplyAutoColor'):
            api.invoke(proxy,'ApplyAutoColor','TimelineItem.ApplyAutoColor()')

    def test_missing_and_unsupported_methods_are_named(self):
        for target in (None,object(),Mock(ApplyAutoColor=None),Mock(ApplyAutoColor=Mock(side_effect=TypeError('unsupported')))):
            with self.subTest(target=target),self.assertRaisesRegex(RuntimeError,'ApplyAutoColor'):
                api.invoke(target,'ApplyAutoColor','TimelineItem.ApplyAutoColor()')
        self.assertEqual(failure_code('Resolve 공식 API 지원 확인 실패: API'), 'resolve_version')

    def test_call_failure_is_not_silently_converted_to_success(self):
        target=Mock();target.ApplyAutoColor.return_value=False
        self.assertIs(api.invoke(target,'ApplyAutoColor','TimelineItem.ApplyAutoColor()'),False)

    def test_doctor_never_executes_mutating_capability_probes(self):
        p=Mock();p.GetDetectSceneCutsStatus.return_value=dict(JobStatus='Inactive')
        t=p.GetCurrentTimeline.return_value;clip=Mock();t.GetItemListInTrack.return_value=[clip]
        result=api.diagnostics(p)
        self.assertFalse(result['version_gate'])
        self.assertEqual(result['checks']['scene_status']['state'],'readback_verified')
        self.assertEqual(result['checks']['auto_color']['state'],'not_executed')
        t.DetectSceneCuts.assert_not_called();clip.ApplyAutoColor.assert_not_called()

    def test_doctor_missing_context_is_unverified(self):
        p=Mock();p.GetDetectSceneCutsStatus.return_value=None;p.GetCurrentTimeline.return_value=None
        result=api.diagnostics(p)
        self.assertEqual(result['checks']['scene_status']['state'],'unverified')
        self.assertEqual(result['checks']['auto_color']['state'],'no_timeline_or_clip')

    def test_missing_auto_color_stops_before_gallery_and_grade_changes(self):
        r,p,t,clip=Mock(),Mock(),Mock(),Mock();clip.ApplyAutoColor=None
        with self.assertRaisesRegex(RuntimeError,'ApplyAutoColor'):
            apply_nodes(r,p,t,[clip],[dict(index=1)],None,None,{}, {},Mock(),processing_level=1)
        p.GetGallery.assert_not_called();clip.GetNodeGraph.assert_not_called()

    def test_version2_missing_lut_api_stops_before_any_grade_changes(self):
        r,p,t,clip=Mock(),Mock(),Mock(),Mock()
        clip.GetNodeGraph.return_value.SetLUT=None
        with self.assertRaisesRegex(RuntimeError,'SetLUT'):
            apply_nodes(r,p,t,[clip],[dict(index=1)],None,None,{}, {},Mock(),processing_level=1,recovery_method='balanced')
        p.GetGallery.assert_not_called();p.RefreshLUTList.assert_not_called();clip.ApplyAutoColor.assert_not_called()

    def test_grading_preflight_has_no_numeric_version_gate(self):
        r,p,t,clip=Mock(),Mock(),Mock(),Mock()
        r.GetVersion.side_effect=AssertionError('No numeric version gate')
        p.GetGallery.return_value.CreateGalleryStillAlbum.return_value=None
        with self.assertRaisesRegex(RuntimeError,'Gallery'):
            apply_nodes(r,p,t,[clip],[dict(index=1)],None,None,{}, {},Mock(),processing_level=1)
        r.GetVersion.assert_not_called();p.GetGallery.assert_called_once()
        clip.ApplyAutoColor.assert_not_called()
