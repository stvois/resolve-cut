import unittest
import os
import struct
import zlib
from .native_grade import clipping_masks,clipping_counts,recover_tones,align_skin_hue
from unittest.mock import Mock,patch
from . import skin_tone as skin
from . import color_metrics as metrics


class RecoveryTests(unittest.TestCase):
    def test_processing_levels_limit_fallback_work_and_sample_counts(self):
        for level,count in ((1,3),(2,3),(3,5)):
            clip=Mock();clip.GetDuration.return_value=100
            with patch('resolve_cut_tool.native_grade.render_skin_samples',return_value=[b'png']*count) as render, \
                 patch('resolve_cut_tool.native_grade.skin.detect_faces',return_value=[[]]*count), \
                 patch('resolve_cut_tool.native_grade.png_rgb',return_value=bytes([80,80,80])*80*80), \
                 patch('resolve_cut_tool.native_grade.skin.dimensions',return_value=(80,80)), \
                 patch('resolve_cut_tool.native_grade.skin.body_skin_masks',return_value=([[]]*count,None,{})) as body, \
                 patch('resolve_cut_tool.native_grade.skin.profile_skin_masks',return_value=([[]]*count,None,{})) as profile:
                result=align_skin_hue(clip,'original',Mock(),level)
            self.assertEqual(len(render.call_args.args[1]),count)
            self.assertEqual(body.call_count,int(level>=2));self.assertEqual(profile.call_count,int(level==3))
            self.assertEqual(result['measurement_method'],'unmeasured');clip.SetCDL.assert_not_called()

    def test_fast_hue_budget_caps_invalid_candidate_renders(self):
        attempts=[]
        skin.fit_hue(lambda ui:attempts.append(ui),dict(angle_degrees=140,error_degrees=-17),max_iterations=4)
        self.assertEqual(len(attempts),4)

    def test_final_five_sample_guard_restores_rgb_when_short_skin_sampling_misses_damage(self):
        from .native_grade import audit_with_hue_guard
        clip=Mock();clip.GetCDL.return_value=dict(Slope='1 1 1',Offset='0 0 0')
        skin_report=dict(status='applied',hue_ui=48,after={'error_degrees':.1});recovery={};path=Mock()
        safe=dict(quality_limited_channels=[])
        with patch('resolve_cut_tool.native_grade.audit_final_color',side_effect=[dict(quality_limited_channels=['R']),safe]):
            self.assertEqual(audit_with_hue_guard(clip,recovery,skin_report,'rgb grade',path),safe)
        path.write_text.assert_called_once_with('rgb grade',encoding='utf-8')
        self.assertEqual(skin_report['reason'],'final_quality_guard');self.assertEqual(skin_report['hue_ui'],50)
        self.assertNotIn('after',skin_report)
        with patch('resolve_cut_tool.native_grade.audit_final_color',return_value=dict(quality_limited_channels=['R'])):
            with self.assertRaisesRegex(RuntimeError,'최종 RGB 품질'):
                audit_with_hue_guard(clip,{},dict(after=None),'rgb',Mock())
    def test_already_aligned_normal_skin_does_not_rewrite_existing_grade(self):
        clip=Mock();clip.GetDuration.return_value=24;path=Mock()
        before=dict(angle_degrees=123.5,error_degrees=-.5)
        with patch('resolve_cut_tool.native_grade.render_skin_samples',return_value=[b'png']*5), \
             patch('resolve_cut_tool.native_grade.skin.detect_faces',return_value=[[[.1,.1,.8,.8]]]*5), \
             patch('resolve_cut_tool.native_grade.png_rgb',return_value=bytes([180,120,95])*80*80), \
             patch('resolve_cut_tool.native_grade.skin.dimensions',return_value=(80,80)), \
             patch('resolve_cut_tool.native_grade.skin.measure',return_value=before):
            result=align_skin_hue(clip,'unchanged grade',path)
        self.assertEqual(result['reason'],'already_within_tolerance')
        clip.SetCDL.assert_not_called();clip.GetNodeGraph.assert_not_called();path.write_text.assert_not_called()

    def test_final_audit_detects_hue_clipping_outside_original_masks(self):
        source=[bytes([100,100,100])*200]
        auto=[bytes([255,100,100])*100+bytes([150,100,100])*100]
        final=[bytes([230,100,100])*100+bytes([255,100,100])*100]
        result=metrics.audit(source,auto,final)
        self.assertEqual(result['remaining_from_auto'][0][1],0)
        self.assertEqual(result['introduced_by_node2'][0][1],100)
        self.assertEqual(result['after'][0][1],100)
        self.assertTrue(result['unresolved'])

    def test_residual_warning_keeps_existing_ten_percent_rule(self):
        source=[bytes([100,100,100])*100]
        auto=[bytes([255,100,100])*100]
        final=[bytes([255,100,100])*15+bytes([230,100,100])*85]
        result=metrics.audit(source,auto,final)
        self.assertEqual(result['threshold'],24)
        self.assertEqual(result['unresolved'][0]['after'],15)

    def test_final_audit_distinguishes_source_clipping(self):
        source=[bytes([0,100,255])*100]
        result=metrics.audit(source,source,source)
        self.assertEqual(result['source_boundary_channel_samples'],200)
        self.assertEqual(result['after'],[[0,0],[0,0],[0,0]])
        self.assertFalse(result['unresolved'])

    def test_quality_protects_black_even_when_clipping_is_reduced(self):
        before=[bytes([0,0,0])*80+bytes([100,100,100])*80]
        after=[bytes([9,9,9])*80+bytes([110,100,100])*80]
        quality=metrics.quality(before,after,before)
        self.assertEqual(quality['black_mean_lift'],[9,9,9])
        self.assertEqual(metrics.quality_failures(quality,24),[0,1,2])
        self.assertEqual(quality['midtone_mean_absolute_delta'],[10,0,0])

    def test_quality_rejects_midtone_damage_and_size_mismatch(self):
        before=[bytes([100,100,100])*80];after=[bytes([79,100,100])*80]
        self.assertEqual(metrics.quality_failures(metrics.quality(before,after,before),24),[0])
        with self.assertRaisesRegex(RuntimeError,'크기'):
            metrics.quality(before,after,[b'x'])

    def test_hue_fit_can_use_safe_opposite_direction_after_invalid_probe(self):
        baseline=dict(angle_degrees=130,error_degrees=-7)
        def evaluate(ui):
            if ui>50:return None
            return dict(angle_degrees=130+(ui-50)*7,error_degrees=-(7+(ui-50)*7))
        ui,after,attempts=skin.fit_hue(evaluate,baseline)
        self.assertEqual(ui,49)
        self.assertEqual(after['error_degrees'],0)
        self.assertIsNone(attempts[0]['measurement'])

    def test_recovery_restores_best_safe_candidate_after_quality_rejection(self):
        clip=Mock();clip.GetDuration.return_value=12
        src=[bytes([120,100,100])*60+bytes([100,100,100])*60]*3
        auto=[bytes([255,100,100])*60+bytes([100,100,100])*60]*3
        safe=[bytes([255,100,100])*20+bytes([250,100,100])*40+bytes([99,100,100])*60]*3
        unsafe=[bytes([200,100,100])*60+bytes([50,100,100])*60]*3
        with patch('resolve_cut_tool.native_grade.render_samples',side_effect=[auto,src,safe,unsafe,safe]):
            result=recover_tones(clip)
        self.assertEqual(result['guard_limited_channels'],['R'])
        self.assertEqual(result['after'][0][1],60)
        self.assertEqual(clip.SetCDL.call_args[0][0]['Slope'],'0.99500000 1.00000000 1.00000000')

    def test_highlight_search_can_exceed_old_limit_without_midtone_damage(self):
        clip=Mock();clip.GetDuration.return_value=12;enabled={1:True,2:True}
        values={'Slope':'1 1 1','Offset':'0 0 0'}
        clip.GetNodeGraph.return_value.SetNodeEnabled.side_effect=lambda i,state:enabled.update({i:state}) or True
        clip.SetCDL.side_effect=lambda data:values.update(data) or True
        clip.GetCDL.side_effect=lambda _:dict(values)
        source=bytes([120,100,100])*60+bytes([40,100,100])*60
        def render(_,frames):
            if not enabled[1]:return [source]*len(frames)
            slope=float(values['Slope'].split()[0]) if enabled[2] else 1.
            offset=float(values['Offset'].split()[0]) if enabled[2] else 0.
            image=bytes(v for i in range(120) for v in
                        (max(0,min(255,round((360 if i<60 else 40)*slope+255*offset))),100,100))
            return [image]*len(frames)
        with patch('resolve_cut_tool.native_grade.render_samples',side_effect=render):result=recover_tones(clip)
        self.assertLess(result['slope'][0],.84)
        self.assertGreaterEqual(result['slope'][0],.60)
        self.assertEqual(result['after'][0][1],0)
        self.assertEqual(result['guard_limited_channels'],[])

    def test_no_face_keeps_existing_grade_untouched(self):
        clip=Mock();clip.GetDuration.return_value=12
        with patch('resolve_cut_tool.native_grade.render_skin_samples',return_value=[b'png']*3), \
             patch('resolve_cut_tool.native_grade.skin.detect_faces',return_value=[[],[],[]]), \
             patch('resolve_cut_tool.native_grade.png_rgb',return_value=bytes([80,80,80])*80*80), \
             patch('resolve_cut_tool.native_grade.skin.dimensions',return_value=(80,80)):
            result=align_skin_hue(clip,'original',Mock())
        self.assertEqual(result['reason'],'no_reliable_skin')
        self.assertEqual(result['hue_ui'],50)
        clip.GetNodeGraph.assert_not_called();clip.SetCDL.assert_not_called()

    @staticmethod
    def body_frame(color=(180,120,95)):
        rgb=bytearray(bytes([25,40,60])*100*100)
        for y in range(25,65):
            for x in range(35,55):
                offset=(y*100+x)*3;shade=(y-25)//3
                rgb[offset:offset+3]=bytes(v+shade for v in color)
        return bytes(rgb)

    def test_body_region_fallback_without_face_and_fixed_pixel_offsets(self):
        image=self.body_frame();masks,measured,evidence=skin.body_skin_masks([image]*5,[(100,100)]*5)
        self.assertTrue(evidence['accepted']);self.assertFalse(evidence['anatomical_detection'])
        self.assertEqual(evidence['valid_frames'],5);self.assertIsNotNone(measured)
        self.assertGreater(len(masks[0]),100)
        self.assertTrue(all(35<=i//3%100<55 and 25<=i//300<65 for i in masks[0]))

    def test_body_fallback_rejects_blank_flat_background_and_temporal_disagreement(self):
        for image in (bytes([180,120,95])*100*100,bytes([25,40,60])*100*100):
            self.assertFalse(skin.body_skin_masks([image]*5,[(100,100)]*5)[2]['accepted'])
        image=self.body_frame();blank=bytes([25,40,60])*100*100
        self.assertFalse(skin.body_skin_masks([image,image,blank,blank,blank],[(100,100)]*5)[2]['accepted'])
        with self.assertRaises(ValueError):skin.body_skin_candidates(b'bad',100,100)

    def test_face_measurement_has_priority_over_body_fallback(self):
        clip=Mock();clip.GetDuration.return_value=24
        with patch('resolve_cut_tool.native_grade.render_skin_samples',return_value=[b'png']*5), \
             patch('resolve_cut_tool.native_grade.skin.detect_faces',return_value=[[[.1,.1,.8,.8]]]*5), \
             patch('resolve_cut_tool.native_grade.png_rgb',return_value=bytes([180,120,95])*80*80), \
             patch('resolve_cut_tool.native_grade.skin.dimensions',return_value=(80,80)), \
             patch('resolve_cut_tool.native_grade.skin.measure',return_value=dict(angle_degrees=123,error_degrees=0)), \
             patch('resolve_cut_tool.native_grade.skin.body_skin_masks') as fallback:
            result=align_skin_hue(clip,'original',Mock())
        fallback.assert_not_called();self.assertEqual(result['measurement_method'],'face')

    def test_body_hue_rejects_combined_change_even_when_local_delta_is_safe(self):
        clip=Mock();clip.GetDuration.return_value=24
        clip.GetCDL.return_value=dict(Slope='1 1 1',Offset='0 0 0',Power='1 1 1',Saturation='1')
        baseline=dict(angle_degrees=133,error_degrees=-10)
        original=bytes([100,100,100])*80*80
        local=bytes([115,115,115])*80*80;candidate=bytes([130,130,130])*80*80
        def fit(evaluate,before):
            self.assertIsNone(evaluate(51))
            return 50,before,[]
        with patch('resolve_cut_tool.native_grade.render_skin_samples',return_value=[b'png']*5), \
             patch('resolve_cut_tool.native_grade.skin.detect_faces',return_value=[[]]*5), \
             patch('resolve_cut_tool.native_grade.png_rgb',side_effect=[local]*5+[candidate]*40), \
             patch('resolve_cut_tool.native_grade.skin.dimensions',return_value=(80,80)), \
             patch('resolve_cut_tool.native_grade.skin.measure',return_value=None), \
             patch('resolve_cut_tool.native_grade.skin.body_skin_masks',return_value=([[]]*5,baseline,{})), \
             patch('resolve_cut_tool.native_grade.reference_samples',return_value=([original]*5,[original]*5)), \
             patch('resolve_cut_tool.native_grade.render_samples',return_value=[candidate]*5), \
             patch('resolve_cut_tool.native_grade.drx.with_node_hue',return_value='trial'), \
             patch('resolve_cut_tool.native_grade.skin.fit_hue',side_effect=fit):
            result=align_skin_hue(clip,'original',Mock())
        self.assertEqual(result['reason'],'no_safe_improvement')
        self.assertEqual(result['hue_ui'],50)

    def test_profile_fallback_accepts_flat_curved_skin_fill_not_flat_rectangle(self):
        def image(curved):
            rgb=bytearray(bytes([30,40,60])*100*100)
            for y in range(30,70):
                for x in range(40,60):
                    if curved and ((x-50)/10)**2+((y-50)/20)**2>1:continue
                    i=(y*100+x)*3;rgb[i:i+3]=bytes([180,120,95])
            return bytes(rgb)
        flat=image(True)
        self.assertFalse(skin.body_skin_masks([flat]*5,[(100,100)]*5)[2]['accepted'])
        masks,measured,evidence=skin.profile_skin_masks([flat]*5,[(100,100)]*5)
        self.assertTrue(evidence['accepted']);self.assertIsNotNone(measured)
        self.assertTrue(all(frame['flat_regions'] for frame in evidence['frames']))
        rectangle=image(False)
        self.assertFalse(skin.profile_skin_masks([rectangle]*5,[(100,100)]*5)[2]['accepted'])

    def test_profile_rejects_inconsistent_frames_and_warm_frame(self):
        warm=bytes([180,120,95])*100*100
        blank=bytes([30,40,60])*100*100
        self.assertFalse(skin.profile_skin_masks([warm]*5,[(100,100)]*5)[2]['accepted'])
        candidate=self.body_frame()
        self.assertFalse(skin.profile_skin_masks([candidate,candidate,blank,blank,blank],[(100,100)]*5)[2]['accepted'])

    def test_successful_body_measurement_does_not_use_profile_fallback(self):
        clip=Mock();clip.GetDuration.return_value=24
        with patch('resolve_cut_tool.native_grade.render_skin_samples',return_value=[b'png']*5), \
             patch('resolve_cut_tool.native_grade.skin.detect_faces',return_value=[[]]*5), \
             patch('resolve_cut_tool.native_grade.png_rgb',return_value=bytes([80,80,80])*80*80), \
             patch('resolve_cut_tool.native_grade.skin.dimensions',return_value=(80,80)), \
             patch('resolve_cut_tool.native_grade.skin.measure',return_value=None), \
             patch('resolve_cut_tool.native_grade.skin.body_skin_masks',return_value=([[]]*5,dict(angle_degrees=123,error_degrees=0),{})), \
             patch('resolve_cut_tool.native_grade.skin.profile_skin_masks') as profile:
            result=align_skin_hue(clip,'original',Mock())
        profile.assert_not_called();self.assertEqual(result['measurement_method'],'body_skin_color_fallback')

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
        self.assertEqual(result['slope'][0],.995)
        self.assertEqual(clip.SetCDL.call_args[0][0]['NodeIndex'],'2')


if __name__=='__main__':unittest.main()
