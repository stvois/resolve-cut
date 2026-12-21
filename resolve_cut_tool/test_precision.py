import io
import hashlib
import json
from pathlib import Path
import queue
import subprocess
import tempfile
import unittest
from unittest.mock import patch,Mock

from . import precision_comparison as gpu, comparison_player as player


class PrecisionTests(unittest.TestCase):
    def test_outputs_and_wide_texture_packing(self):
        self.assertEqual(gpu.output_format(gpu.OUTPUT_MODES[2],8),'rgb10_a2')
        self.assertEqual(gpu.output_format(gpu.OUTPUT_MODES[0],8),'rgba8')
        self.assertEqual(gpu.output_format(gpu.OUTPUT_MODES[0],10),'rgb10_a2')
        self.assertEqual(gpu.output_format(gpu.OUTPUT_MODES[3],12),'rgba16f')
        self.assertEqual(gpu.packing_for_size(8192,4320),'side')
        self.assertEqual(gpu.packing_for_size(8640,4320),'stack')

    def test_native_video_command_has_high_depth_and_no_8bit_staging(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(gpu,'USER_DATA_DIR',Path(folder)), \
             patch.object(gpu,'find_mpv',return_value='player.exe'), \
             patch.object(gpu.subprocess,'Popen') as launch,patch.object(gpu.threading.Thread,'start'):
            graph=gpu.filter_graph('side',4096,2160)
            gpu.NativePlayer(123,'a.mov','b.mp4',graph,queue.Queue())
            command=launch.call_args.args[0]
            self.assertIn('--gpu-api=d3d11',command)
            self.assertIn('--d3d11-output-format=rgb10_a2',command)
            self.assertIn('--fbo-format=rgba16hf',command)
            self.assertIn('--dither-depth=10',command)
            self.assertTrue(any('comparison_gpu.glsl' in arg for arg in command))
            self.assertNotIn('rgb24',graph);self.assertIn('gbrp16le',graph)
            self.assertIsNone(launch.call_args.kwargs.get('shell'))

    def test_all_composition_graphs_preserve_high_depth(self):
        for mode in gpu.SHADER_MODES:
            graph=gpu.filter_graph(mode,128,72)
            self.assertIn('gbrp16le',graph)
            self.assertNotIn('rgb24',graph);self.assertNotIn('yuv420p',graph)
        self.assertIn('gbrap16le',gpu.filter_graph('side',128,72,alpha=True))

    def test_player_hash_check_refuses_tampered_cache_without_network(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(player,'USER_DATA_DIR',Path(folder)), \
             patch.object(player.urllib.request,'urlopen') as download:
            destination=Path(folder)/'players'/player.VERSION;destination.mkdir(parents=True)
            (destination/'mpv.exe').write_bytes(b'untrusted')
            self.assertFalse(player.player_status()['available'])
            with self.assertRaisesRegex(RuntimeError,'캐시 검증'):player.ensure_player()
            download.assert_not_called()

    def test_bad_download_does_not_install_or_execute(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(player,'USER_DATA_DIR',Path(folder)), \
             patch.object(player.urllib.request,'urlopen',return_value=io.BytesIO(b'corrupt')), \
             patch.object(player.subprocess,'run') as execute:
            with self.assertRaisesRegex(RuntimeError,'SHA-256'):player.ensure_player()
            execute.assert_not_called();self.assertFalse(player.player_status()['available'])
            self.assertFalse(list((Path(folder)/'players').glob('.prepare-*')))

    def test_verified_standalone_extraction_without_windows_tar(self):
        archive=b'archive fixture';extractor=b'extractor fixture'
        files={'mpv.exe':b'player fixture','d3dcompiler_43.dll':b'dll fixture'}
        sha=lambda data:hashlib.sha256(data).hexdigest()
        for failure in ('none','extractor_hash','extract','missing_file'):
            with self.subTest(failure=failure),tempfile.TemporaryDirectory() as folder, \
                 patch.object(player,'USER_DATA_DIR',Path(folder)), \
                 patch.object(player,'ARCHIVE_BYTES',len(archive)), \
                 patch.object(player,'ARCHIVE_SHA256',sha(archive)), \
                 patch.object(player,'EXTRACTOR_BYTES',len(extractor)), \
                 patch.object(player,'EXTRACTOR_SHA256',sha(extractor)), \
                 patch.object(player,'FILES',{name:sha(data) for name,data in files.items()}), \
                 patch.object(player.urllib.request,'urlopen',side_effect=[
                     io.BytesIO(archive),io.BytesIO(b'x'*len(extractor) if failure=='extractor_hash' else extractor)]), \
                 patch.object(player.subprocess,'run') as execute:
                def unpack(command,**kwargs):
                    self.assertEqual(Path(command[0]).name,'7zr.exe')
                    self.assertEqual(sha(Path(command[0]).read_bytes()),sha(extractor))
                    self.assertNotIn('shell',kwargs)
                    self.assertEqual(command[-2:],list(files))
                    if failure=='extract':raise subprocess.CalledProcessError(2,command)
                    stage=Path(next(arg[2:] for arg in command if arg.startswith('-o')))
                    for name,data in files.items():
                        if failure!='missing_file' or name!='mpv.exe':(stage/name).write_bytes(data)
                execute.side_effect=unpack
                if failure=='none':
                    self.assertTrue(Path(player.ensure_player()).is_file())
                    cached=Path(folder)/'players'/player.VERSION
                    provenance=json.loads((cached/'UPSTREAM.json').read_text())
                    self.assertEqual(provenance['extractor']['sha256'],sha(extractor))
                    self.assertFalse((cached/'7zr.exe').exists())
                    with patch.object(player.urllib.request,'urlopen') as network:
                        self.assertTrue(player.ensure_player());network.assert_not_called()
                else:
                    with self.assertRaises(RuntimeError):player.ensure_player()
                    self.assertFalse(player.player_status()['available'])
                if failure=='extractor_hash':execute.assert_not_called()
                self.assertFalse(list((Path(folder)/'players').glob('.prepare-*')))

    def test_cancelled_snapshot_cannot_spawn_ffmpeg(self):
        snapshot=player.SnapshotExport();snapshot.cancel()
        with patch.object(player.subprocess,'Popen') as execute:
            with self.assertRaises(player.PipelineCancelled):snapshot._run_process(['ffmpeg'])
            execute.assert_not_called()

    def test_snapshot_failure_is_reported_and_process_released(self):
        snapshot=player.SnapshotExport()
        process=Mock(returncode=1);process.communicate.return_value=(None,b'fixture failure')
        with patch.object(player.subprocess,'Popen',return_value=process):
            with self.assertRaisesRegex(RuntimeError,'fixture failure'):snapshot._run_process(['ffmpeg'])
        self.assertIsNone(snapshot.process)


if __name__=='__main__':unittest.main()
