import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from . import lut_profiles as lut,timeline_grade
from .web_catalog import Store


class LutProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.library=self.root/'library';self.library.mkdir()

    def test_default_eight_serial_nodes_and_cube_dependencies(self):
        data,info=lut.prepared(lut.ASSETS/'default_timeline.drx')
        self.assertEqual(info['node_count'],8)
        self.assertEqual(sorted(info['connections']),[(i,i+1) for i in range(1,8)])
        refs=lut.references(data)
        self.assertEqual(len(refs),2)
        self.assertIn(str(lut.CUBE).replace('/','\\'),refs)
        self.assertNotIn(b'Carrie',data)

    def test_install_creates_down_and_never_overwrites(self):
        target=self.root/'resolve-luts'
        self.assertEqual(lut.install(target)['status'],'installed')
        self.assertEqual((target/lut.CUBE).read_bytes(),(lut.ASSETS/lut.CUBE).read_bytes())
        (target/lut.CUBE).write_bytes(b'keep existing user file')
        self.assertEqual(lut.install(target)['status'],'existing')
        self.assertEqual((target/lut.CUBE).read_bytes(),b'keep existing user file')

    def test_catalog_filters_invalid_and_escaping_profiles(self):
        folder=self.library/'lut';folder.mkdir()
        data=(lut.ASSETS/'default_timeline.drx').read_bytes()
        (folder/'look.DRX').write_bytes(data);(folder/'invalid.drx').write_text('<xml/>')
        (folder/'other.cube').write_text('not drx')
        items=lut.catalog(self.library)
        self.assertEqual([o['label'] for o in items['options']],['기본 LUT','look.DRX'])
        self.assertEqual([o['name'] for o in items['rejected']],['invalid.drx'])
        chosen=items['options'][1]
        selected,info=lut.select(self.library,chosen['id'],chosen['revision'])
        self.assertEqual(info['node_count'],8)
        with self.assertRaises(ValueError):lut.select(self.library,chosen['id'],'stale')
        (folder/'look.DRX').unlink()
        with self.assertRaises(ValueError):lut.select(self.library,chosen['id'])

    def test_queued_choice_is_immutable_and_legacy_config_unchanged(self):
        store=Store(self.root/'state');key=store.add_project('Test',str(self.library))['id']
        source=self.library/'S1_2D_2K.mov';source.write_bytes(b'fixture')
        folder=self.library/'lut';folder.mkdir();drx=folder/'look.drx';drx.write_bytes((lut.ASSETS/'default_timeline.drx').read_bytes())
        choice=lut.catalog(self.library)['options'][1]
        job=store.enqueue(key,1,source,'codex',1,lut=dict(id=choice['id'],revision=choice['revision']))
        info=job['details']['timeline_lut'];self.assertEqual(info['label'],'look.drx')
        drx.unlink();self.assertEqual(hashlib.sha256(Path(info['file']).read_bytes()).hexdigest(),info['sha256'])
        with patch.object(lut,'install'),patch.object(lut,'check_dependencies'):
            path=lut.validate_snapshot(info);self.assertTrue(Path(path).is_file())
        Path(info['file']).write_bytes(b'tampered')
        with self.assertRaises(ValueError):lut.validate_snapshot(info)

    def test_missing_dependencies_fail_and_snapshot_uses_explicit_profile(self):
        data,info=lut.prepared(lut.ASSETS/'default_timeline.drx')
        with self.assertRaisesRegex(ValueError,'CUBE'):lut.check_dependencies(data,self.root/'missing')
        out=self.root/'bundle';out.mkdir()
        with patch.object(timeline_grade,'validate_config',side_effect=AssertionError('old global setting read')):
            spec=timeline_grade.snapshot(out,{**info,'_data':data})
        self.assertEqual(spec['node_count'],8);self.assertFalse(spec['default_node_enabled'])
        self.assertEqual(spec['sha256'],hashlib.sha256((out/'timeline_finish.drx').read_bytes()).hexdigest())

    def test_http_menu_and_queue_default_or_selected(self):
        import threading,urllib.request
        from http.server import ThreadingHTTPServer
        from .webapp import Application,make_handler
        app=Application(self.root/'http-state');self.addCleanup(app.sharing.stop)
        key=app.store.add_project('HTTP LUT',str(self.library))['id']
        source=self.library/'S1_2D_2K.mov';source.write_bytes(b'fixture')
        folder=self.library/'lut';folder.mkdir();(folder/'Selected.drx').write_bytes((lut.ASSETS/'default_timeline.drx').read_bytes())
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(app))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        def request(path,body=None):
            data=None if body is None else json.dumps(body).encode()
            req=urllib.request.Request(f'http://127.0.0.1:{server.server_port}'+path,data=data,headers={'X-ResolveCut-Token':app.token,'Content-Type':'application/json'})
            with urllib.request.urlopen(req) as response:return json.load(response)
        catalog=request(f'/api/projects/{key}/state');self.assertEqual(len(catalog['luts']['options']),2)
        row=catalog['scenes'][0];route=f'/api/projects/{key}/scenes/1/run'
        payload=dict(engine='codex',level=1,source_id=row['sources'][0]['id'])
        with patch('resolve_cut_tool.webapp.provider_command',return_value=['fixture']):
            job=request(route,payload)
            self.assertEqual(job['details']['timeline_lut']['id'],'default')
            app.store.update_job(job['id'],'failed',error='synthetic fixture')
            selected=catalog['luts']['options'][1]
            job=request(route,{**payload,'lut_id':selected['id'],'lut_revision':selected['revision']})
            self.assertEqual(job['details']['timeline_lut']['label'],'Selected.drx')
