import argparse
import copy
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import export_subtitles as sub
import filmdub as f
from test_filmdub import fixture


class CaptionTests(unittest.TestCase):
    def setUp(self):
        self.data = fixture()
        self.data['source'].update(sha256='source', width=320, height=240)
        self.data['lines'][0]['chosen_take'] = 'take1'
        self.manifest = {'source': copy.deepcopy(self.data['source']),
                         'script': f.script_signature(self.data),
                         'fits': [{'id': 'line_001', 'start': .2, 'end': 1.1, 'take': 'take1'}]}
        self.cover = {'source_sha256': 'source', 'rect': [20, 180, 280, 50],
                      'font_size': 18, 'intervals': [[0, 1.5]]}

    def test_actual_audio_timing_and_no_extra_labels(self):
        cues = sub.captions(self.data, self.manifest)
        self.assertEqual(cues[0]['end_ms'], 1100)
        self.assertIn('00:00:00,200 --> 00:00:01,100', sub.serialize(cues))
        self.assertTrue(sub.serialize(cues, vtt=True).startswith('WEBVTT\n\n'))

    def test_turn_hold_preserves_audio_end(self):
        cues = sub.captions(self.data, self.manifest, end_policy='turn')
        self.assertEqual(cues[0]['end_ms'], 1200)
        self.assertEqual(cues[0]['audio_end_ms'], 1100)
        self.assertEqual(self.manifest['fits'][0]['end'], 1.1)

    def test_ocr_geometry_survives_subtitle_export(self):
        self.data['lines'][0].update(caption_bbox={'x': 20, 'y': 180, 'width': 280, 'height': 50},
                                     caption_start=.2, caption_end=1.2)
        cues = sub.captions(self.data, self.manifest)
        self.assertEqual(cues[0]['source_rect'], [20, 180, 280, 50])
        self.assertEqual(cues[0]['source_caption_interval'], [.2, 1.2])

    def test_gap_extended_audio_keeps_caption_visible_without_holding_all_silence(self):
        fit = self.manifest['fits'][0]
        fit.update(end=1.8, slot_end=2, timing_window='following-gap')
        cues = sub.captions(self.data, self.manifest, end_policy='turn')
        self.assertEqual(cues[0]['end_ms'], 1800)
        self.assertEqual(cues[0]['audio_end_ms'], 1800)
        self.assertEqual(self.data['lines'][0]['end'], 1.2)
        fit['slot_end'] = 3.1
        with self.assertRaises(ValueError):
            sub.captions(self.data, self.manifest)

    def test_gap_cannot_cross_next_spoken_turn(self):
        row = {**self.data['lines'][0], 'id': 'line_002', 'start': 1.5, 'end': 2.5}
        self.data['lines'].append(row)
        self.manifest['script'] = f.script_signature(self.data)
        self.manifest['fits'].append({'id': 'line_002', 'start': 1.5, 'end': 2, 'take': 'take1'})
        self.manifest['fits'][0].update(end=1.4, slot_end=1.6, timing_window='following-gap')
        with self.assertRaisesRegex(ValueError, 'following-gap'):
            sub.captions(self.data, self.manifest)

    def test_reject_stale_script_missing_duplicate_and_wrong_take(self):
        variants = []
        for change in ('script', 'missing', 'duplicate', 'take', 'time'):
            m = copy.deepcopy(self.manifest)
            if change == 'script':
                m['script'] = 'old'
            elif change == 'missing':
                m['fits'] = []
            elif change == 'duplicate':
                m['fits'] *= 2
            elif change == 'take':
                m['fits'][0]['take'] = 'other'
            else:
                m['fits'][0]['end'] = 2
            variants.append(m)
        for m in variants:
            with self.subTest(manifest=m), self.assertRaises(ValueError):
                sub.captions(self.data, m)

    def test_independent_cover_timing_and_bounds(self):
        cues = sub.captions(self.data, self.manifest)
        ass = sub.dark_ass(self.data, cues, self.cover)
        self.assertIn('Dialogue: 0,0:00:00.00,0:00:01.50', ass)
        self.assertIn('Dialogue: 1,0:00:00.20,0:00:01.10', ass)
        for change in ({'source_sha256': 'other'}, {'rect': [-1, 0, 300, 50]},
                       {'intervals': [[0, 4]]}):
            with self.assertRaises(ValueError):
                sub.dark_ass(self.data, cues, {**self.cover, **change})

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
    def test_export_dark_and_soft_without_changing_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            render = root / 'renders/r1'
            render.mkdir(parents=True)
            video = render / 'preview.vi.mp4'
            f.ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=320x240:rate=30',
                     '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
                     '-t', '3', '-c:v', 'libx264', '-c:a', 'aac', video)
            f.ffmpeg('-i', video, '-vn', render / 'mix.vi.wav')
            data = copy.deepcopy(self.data)
            data['source'].update(frames=90, fps='30/1', video_start=0)
            manifest = {**self.manifest, 'source': data['source'],
                        'mix_sha256': f.file_hash(render / 'mix.vi.wav')}
            f.atomic_json(render / 'render.json', manifest)
            f.atomic_json(root / 'cover.json', self.cover)
            before = f.file_hash(video)
            args = argparse.Namespace(job='pilot', render='r1', name='v1', cover_config=root/'cover.json')
            with patch.object(f, 'load_job', return_value=(root, data)):
                sub.export(args)
                with self.assertRaisesRegex(ValueError, 'exists'):
                    sub.export(args)
            self.assertEqual(before, f.file_hash(video))
            out = root / 'subtitles/v1'
            self.assertTrue((out/'preview.vi.dark.mp4').is_file())
            self.assertTrue((out/'dialogue.vi.srt').is_file())
            self.assertEqual(sub.stream_hash(out/'preview.vi.dark.mp4', '0:a:0'),
                             sub.stream_hash(video, '0:a:0'))


if __name__ == '__main__':
    unittest.main()
