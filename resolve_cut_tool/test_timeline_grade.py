import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import Mock,patch

from . import timeline_grade as finish
from . import session


class TimelineGradeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        setting=patch.dict(os.environ,{'RESOLVE_CUT_CONFIG':str(self.root/'settings.json')})
        setting.start();self.addCleanup(setting.stop)
        self.neutral=(Path(__file__).with_name('templates')/'neutral_two_serial.drx').read_text(encoding='utf-8')
        body=re.search(r'<pClipFullVer>[\s\S]*?<Body>([0-9a-fA-F]+)</Body>',self.neutral)[1]
        # Synthetic DRX only. No user DRX/grade/thumbnail is checked into Git.
        self.user=self.root/'finishing.drx'
        source=re.sub(r'<pTrackVer>[\s\S]*?</pTrackVer>','',self.neutral)
        source=source.replace('</Gallery::GyStill>','<pTrackVer><Body>'+body+'</Body></pTrackVer></Gallery::GyStill>')
        self.user.write_text(source,encoding='utf-8')

    def setup_bundle(self):
        finish.configure(self.user)
        folder=self.root/'bundle';folder.mkdir()
        return folder,finish.snapshot(folder)

    def api(self):
        resolve=Mock();project=resolve.GetProjectManager.return_value.GetCurrentProject.return_value
        project.GetUniqueId.return_value='new-project'
        timeline=project.GetCurrentTimeline.return_value;timeline.GetUniqueId.return_value='new-timeline'
        old=Mock();graph=Mock();timeline.GetNodeGraph.side_effect=[old,graph]
        old.ApplyGradeFromDRX.return_value=True
        graph.GetNumNodes.return_value=2;graph.SetNodeEnabled.return_value=True;graph.GetNodeEnabled.return_value=False
        clips=[Mock(),Mock()]
        for clip in clips:clip.GetNodeGraph.return_value.GetNumNodes.return_value=9
        return resolve,project,timeline,old,graph,clips

    def test_private_profile_preserves_user_settings_and_does_not_modify_original(self):
        session.save(dict(schema=1,libraries=['keep'],custom='preserve'))
        original=self.user.read_bytes()
        state=finish.configure(self.user)
        self.assertTrue(state['enabled']);self.assertEqual(state['profile']['node_count'],2)
        self.assertEqual(session.load()['custom'],'preserve');self.assertEqual(self.user.read_bytes(),original)
        self.assertIn('<pTrackVer>',Path(state['profile']['file']).read_text())
        file=Path(state['profile']['file']);finish.configure()
        self.assertFalse(finish.status()['enabled']);self.assertTrue(file.is_file())

    def test_clip_only_drx_is_rejected_before_changing_configuration(self):
        self.user.write_text(re.sub(r'<pTrackVer>[\s\S]*?</pTrackVer>','',self.neutral))
        with self.assertRaisesRegex(ValueError,'pTrackVer'):finish.configure(self.user)
        self.assertIsNone(finish.configured())

    def test_extracts_track_graph_instead_of_clip_graph_and_private_preview_metadata(self):
        source=self.user.read_text()
        fixture=(Path(__file__).with_name('fixtures')/'native_cleanup_nine.drx').read_text(encoding='utf-8')
        body=re.search(r'<pClipFullVer>[\s\S]*?<Body>([0-9a-fA-F]+)</Body>',fixture)[1]
        source=re.sub(r'(<pTrackVer><Body>)[0-9a-fA-F]+(</Body>)',lambda m:m[1]+body+m[2],source)
        source=source.replace('</GalleryPath>','PRIVATE_ONLY</GalleryPath>')
        result,summary=finish.extract_timeline(source,self.neutral)
        self.assertEqual(summary['node_count'],9)
        codec=finish.codec()
        self.assertEqual(len(codec.nodes(codec.load(result))),2)
        self.assertNotIn('PRIVATE_ONLY',result)
        self.assertIn('<pTrackVer>',result)

    def test_snapshot_stays_fixed_when_global_profile_is_cleared(self):
        folder,spec=self.setup_bundle();before=(folder/spec['file']).read_bytes()
        finish.configure();self.assertEqual((folder/spec['file']).read_bytes(),before)
        self.assertFalse(spec['default_node_enabled']);self.assertEqual(spec['file'],'timeline_finish.drx')

    def test_tampered_profile_and_bundle_never_apply(self):
        folder,spec=self.setup_bundle();config=finish.configured();Path(config['file']).write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError,'변경'):finish.validate_config()
        (folder/spec['file']).write_bytes(b'tampered')
        api=self.api()
        with self.assertRaisesRegex(ValueError,'SHA-256'):finish.apply_disabled(*api[:3],api[-1],folder,spec)
        api[2].GetNodeGraph.assert_not_called()

    def test_api_applies_to_timeline_only_and_disables_each_node(self):
        folder,spec=self.setup_bundle();r,p,t,old,graph,clips=self.api()
        report=finish.apply_disabled(r,p,t,clips,folder,spec)
        old.ApplyGradeFromDRX.assert_called_once_with(str(folder/spec['file']),0)
        self.assertEqual(graph.SetNodeEnabled.call_args_list,[unittest.mock.call(1,False),unittest.mock.call(2,False)])
        self.assertEqual(report['enabled'],[False,False]);self.assertTrue(report['clip_node_counts_unchanged'])
        self.assertFalse(report['drt_reimport_verified'])
        for clip in clips:clip.GetNodeGraph.return_value.ApplyGradeFromDRX.assert_not_called()

    def test_changed_target_and_failed_readback_never_claim_success(self):
        folder,spec=self.setup_bundle();r,p,t,old,graph,clips=self.api()
        r.GetProjectManager.return_value.GetCurrentProject.return_value=None
        with self.assertRaisesRegex(RuntimeError,'대상'):finish.apply_disabled(r,p,t,clips,folder,spec)
        old.ApplyGradeFromDRX.assert_not_called()
        r,p,t,old,graph,clips=self.api();graph.GetNodeEnabled.return_value=True
        with self.assertRaisesRegex(RuntimeError,'읽기 검증'):finish.apply_disabled(r,p,t,clips,folder,spec)

    def test_unconfigured_old_bundle_is_a_no_op(self):
        r,p,t,old,graph,clips=self.api()
        self.assertEqual(finish.apply_disabled(r,p,t,clips,self.root,None)['status'],'not_configured')
        r.GetProjectManager.assert_not_called();t.GetNodeGraph.assert_not_called()

    def test_bundle_path_cannot_escape_folder(self):
        folder,spec=self.setup_bundle();api=self.api()
        with self.assertRaisesRegex(ValueError,'형식'):
            finish.apply_disabled(*api[:3],api[-1],folder,dict(spec,file='../foreign.drx'))
        api[2].GetNodeGraph.assert_not_called()


if __name__=='__main__':unittest.main()
