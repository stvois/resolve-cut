from .test_review_requests import submit
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from . import scene_ids as ids, session, team_sync
from .web_catalog import Store, scan, approve


class SceneIdsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.library=self.root/'library';self.library.mkdir()
        self.store=Store(self.root/'state');self.key=self.store.add_project('Test',str(self.library),0)['id']

    def video(self,name):
        path=self.library/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'fixture');return path

    def row(self,number,store=None,key=None):
        return next(r for r in scan(store or self.store,key or self.key)['scenes'] if r['number']==number)

    def test_canonical_ids_and_sort(self):
        for alias in ['S#083A','83a','s083a']:self.assertEqual(ids.parse(alias),'83a')
        self.assertEqual(ids.parse('s096_01'),'96_1')
        for alias in ['S#021','21씬','씬 21',21]:self.assertIs(type(ids.parse(alias)),int)
        for invalid in ['../83a','96__1','96/1',True,'9'*100]:self.assertIsNone(ids.parse(invalid))
        self.assertEqual(sorted(['96_10','83a',96,'96_2',83],key=ids.sort_key),[83,'83a',96,'96_2','96_10'])
        self.assertIsNone(ids.folder('2d'))

    def test_catalog_variants_formats_and_fin_identity(self):
        for name in ['S#83a/S83a_2D_2k.mov','S#83a/S83a_2D_2k.mp4','s96/S96_2D_2K.mov',
                     's96_1/S96_1_2D_2K.mp4','s96_1/fin/S96_1_2D_4K.mov',
                     's96_1/fin/S96_2D_4K.mov','s96_1/S96_1_2D_2K_draft.mov']:
            self.video(name)
        (self.library/'S#83b').mkdir()
        self.assertEqual(len(self.row('83a')['sources']),2)
        self.assertEqual(self.row('83b')['status'],'missing')
        self.assertEqual(self.row(96)['status'],'ready')
        self.assertEqual(len(self.row('96_1')['sources']),1)
        self.assertEqual(len(self.row('96_1')['finals']),1)
        self.assertEqual(self.row('96_1')['status'],'complete')

    def test_existing_numeric_approval_and_variant_do_not_collide(self):
        for id in ['96','96_1']:
            self.video(f's{id}/S{id}_2D_2K.mov');self.video(f's{id}/fin/S{id}_2D_4K.mov')
        for id in [96,'96_1']:
            row=submit(self.store,self.key,id);approve(self.store,self.key,id,row['finals'][0]['id'],row['revision'],True)
        approve(self.store,self.key,'s96_1',None,self.row('96_1')['revision'],False)
        self.assertTrue(self.row(96)['approved']);self.assertFalse(self.row('96_1')['approved'])
        rows=self.store.query('SELECT scene,typeof(scene) AS kind FROM approvals ORDER BY rowid')
        self.assertEqual([(r['scene'],r['kind']) for r in rows],[(96,'integer'),('96_1','text')])

    def test_shared_confirmation_is_separate(self):
        for id in ['83','83a']:
            self.video(f's{id}/S{id}_2D_2K.mov');self.video(f's{id}/fin/S{id}_2D_4K.mov')
        peer=Store(self.root/'peer');key=peer.add_project('Peer',str(self.library),0)['id']
        team_sync.configure(self.store,self.key,True,'A');team_sync.configure(peer,key,True,'B')
        row=submit(self.store,self.key,'83a');approve(self.store,self.key,'83a',row['finals'][0]['id'],row['revision'],True,expected_version=0)
        self.assertTrue(self.row('83a',peer,key)['approved']);self.assertFalse(self.row(83,peer,key)['approved'])
        row=self.row('83a',peer,key);approve(peer,key,'83a',None,row['revision'],False,expected_version=row['confirmation_version'])
        self.assertFalse(self.row('83a')['approved'])

    def test_cli_variant_root_inference_and_source_resolution(self):
        source=self.video('S#83a/mov/2d/S83a_2D_2K.mov')
        self.video('S#83a/mov/2d/fin/S83a_2D_4K.mov')
        with patch.dict(os.environ,RESOLVE_CUT_CONFIG=str(self.root/'settings.json')):
            session.remember_source(source)
            self.assertEqual(Path(session.load()['active_root']),self.library)
            self.assertEqual(session.resolve_scene('S#083A'),source)
            other=self.video('s96_1/S96_1_2D_2K.mp4')
            self.assertEqual(session.resolve_scene('s96_1'),other)
            self.video('s96_1/S96_1_2D_2K.mov')
            with self.assertRaises(ValueError):session.resolve_scene('96_1')

    def test_job_identity_and_missing_source_history(self):
        source=self.video('s96_1/S96_1_2D_2K.mov')
        job=self.store.enqueue(self.key,'96_1',source,'codex',1)
        with self.assertRaises(ValueError):self.store.enqueue(self.key,'S096_01',source,'codex',1)
        self.store.update_job(job['id'],'failed',error='fixture')
        source.unlink();source.parent.rmdir()
        self.assertEqual(self.row('96_1')['status'],'missing')
        self.assertEqual(self.store.job(job['id'])['scene'],'96_1')
