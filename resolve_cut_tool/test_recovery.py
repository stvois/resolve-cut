import unittest
from .native_grade import clipping_masks,clipping_counts,recover_tones
from unittest.mock import Mock,patch


class RecoveryTests(unittest.TestCase):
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
