import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import filmdub as f
import film_source_proxy as p


class ProxyTests(unittest.TestCase):
    def test_cfr_source_is_unchanged_and_rotation_is_rejected(self):
        source = dict(path='source.mp4', fps='30/1')
        info = {'streams': [dict(codec_type='video', avg_frame_rate='30/1', r_frame_rate='30/1')]}
        with patch.object(f, 'probe', return_value=info), patch.object(f, 'ffmpeg') as encode:
            self.assertEqual(p.ocr_source(Path('.'), source), source)
            self.assertFalse(encode.called)
            info['streams'][0]['side_data_list'] = [{'rotation': 90}]
            with self.assertRaisesRegex(ValueError, 'Rotated'):
                p.ocr_source(Path('.'), source)

    def test_proxy_uses_own_hash_and_validated_cache_and_fps_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); video = root/'source.mp4'; video.write_bytes(b'original')
            source = dict(path=str(video), sha256=f.file_hash(video), fps='299/10', width=1080, height=1920)
            original = copy.deepcopy(source)
            def probe(path):
                fps = '30/1' if Path(path) == video else source['fps']
                return {'streams': [dict(codec_type='video', avg_frame_rate=source['fps'],
                    r_frame_rate=fps, width=1080, height=1920)]}
            def encode(*args):
                self.assertIn('setpts=PTS-STARTPTS', args[args.index('-vf')+1])
                Path(args[-1]).write_bytes(b'proxy')
            with patch.object(f, 'probe', side_effect=probe), patch.object(f, 'ffmpeg', side_effect=encode) as run:
                decoded = p.ocr_source(root, source)
                self.assertNotEqual(decoded['sha256'], source['sha256'])
                self.assertEqual(p.ocr_source(root, source), decoded)
                self.assertEqual(run.call_count, 1)
                Path(decoded['path']).write_bytes(b'corrupted')
                self.assertEqual(p.ocr_source(root, source), decoded)
                self.assertEqual(run.call_count, 2)
                source['fps'] = '298/10'
                self.assertNotEqual(p.ocr_source(root, source)['path'], decoded['path'])
            source['fps'] = original['fps']
            self.assertEqual(source, original)
            self.assertEqual(video.read_bytes(), b'original')

    def test_bad_proxy_is_not_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); video = root/'source.mp4'; video.write_bytes(b'original')
            source = dict(path=str(video), fps='299/10', width=1080, height=1920)
            def probe(path):
                return {'streams': [dict(codec_type='video', avg_frame_rate='299/10', r_frame_rate='30/1',
                    width=1080 if Path(path) == video else 720, height=1920)]}
            with patch.object(f, 'probe', side_effect=probe), \
                    patch.object(f, 'ffmpeg', side_effect=lambda *args: Path(args[-1]).write_bytes(b'bad')):
                with self.assertRaisesRegex(ValueError, 'mismatch'):
                    p.cfr_proxy(root, source)
            self.assertEqual(list((root/'source-cache').glob('*')), [])


if __name__ == '__main__':
    unittest.main()
