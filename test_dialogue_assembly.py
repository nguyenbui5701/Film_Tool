import math
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

import filmdub as f


class DialogueAssemblyTests(unittest.TestCase):
    def test_838_inputs_are_bounded_and_manifest_is_relative(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            clips = [(root / f'line_{i:03d}.wav', i * 2 + .25) for i in range(838)]
            commands = []

            def encode(*args):
                commands.append(args)
                if '-f' in args and args[args.index('-f') + 1] == 'concat':
                    manifest = Path(args[args.index('-i') + 1]).read_text('ascii')
                    self.assertEqual(manifest.count("file 'part-"), 53)
                    self.assertNotIn(str(root), manifest)

            with patch.object(f, 'ffmpeg', side_effect=encode), \
                    patch.object(f, 'duration', return_value=1677), patch.object(f, 'log'):
                f.assemble_dialogue(clips, root / 'dialogue.wav', 1677)
            self.assertEqual(len(commands), 54)
            for args in commands:
                self.assertLessEqual(args.count('-i'), 16)
                self.assertLess(len(subprocess.list2cmdline(list(map(str, args)))), 30000)
            self.assertFalse(list(root.glob('dialogue-mix-*')))

    def test_failure_cleans_temporary_parts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(f, 'ffmpeg', side_effect=ValueError('encode failed')):
                with self.assertRaisesRegex(ValueError, 'encode failed'):
                    f.assemble_dialogue([(root / 'clip.wav', .2)], root / 'out.wav', 1)
            self.assertFalse(list(root.glob('dialogue-mix-*')))

    def test_invalid_onsets_rejected(self):
        for starts in ([], [-.1], [1], [.5, .4], [.2, .2]):
            with self.subTest(starts=starts), patch.object(f, 'ffmpeg') as encode:
                with self.assertRaises(ValueError):
                    f.assemble_dialogue([('clip.wav', t) for t in starts], 'out.wav', 1)
                encode.assert_not_called()

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
    def test_pcm_matches_original_mix_across_group_boundaries(self):
        with tempfile.TemporaryDirectory(prefix="film mix ' ") as temp:
            root = Path(temp)
            source = root / 'take.wav'
            rate = 48000
            with wave.open(str(source), 'wb') as wav:
                wav.setparams((2, 2, rate, 0, 'NONE', 'not compressed'))
                wav.writeframes(b''.join(struct.pack('<hh', n, -n) for n in (
                    round(10000 * math.sin(i * .07)) for i in range(1920))))
            clips = [(source, (1234 + i * 6133) / rate) for i in range(35)]
            total = 222222 / rate
            new = root / 'batched.wav'
            old = root / 'reference.wav'
            f.assemble_dialogue(clips, new, total)
            args, filters, streams = [], [], []
            for i, (path, start) in enumerate(clips):
                args.extend(['-i', str(path)])
                filters.append(f'[{i}:a]adelay={round(start*rate)}S:all=1[a{i}]')
                streams.append(f'[a{i}]')
            filters.append(''.join(streams) + f'amix=inputs=35:normalize=0,'
                           f'apad,atrim=duration={total}[out]')
            f.ffmpeg(*args, '-filter_complex', ';'.join(filters), '-map', '[out]',
                     '-c:a', 'pcm_s24le', old)

            def pcm(path):
                return subprocess.check_output([
                    'ffmpeg', '-v', 'error', '-i', str(path), '-f', 's24le',
                    '-c:a', 'pcm_s24le', '-'])

            actual = pcm(new)
            self.assertEqual(len(actual), 222222 * 6)
            self.assertEqual(actual, pcm(old))


if __name__ == '__main__':
    unittest.main()
