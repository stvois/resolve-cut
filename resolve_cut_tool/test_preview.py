from .test_review_requests import submit
import hashlib
import json
import os
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import Mock,patch
from . import preview,flow
from .core import program
from .web_catalog import Store,scan,approve


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.library=self.root/'library';self.library.mkdir()
        self.store=Store(self.root/'data');preview.init(self.store)
        self.key=self.store.add_project('Preview',str(self.library))['id']

    def file(self,name,data=b'fixture'):
        path=self.library/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data);return path

    def ffmpeg(self,*args):
        result=subprocess.run([program('ffmpeg'),'-v','error','-y',*map(str,args)],capture_output=True,timeout=90,creationflags=preview.HIDDEN)
        self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))

    def gradient(self):
        path=self.library/'S#1/fin/Gradient.mov';path.parent.mkdir(parents=True)
        self.ffmpeg('-f','lavfi','-i','nullsrc=s=1024x64:r=12:d=0.5,format=yuv420p10le,geq=lum=X/W*876+64:cb=512:cr=512,setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709',
                    '-f','lavfi','-i','sine=frequency=1000:sample_rate=48000:duration=0.5','-c:v','prores_ks','-profile:v','3',
                    '-pix_fmt','yuv422p10le','-color_range','tv','-colorspace','bt709','-color_trc','bt709','-color_primaries','bt709','-c:a','pcm_s16le',path)
        return path

    def test_fin_only_preview_inventory_natural_scene_order_and_approval(self):
        for number in ('83','83a','96_1'):
            self.file(f'S#{number}/S{number}_2D_2K.mov');self.file(f'S#{number}/fin/S{number}_2D_4K.mov')
            self.file(f'S#{number}/fin/S{number}_2D_4K.mp4');self.file(f'S#{number}/fin/S{number}_2D_4K_preview.mp4')
        self.file('S#83a/fin/.resolve-cut-temp.part.mp4')
        catalog=scan(self.store,self.key);row=next(r for r in catalog['scenes'] if r['number']=='83a')
        self.assertEqual(len(row['fin_movies']),1);self.assertEqual(len(row['fin_mp4s']),2);self.assertEqual(len(row['preview_videos']),1)
        submit(self.store,self.key,'83a')
        approve(self.store,self.key,'83a',row['finals'][0]['id'],row['revision'],True)
        self.file('S#83a/fin/S83a_2D_4K_preview_2.mp4')
        after=next(r for r in scan(self.store,self.key)['scenes'] if r['number']=='83a')
        self.assertTrue(after['approved']);self.assertEqual(after['revision'],row['revision'])
        self.assertEqual([r['scene'] for r in flow.manifest(scan(self.store,self.key))['items']],[83,'83a','96_1'])

    def test_two_codecs_audio_color_duration_and_ten_bit_levels(self):
        source=self.gradient();before=hashlib.sha256(source.read_bytes()).digest()
        result=preview.convert(source,self.root/'work',mode='both')
        web=source.with_name('Gradient_preview.mp4');full=source.with_suffix('.mp4')
        a=preview.probe(web);b=preview.probe(full)
        self.assertEqual((a['video']['codec_name'],a['video']['pix_fmt']),('h264','yuv420p'))
        self.assertEqual((b['video']['codec_name'],b['video']['pix_fmt']),('hevc','yuv420p10le'))
        self.assertTrue(a['audio'] and b['audio']);self.assertAlmostEqual(b['duration'],.5,places=2)
        self.assertEqual(b['video']['color_space'],'bt709');self.assertEqual(a['video']['color_transfer'],'bt709')
        self.assertEqual(hashlib.sha256(source.read_bytes()).digest(),before)
        self.assertEqual(len(result['results']),2)
        raw=subprocess.check_output([program('ffmpeg'),'-v','error','-i',str(full),'-frames:v','1','-vf','extractplanes=y','-pix_fmt','gray10le','-f','rawvideo','-'],timeout=30,creationflags=preview.HIDDEN)
        import struct
        self.assertGreater(len(set(struct.unpack('<'+'H'*(len(raw)//2),raw))),256)

    def test_resolution_pair_does_not_upscale_preview(self):
        path=self.library/'s2/fin/S2_2D_4K.mov';path.parent.mkdir(parents=True)
        self.ffmpeg('-f','lavfi','-i','color=blue:s=3840x2160:r=6:d=0.167','-c:v','prores_ks','-profile:v','3',path)
        preview.convert(path,self.root/'work',mode='both')
        small=preview.probe(path.with_name('S2_2D_4K_preview.mp4'))['video'];full=preview.probe(path.with_suffix('.mp4'))['video']
        self.assertEqual((small['width'],small['height']),(2048,1152));self.assertEqual((full['width'],full['height']),(3840,2160))

    def test_existing_full_mp4_preserved_and_cancel_keeps_mov(self):
        source=self.gradient();existing=source.with_suffix('.mp4');existing.write_bytes(b'keep existing file')
        result=preview.encode(source,self.root/'work',dict(max_edge=0,overwrite=False))
        self.assertEqual(result['status'],'skipped_existing');self.assertEqual(existing.read_bytes(),b'keep existing file')
        cancel_states=iter((False,True))
        with self.assertRaises(InterruptedError):preview.encode(source,self.root/'work',cancel=lambda:next(cancel_states,True))
        self.assertTrue(source.is_file());self.assertFalse(list(source.parent.glob('*.part.mp4')))

    def test_hdr_full_metadata_preserved_and_web_is_sdr(self):
        path=self.library/'s3/fin/HDR.mov';path.parent.mkdir(parents=True)
        self.ffmpeg('-f','lavfi','-i','testsrc2=s=160x90:r=12:d=0.5,setparams=range=limited:color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc','-c:v','libx265','-preset','ultrafast','-pix_fmt','yuv420p10le',
                    '-color_range','tv','-colorspace','bt2020nc','-color_trc','smpte2084','-color_primaries','bt2020',
                    '-x265-params','pools=2:frame-threads=1:log-level=error:hdr10=1:master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1):max-cll=1000,400',path)
        preview.convert(path,self.root/'work',mode='both')
        web=preview.probe(path.with_name('HDR_preview.mp4'))['video'];full=preview.probe(path.with_suffix('.mp4'))['video']
        self.assertEqual(web['color_transfer'],'bt709');self.assertEqual(web['pix_fmt'],'yuv420p')
        self.assertEqual(full['color_transfer'],'smpte2084');self.assertEqual(full['pix_fmt'],'yuv420p10le')
        self.assertTrue(any(s['side_data_type']=='Mastering display metadata' for s in full.get('side_data_list',[])))

    def server(self):
        from http.server import ThreadingHTTPServer
        from .webapp import Application,make_handler
        app=Application(self.root/'http');key=app.store.add_project('HTTP',str(self.library))['id']
        self.addCleanup(app.sharing.stop)
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(app))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        def request(path,body=None,headers=None,method=None,auth=True):
            h={'X-ResolveCut-Token':app.token} if auth else {}
            h.update(headers or {})
            if body is not None:h['Content-Type']='application/json'
            req=urllib.request.Request(f'http://127.0.0.1:{server.server_port}'+path,data=json.dumps(body).encode() if body is not None else None,headers=h,method=method)
            try:
                with urllib.request.urlopen(req) as response:return response.status,response.read(),response.headers
            except urllib.error.HTTPError as exc:return exc.code,exc.read(),exc.headers
        return app,key,request

    def test_http_stream_ranges_auth_and_stale_revision(self):
        path=self.file('S#83a/fin/S83a_2D_4K_preview.mp4',b'0123456789')
        self.file('S#83a/fin/S83a_2D_4K.mp4',b'full not in flow')
        app,key,request=self.server();base=f'/api/projects/{key}'
        data=json.loads(request(base+'/flow')[1]);self.assertEqual(len(data['items']),1)
        item=data['items'][0]['videos'][0];route=base+'/preview-stream/'+item['id']+'?revision='+item['revision']
        code,body,h=request(route,headers={'Range':'bytes=2-5'});self.assertEqual((code,body),(206,b'2345'));self.assertEqual(h['Content-Range'],'bytes 2-5/10')
        self.assertEqual(request(route,headers={'Range':'bytes=-3'})[1],b'789')
        self.assertEqual(request(route,headers={'Range':'bytes=10-'})[0],416)
        self.assertEqual(request(route,auth=False)[0],403)
        self.assertEqual(request(route,method='HEAD',headers={'Range':'bytes=0-1'})[0],206)
        path.write_bytes(b'replaced file');self.assertEqual(request(route)[0],400)

    def test_queue_duplicate_cancel_recovery_and_shutdown_guard(self):
        self.file('s1/fin/source.mov')
        app,key,request=self.server();catalog=app.catalog(key,fresh=True);item=catalog['scenes'][0]['fin_movies'][0]
        body=dict(asset_id=item['id'],revision=item['revision']);route=f'/api/projects/{key}/scenes/1/preview'
        code,data,_=request(route,body);self.assertEqual(code,202);job=json.loads(data)
        self.assertEqual(request(route,body)[0],400);self.assertEqual(request('/api/shutdown',{})[0],400)
        self.assertEqual(request(f'/api/preview-jobs/{job["id"]}/cancel',{})[0],200)
        self.assertEqual(preview.jobs(app.store)[0]['phase'],'cancelled')
        self.assertEqual(request(route,body)[0],202);preview.recover(app.store)
        self.assertEqual(preview.jobs(app.store)[0]['phase'],'interrupted')

    def test_native_playlist_only_selected_previews_without_launching_ui(self):
        for number in ('96_1','83a','83'):
            self.file(f's{number}/fin/S{number}_2D_4K_preview.mp4');self.file(f's{number}/fin/S{number}_2D_4K.mp4')
        catalog=scan(self.store,self.key)
        process=Mock(Popen=Mock(return_value=Mock(pid=123)),DEVNULL=subprocess.DEVNULL,CREATE_NO_WINDOW=preview.HIDDEN)
        with patch('resolve_cut_tool.comparison_player.ensure_player'),patch('resolve_cut_tool.comparison_player.find_mpv',return_value='mpv.exe'),patch('resolve_cut_tool.comparison_player.USER_DATA_DIR',self.root/'player'),patch('resolve_cut_tool.flow.subprocess',process):
            self.assertEqual(flow.launch(catalog)['scenes'],3)
            command=process.Popen.call_args.args[0];playlist=Path(next(a.split('=',1)[1] for a in command if a.startswith('--playlist=')))
            self.assertEqual([line for line in playlist.read_text(encoding='utf-8').splitlines() if line.startswith('#EXTINF')],['#EXTINF:-1,S83','#EXTINF:-1,S83a','#EXTINF:-1,S96_1'])
            self.assertTrue(all('_preview.mp4' in line for line in playlist.read_text(encoding='utf-8').splitlines() if not line.startswith('#')))

    def test_default_preview_overwrites_with_latest_mov_only(self):
        source=self.gradient();full=source.with_suffix('.mp4');full.write_bytes(b'keep unselected full-size MP4')
        first=preview.convert(source,self.root/'work');self.assertEqual(len(first['results']),1)
        target=source.with_name('Gradient_preview.mp4');old_digest=hashlib.sha256(target.read_bytes()).hexdigest()
        self.ffmpeg('-f','lavfi','-i','color=blue:s=320x180:r=12:d=0.5','-c:v','prores_ks','-profile:v','3',source)
        second=preview.convert(source,self.root/'work')
        self.assertTrue(second['results'][0]['replaced']);self.assertNotEqual(hashlib.sha256(target.read_bytes()).hexdigest(),old_digest)
        self.assertEqual(preview.probe(target)['video']['width'],320)
        self.assertEqual(full.read_bytes(),b'keep unselected full-size MP4');self.assertFalse(target.with_name('Gradient_preview_2.mp4').exists())
        record=json.loads(target.with_suffix('.resolve-cut.json').read_text(encoding='utf-8'))
        self.assertEqual(record['source'],preview.signature(source))

    def test_full_overwrite_and_failed_validation_preserves_previous(self):
        source=self.gradient();full=source.with_suffix('.mp4');full.write_bytes(b'old MP4')
        result=preview.encode(source,self.root/'work',dict(max_edge=0))
        self.assertTrue(result['replaced']);self.assertEqual(preview.probe(full)['video']['pix_fmt'],'yuv420p10le')
        before=full.read_bytes();metadata=full.with_suffix('.resolve-cut.json').read_bytes();probe=preview.probe
        def reject_stage(path):
            if Path(path)==source:return probe(path)
            raise ValueError('synthetic validation rejection')
        with patch.object(preview,'probe',side_effect=reject_stage),self.assertRaises(ValueError):
            preview.encode(source,self.root/'work',dict(max_edge=0))
        self.assertEqual(full.read_bytes(),before);self.assertEqual(full.with_suffix('.resolve-cut.json').read_bytes(),metadata)
        self.assertFalse(list(source.parent.glob('*.part.mp4')))
