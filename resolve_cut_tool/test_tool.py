import json
import tempfile
import shutil
import unittest
from pathlib import Path
from unittest.mock import Mock
import xml.etree.ElementTree as ET
import numpy as np

from .core import correction, export, program, run, probe, detect, analyze
from .resolve_bridge import apply
from .cut_detection import scan_frames


class PipelineTests(unittest.TestCase):
    def test_auto_detects_dark_cut_inside_fixed_viewfinder_border(self):
        first=np.zeros((48,96,3),dtype=np.uint8)
        second=first.copy()
        first[8:40,28:68]=[55,30,65]
        second[8:40,28:68]=[25,65,45]
        ranges,report=scan_frames(iter([first]*24+[second]*24),24)
        self.assertEqual(ranges,[(0,24),(24,48)])
        self.assertTrue(report['automatic']);self.assertEqual(len(report['accepted']),1)

    def test_short_black_and_white_flashes_do_not_split_a_shot(self):
        rng=np.random.default_rng(17)
        first=rng.integers(35,200,(48,96,3),dtype=np.uint8)
        second=np.roll(first,20,axis=1)
        frames=[first]*20+[np.zeros_like(first)]*3+[first]*20
        frames += [np.full_like(first,255)]*2+[first]*20+[second]*24
        ranges,report=scan_frames(iter(frames),24)
        self.assertEqual(ranges,[(0,65),(65,89)])
        self.assertEqual([(f['start'],f['end']) for f in report['suppressed_flashes']],[(20,23),(43,45)])

    def test_flash_validation_preserves_a_real_change_across_black(self):
        rng=np.random.default_rng(2)
        first=rng.integers(25,210,(48,96,3),dtype=np.uint8)
        second=rng.integers(25,210,(48,96,3),dtype=np.uint8)
        ranges,report=scan_frames(iter([first]*24+[np.zeros_like(first)]+[second]*30),24)
        self.assertEqual(len(ranges),2)
        self.assertIn(ranges[1][0],(24,25))
        self.assertEqual(report['suppressed_flashes'],[])

    def test_continuous_fast_motion_is_not_a_cut(self):
        base=np.random.default_rng(8).integers(20,220,(48,96,3),dtype=np.uint8)
        frames=[np.roll(base,3*n,axis=1) for n in range(80)]
        ranges,report=scan_frames(iter(frames),24)
        self.assertEqual(ranges,[(0,80)])
        self.assertGreater(report['rejected_motion_frames'],0)

    def test_default_output_follows_each_source_and_explicit_destination_wins(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);first=root/'one'/'clip.mp4';second=root/'two'/'clip.mp4'
            first.parent.mkdir();second.parent.mkdir()
            run([program('ffmpeg'),'-v','error','-f','lavfi','-i','color=black:s=160x90:r=24:d=1',
                 '-c:v','libx264',str(first)])
            shutil.copy2(first,second)
            default=export(first,log=lambda _:None,processing_level=3)
            blank=export(second,'  ',log=lambda _:None,processing_level=3)
            explicit=export(first,root/'chosen',log=lambda _:None,processing_level=3)
            for bundle,parent in ((default,first.parent/'drt'),(blank,second.parent/'drt'),(explicit,root/'chosen')):
                self.assertEqual(bundle.parent,parent)
                self.assertTrue((bundle/'timeline.xml').is_file())
                self.assertEqual(len(json.loads((bundle/'analysis.json').read_text(encoding='utf-8'))['shots']),1)
                # The copied console bridge loads siblings from disk; a frozen
                # import alone would miss an omitted color_metrics.py asset.
                import runpy
                namespace=runpy.run_path(str(bundle/'native_grade.py'))
                self.assertEqual(Path(namespace['metrics'].__file__),bundle/'color_metrics.py')
                self.assertEqual(Path(namespace['processing'].__file__),bundle/'processing.py')
                self.assertEqual(json.loads((bundle/'analysis.json').read_text(encoding='utf-8'))['processing_level'],3)

    def test_resolve_png_decoder_matches_independent_encoder(self):
        import io
        import numpy as np
        from PIL import Image
        from .native_grade import png_rgb
        pixels=np.arange(32*24*3,dtype=np.uint8).reshape(24,32,3)
        for image in (Image.fromarray(pixels), Image.fromarray(pixels).convert('RGBA')):
            buffer=io.BytesIO();image.save(buffer,format='PNG')
            self.assertEqual(png_rgb(buffer.getvalue()),pixels.tobytes())

    def test_many_shots_do_not_overflow_ffmpeg_expression_parser(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'many_shots.mp4'
            run([program('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i',
                 'testsrc2=s=160x90:r=24:d=8', '-c:v', 'libx264', str(source)])
            ranges = [(i, i+3) for i in range(0, 192, 3)]
            self.assertEqual(len(analyze(source, ranges)), 64)

    def test_black_white_hard_cut_audio_and_xml(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / '한글 & test.mp4'
            run([program('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i', 'color=black:s=320x180:r=24:d=1',
                 '-f', 'lavfi', '-i', 'color=white:s=320x180:r=24:d=1', '-f', 'lavfi', '-i',
                 'anullsrc=r=48000:cl=stereo', '-filter_complex', '[0:v][1:v]concat=n=2:v=1:a=0[v]',
                 '-map', '[v]', '-map', '2:a', '-t', '2', '-c:v', 'libx264', '-c:a', 'aac', str(source)])
            bundle = export(source, root / 'out', log=lambda _: None, grade_mode='cdl',processing_level=3)
            data = json.loads((bundle / 'analysis.json').read_text(encoding='utf-8'))
            self.assertEqual([(s['start'], s['end']) for s in data['shots']], [(0, 24), (24, 48)])
            xml = ET.parse(bundle / 'timeline.xml')
            self.assertEqual(len(xml.findall('.//video/track/clipitem')), 2)
            self.assertEqual(len(xml.findall('.//audio/track/clipitem')), 4)
            self.assertIn('%26', xml.find('.//pathurl').text)
            # Exercise bridge call sequence and verify per-shot node mapping with a mock API.
            resolve = Mock(); project = resolve.GetProjectManager.return_value.GetCurrentProject.return_value
            project.GetName.return_value='Test'; project.GetUniqueId.return_value='test-project'
            project.GetTimelineCount.return_value = 1
            project.GetTimelineByIndex.return_value.GetName.return_value = data['timeline_name']
            timeline = project.GetMediaPool.return_value.ImportTimelineFromFile.return_value
            timeline.GetName.return_value = 'test'; timeline.GetStartFrame.return_value = 0
            def export_timeline(path, *_):
                Path(path).write_bytes(b'DRT export test stub')
                return True
            timeline.Export.side_effect=export_timeline
            clips = [Mock(), Mock()]
            for i, clip in enumerate(clips):
                clip.GetStart.return_value = 24*i; clip.GetDuration.return_value = 24
                clip.GetNodeGraph.return_value.GetNumNodes.return_value = 2
                stored = {}
                def set_cdl(values, stored=stored):
                    stored[int(values['NodeIndex'])] = values.copy()
                    return True
                clip.SetCDL.side_effect = set_cdl
                clip.GetCDL.side_effect = lambda node, stored=stored: stored[node]
            timeline.GetItemListInTrack.return_value = clips
            template = root / 'two.drx'; template.write_text('mock template')
            report = apply(resolve, bundle, template, use_current_project=True)
            self.assertEqual(report['status'], 'complete')
            self.assertTrue(Path(report['timeline_drt']).is_file())
            self.assertEqual(project.GetMediaPool.return_value.ImportTimelineFromFile.call_args.args[1]['timelineName'], data['timeline_name']+'_2')
            for clip in clips:
                self.assertEqual([c.args[0]['NodeIndex'] for c in clip.SetCDL.call_args_list], ['1', '2'])
            clips[0].SetCDL.side_effect = lambda _: False
            with self.assertRaisesRegex(RuntimeError, 'CDL'):
                apply(resolve, bundle, template, use_current_project=True)
            self.assertEqual(json.loads((bundle / 'resolve_result.json').read_text(encoding='utf-8'))['status'], 'failed')

    def test_neutral_and_insufficient_evidence(self):
        import numpy as np
        gray = correction(np.full((100, 3), 128))
        self.assertTrue(np.allclose(gray['white_balance']['slope'], [1, 1, 1]))
        red = correction(np.tile([220, 20, 10], (100, 1)))
        self.assertTrue(red['warning'])
        self.assertEqual(red['white_balance']['slope'], [1, 1, 1])
        warm = correction(np.tile([140, 130, 120], (100, 1)))
        self.assertLess(warm['white_balance']['slope'][0], 1)
        self.assertGreater(warm['white_balance']['slope'][2], 1)

    def test_fractional_fps_nonzero_pts_and_short_tail(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'fractional.mov'
            run([program('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i',
                 'color=black:s=160x90:r=30000/1001:d=1.001', '-f', 'lavfi', '-i',
                 'color=white:s=160x90:r=30000/1001:d=1.001', '-filter_complex',
                 '[0:v][1:v]concat=n=2:v=1:a=0,setpts=PTS+3/TB[v]', '-map', '[v]',
                 '-fps_mode', 'passthrough', '-c:v', 'libx264', str(source)])
            meta = probe(source)
            self.assertEqual(meta['fps'], '30000/1001')
            self.assertEqual(meta['frames'], 60)
            self.assertEqual(detect(source, meta), [(0, 30), (30, 60)])
            self.assertEqual(detect(source, meta,threshold=.32), [(0,30),(30,60)])
            self.assertEqual(detect(source, meta, minimum=31), [(0, 60)])

    def test_vfr_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'vfr.mp4'
            run([program('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i',
                 'testsrc2=s=160x90:r=24:d=2', '-vf', "select='if(lt(n,24),1,not(mod(n,2)))'",
                 '-fps_mode', 'vfr', '-c:v', 'libx264', str(source)])
            with self.assertRaisesRegex(ValueError, 'VFR'):
                probe(source)


if __name__ == '__main__':
    unittest.main()
