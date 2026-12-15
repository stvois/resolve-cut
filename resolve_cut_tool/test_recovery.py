import unittest
import os
import struct
import zlib
from .native_grade import clipping_masks,clipping_counts,recover_tones,align_skin_hue
from unittest.mock import Mock,patch
from . import skin_tone as skin


class RecoveryTests(unittest.TestCase):
    def test_no_face_keeps_existing_grade_untouched(self):
        clip=Mock();clip.GetDuration.return_value=12
        with patch('resolve_cut_tool.native_grade.render_skin_samples',return_value=[b'png']*3),patch('resolve_cut_tool.native_grade.skin.detect_faces',return_value=[[],[],[]]):
            result=align_skin_hue(clip,'original',Mock())
        self.assertEqual(result['reason'],'no_face')
        self.assertEqual(result['hue_ui'],50)
        clip.GetNodeGraph.assert_not_called();clip.SetCDL.assert_not_called()

    @unittest.skipUnless(os.name=='nt','Windows built-in FaceDetector')
    def test_windows_face_detector_batch_skips_blank_frames_without_external_dependencies(self):
        def chunk(tag,data):
            return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data)&0xffffffff)
        png=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',80,80,8,2,0,0,0))
        png+=chunk(b'IDAT',zlib.compress((b'\0'+bytes([80,80,80])*80)*80))+chunk(b'IEND',b'')
        try:boxes=skin.detect_faces([png,png,png])
        except RuntimeError as exc:
            self.skipTest('Windows FaceDetector not available: '+str(exc)[:120])
        self.assertEqual(boxes,[[],[],[]])

    def test_skin_candidates_require_face_and_exclude_neutral_pixels(self):
        rgb=bytes([180,120,95])*80*80
        self.assertEqual(skin.skin_indices(rgb,80,80,[]),[])
        self.assertGreater(len(skin.skin_indices(rgb,80,80,[[.1,.1,.8,.8]])),40)
        self.assertEqual(skin.skin_indices(bytes([120,120,120])*80*80,80,80,[[.1,.1,.8,.8]]),[])

    def test_skin_measurement_rejects_insufficient_and_inconsistent_samples(self):
        rgb=bytes([180,120,95])*100
        self.assertIsNone(skin.measure([rgb]*3,[[],[],[]]))
        measured=skin.measure([rgb]*3,[list(range(0,300,3))]*3)
        self.assertIsNotNone(measured)
        self.assertAlmostEqual(measured['error_degrees'],skin.angle_delta(123,measured['angle_degrees']))

    def test_hue_fit_uses_render_feedback_for_either_rotation_direction(self):
        for derivative in (-3.6,3.6):
            baseline=dict(angle_degrees=130,error_degrees=-7)
            def evaluate(ui):
                angle=130+(ui-50)*derivative
                return dict(angle_degrees=angle,error_degrees=skin.angle_delta(123,angle))
            ui,after,attempts=skin.fit_hue(evaluate,baseline)
            self.assertLess(abs(after['error_degrees']),.01)
            self.assertTrue(40<=ui<=60)
            self.assertGreater(len(attempts),0)

    def test_hue_fit_keeps_baseline_on_invalid_renders_and_limits_rotation(self):
        baseline=dict(angle_degrees=150,error_degrees=-27)
        ui,after,_=skin.fit_hue(lambda _:None,baseline)
        self.assertEqual(ui,50);self.assertEqual(after,baseline)
        tried=[]
        def evaluate(ui):
            tried.append(ui);angle=150+(ui-50)*3
            return dict(angle_degrees=angle,error_degrees=skin.angle_delta(123,angle))
        ui,after,_=skin.fit_hue(evaluate,baseline,max_shift=5)
        self.assertEqual(ui,45);self.assertTrue(all(45<=v<=55 for v in tried))

    def test_hue_safety_counts_only_new_clipping(self):
        self.assertEqual(skin.introduced_clipping([bytes([0,100,255,50])],[bytes([0,0,255,255])]),2)

    def test_source_clipping_and_bars_are_excluded_per_channel(self):
        src=[bytes([0,8,247, 255,100,120, 4,248,50])]
        auto=[bytes([0,0,255, 255,254,1, 0,255,50])]
        masks=clipping_masks(src,auto)
        self.assertEqual([[len(g) for g in c] for c in masks],[[0,0],[1,1],[1,1]])
        self.assertEqual(clipping_counts([bytes([0,10,240,255,240,10,0,255,50])],masks),[[0,0],[0,0],[0,0]])

    def test_unclipped_cut_leaves_recovery_factory_neutral(self):
        clip=Mock();clip.GetDuration.return_value=12
        images=[bytes([20,100,230])*40]*3
        with patch('resolve_cut_tool.native_grade.render_samples',return_value=images):
            result=recover_tones(clip)
        self.assertEqual(result['status'],'neutral');clip.SetCDL.assert_not_called()

    def test_fit_recovers_variation_and_preserves_other_channels(self):
        clip=Mock();clip.GetDuration.return_value=12
        src=[bytes(v for j in range(48) for v in (30+j,100,120))]*3
        auto=[bytes([0,100,120])*48]*3
        final=[bytes(v for j in range(48) for v in (3+j,100,120))]*3
        with patch('resolve_cut_tool.native_grade.render_samples',side_effect=[auto,src,final]):
            result=recover_tones(clip)
        self.assertEqual(result['status'],'applied')
        self.assertEqual(result['after'][0][0],0)
        self.assertTrue(result['groups'][0]['detail_recovered'])
        self.assertEqual(result['offset'][1:],[0,0])
        self.assertEqual(result['slope'][1:],[1,1])
        self.assertEqual(clip.SetCDL.call_args[0][0]['NodeIndex'],'2')


if __name__=='__main__':unittest.main()
