import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from . import comparison as compare
from .web_catalog import Store, scan


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / '한글 영상'
        self.root.mkdir()
        self.source = self.root / 'S12_2D_2K.mov'
        self.final = self.root / 'fin/S12_2D_4K.mp4'
        self.final.parent.mkdir()
        self.source.write_bytes(b'2K fixture')
        self.final.write_bytes(b'4K fixture')
        self.store = Store(Path(self.temp.name) / 'data')
        self.key = self.store.add_project('Synthetic', str(self.root), 12)['id']

    def body(self):
        row = scan(self.store, self.key)['scenes'][11]
        return dict(source_id=row['sources'][0]['id'], source_revision=row['sources'][0]['revision'],
                    final_id=row['finals'][0]['id'], final_revision=row['finals'][0]['revision'])

    def test_explicit_pair_rejects_missing_stale_foreign_and_empty_files(self):
        body = self.body()
        self.assertEqual(compare.selected_pair(self.store, self.key, 12, body), (self.source, self.final))
        for changed in ({}, dict(body, source_id='../outside.mov'), dict(body, final_revision='old')):
            with self.assertRaises(ValueError):
                compare.selected_pair(self.store, self.key, 12, changed)
        with self.assertRaises(ValueError):
            compare.selected_pair(self.store, self.key, 11, body)
        self.final.write_bytes(b'changed result')
        with self.assertRaises(ValueError):
            compare.selected_pair(self.store, self.key, 12, body)
        self.final.write_bytes(b'')
        with self.assertRaises(ValueError):
            compare.selected_pair(self.store, self.key, 12, self.body())

    def test_multiple_files_use_selected_pair_without_changing_approval(self):
        original = self.root/'S12_2D_2K.mp4'; original.write_bytes(b'another source')
        other = self.root/'fin/S12_2D_4K.mov'; other.write_bytes(b'another result')
        row = scan(self.store,self.key)['scenes'][11]
        a = next(a for a in row['sources'] if a['path']==str(original))
        b = next(a for a in row['finals'] if a['path']==str(other))
        body=dict(source_id=a['id'],source_revision=a['revision'],final_id=b['id'],final_revision=b['revision'])
        self.assertEqual(compare.selected_pair(self.store,self.key,12,body),(original,other))
        self.assertFalse(scan(self.store,self.key)['scenes'][11]['approved'])

    def test_source_and_final_must_share_same_fin_parent(self):
        folder=self.root/'s12/mov';folder.mkdir(parents=True)
        a=folder/self.source.name;a.write_bytes(b'source')
        b=folder/'fin'/self.final.name;b.parent.mkdir();b.write_bytes(b'result')
        # Both are valid scene assets, but crossing variant directories is refused.
        row=scan(self.store,self.key)['scenes'][11]
        original=next(x for x in row['sources'] if x['path']==str(a))
        body=self.body();body.update(source_id=original['id'],source_revision=original['revision'])
        body.update(final_id=next(x for x in row['finals'] if x['path']==str(self.final))['id'],
                    final_revision=next(x for x in row['finals'] if x['path']==str(self.final))['revision'])
        with self.assertRaises(ValueError):compare.selected_pair(self.store,self.key,12,body)

    def test_launcher_uses_argument_array_for_spaces_and_frozen_entry(self):
        with patch.object(compare.sys,'frozen',False,create=True):
            command=compare.viewer_command(self.source,self.final)
            self.assertEqual(command[1:4],['-m','resolve_cut_tool','compare'])
        with patch.object(compare.sys,'frozen',True,create=True):
            command=compare.viewer_command(self.source,self.final)
            self.assertEqual(command,[compare.sys.executable,'compare',str(self.source),str(self.final)])

    def test_headless_real_mov_mp4_probe_decode_and_cleanup(self):
        for file,size in ((self.source,'128x72'),(self.final,'256x144')):
            subprocess.run([compare.find_ffmpeg(),'-v','error','-y','-f','lavfi','-i',
                            f'testsrc2=s={size}:r=24:d=0.5','-c:v','libx264',str(file)],
                           capture_output=True,check=True,timeout=20)
        before={p:p.read_bytes() for p in (self.source,self.final)}
        with patch('tkinter.Tk',side_effect=AssertionError('No GUI in test')):
            report=compare.diagnose_preview(self.source,self.final)
        self.assertFalse(report['gui_window_created'])
        self.assertEqual(report['decoded_frames'],2)
        self.assertEqual(report['original']['width'],128)
        self.assertEqual(report['result']['width'],256)
        self.assertEqual(before,{p:p.read_bytes() for p in before})
        # No decoder can keep either file locked after the diagnostic returns.
        self.final.unlink()


if __name__=='__main__':unittest.main()
