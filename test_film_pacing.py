import copy
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import filmdub as f
import film_pacing as p
from test_filmdub import fixture


class TempoTests(unittest.TestCase):
    def test_clear_default_and_explicit_ceiling(self):
        self.assertEqual(f.pacing_ceiling('clear', None, 2.8), 1.6)
        self.assertEqual(f.pacing_ceiling('clear', 1.5, 2.8), 1.5)
        self.assertEqual(f.pacing_ceiling('legacy', None, 2.8), 2.8)
        self.assertEqual(f.pacing_ceiling('legacy', None), 1.4)

    def test_render_parser_clear_and_explicit_override_both_orders(self):
        base = ['render', '--job', 'test']
        self.assertEqual(f.parser().parse_args(base+['--pacing-profile', 'clear']).max_tempo, 1.6)
        for flags in (['--max-tempo', '1.4', '--pacing-profile', 'clear'],
                      ['--pacing-profile', 'clear', '--max-tempo', '1.4']):
            self.assertEqual(f.parser().parse_args(base+flags).max_tempo, 1.4)

    def test_float_rounding_does_not_publish_tempo_above_ceiling(self):
        self.assertEqual(f.fit_ratio(1.6, 1-1e-14, max_tempo=1.6), 1.6)
        with patch.object(f, 'duration', side_effect=[1.6, 1.0]), patch.object(f, 'ffmpeg'):
            fitted = f.fit_audio('source.wav', 'fitted.wav', 1-1e-14, 0, 'natural', 1.6)
        self.assertEqual(fitted['tempo'], 1.6)
    def test_summary_lists_all_failed_lines_and_required_tempo(self):
        entries = [{'id': 'line_047', 'start': 59, 'end': 59.6, 'text': 'Example',
                    'original_duration': 1.84, 'slot_seconds': .6, 'required_tempo': 1.84/.6,
                    'status': 'needs_review', 'issue': 'Above ceiling'},
                   {'id': 'line_099', 'start': 100, 'end': 101, 'text': 'Second',
                    'original_duration': 3.2, 'slot_seconds': 1, 'required_tempo': 3.2,
                    'status': 'needs_review', 'issue': 'Above ceiling'},
                   {'id': 'line_001', 'status': 'paced'}]
        with patch.object(f, 'log') as log:
            p.log_review_summary(entries, 2.8)
        output = '\n'.join(c.args[0] for c in log.call_args_list)
        for value in ('line_047', 'line_099', 'WAV=1.840s', 'slot=0.600s', '3.066667x',
                      '3.200000x', '--max-tempo 2.8x', 'NEW pacing name'):
            self.assertIn(value, output)
        self.assertNotIn('line_001', output)

    def test_summary_does_not_prescribe_speed_for_other_fitting_failures(self):
        entry = {'id': 'line_001', 'start': 0, 'end': 1, 'text': 'Example',
                 'original_duration': 1.2, 'slot_seconds': 1, 'required_tempo': 1.2,
                 'status': 'needs_review', 'issue': 'Fitted WAV overrun'}
        with patch.object(f, 'log') as log:
            p.log_review_summary([entry], 2.8)
        self.assertIn('inspect the reasons', '\n'.join(c.args[0] for c in log.call_args_list))
        with patch.object(f, 'log') as log:
            p.log_review_summary([{'status': 'paced'}], 2.8)
            log.assert_not_called()

    def test_render_uses_total_tempo_not_multiplication(self):
        with patch.object(f, 'duration', side_effect=[1.2, 1.0]), patch.object(f, 'ffmpeg') as encode:
            result = f.fit_audio('original.wav', 'out.wav', 2, 0, 'natural', 1.4, min_tempo=1.2)
        self.assertEqual(result['tempo'], 1.2)
        self.assertIn('atempo=1.200000000', str(encode.call_args))
        with patch.object(f, 'duration', return_value=1.2), patch.object(f, 'ffmpeg') as encode:
            with self.assertRaisesRegex(ValueError, 'ceiling'):
                f.fit_audio('original.wav', 'out.wav', 2, 0, 'natural', 1.1, min_tempo=1.2)
            encode.assert_not_called()


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
class PacingMediaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = fixture()
        self.data['lines'][0]['chosen_take'] = 'selected'
        self.data['approved_audition'] = f.script_signature(self.data)
        self.wav = self.root/'take.wav'
        self.load = patch.object(f, 'load_job', return_value=(self.root, self.data))
        self.load.start()
        self.addCleanup(self.load.stop)

    def tone(self, seconds):
        f.ffmpeg('-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
                 '-t', str(seconds), '-ac', '2', '-c:a', 'pcm_s24le', self.wav)
        row = self.data['lines'][0]
        f.atomic_json(self.root/'takes.json', {'selected': {'line_id': row['id'],
            'spec': f.synthesis_spec(row, 'vieneu', 'preset_a', 1), 'path': self.wav.name,
            'sha256': f.file_hash(self.wav), 'duration': seconds}})

    def create(self, name='v1'):
        return p.create(SimpleNamespace(job='test', name=name, max_tempo=1.4))

    def test_preview_preserves_original_and_validates_revision(self):
        self.tone(1.2)
        before, audio = copy.deepcopy(self.data), f.file_hash(self.wav)
        self.assertEqual(self.create(), 0)
        self.assertEqual(self.data, before)
        self.assertEqual(f.file_hash(self.wav), audio)
        tempos = p.load_plan(self.root, self.data, 'v1', 1.4)
        self.assertGreaterEqual(tempos['line_001'], 1.2)
        self.assertLessEqual(tempos['line_001'], 1.4)
        self.assertLessEqual(f.duration(self.root/'pacing/v1/line_001.wav'), 1+1/48000)
        self.assertIn('take.wav', (self.root/'pacing/v1/listen.html').read_text())
        with self.assertRaisesRegex(ValueError, 'exists'):
            self.create()
        with self.assertRaisesRegex(ValueError, 'ceiling'):
            p.load_plan(self.root, self.data, 'v1', 1.1)
        self.data['lines'][0]['end'] = 1.3
        with self.assertRaisesRegex(ValueError, 'stale'):
            p.load_plan(self.root, self.data, 'v1', 1.4)
        self.data = before
        self.data['lines'][0]['chosen_take'] = 'different'
        with self.assertRaisesRegex(ValueError, 'take changed'):
            p.load_plan(self.root, self.data, 'v1', 1.4)

    def test_short_unchanged_and_excessive_requires_review(self):
        self.tone(.8)
        self.assertEqual(self.create('short'), 0)
        self.assertEqual(p.load_plan(self.root, self.data, 'short', 1.4), {'line_001': 1})
        self.assertFalse((self.root/'pacing/short/line_001.wav').exists())
        self.tone(2)
        with patch.object(p, 'log_review_summary', wraps=p.log_review_summary) as summary:
            self.assertEqual(self.create('long'), 1)
            summary.assert_called_once()
        with self.assertRaisesRegex(ValueError, 'unresolved'):
            p.load_plan(self.root, self.data, 'long', 1.4)
        self.assertFalse((self.root/'pacing/long/line_001.wav').exists())

    def test_render_from_original_retains_pacing_despite_following_gap(self):
        self.check_render('legacy')

    def test_clear_render_uses_following_gap_at_original_speed(self):
        self.check_render('clear')

    def test_clear_window_boundaries_review_and_profile_validation(self):
        self.tone(1.2)
        args = SimpleNamespace(job='test', name='clear', max_tempo=None, pacing_profile='clear')
        self.assertEqual(p.create(args), 0)
        result = f.read_json(self.root/'pacing/clear/pacing.json')
        end = min(self.data['source']['duration'], self.data['lines'][0]['start']+1.22)
        self.assertAlmostEqual(result['lines'][0]['window_end'], end)
        with self.assertRaisesRegex(ValueError, 'profile mismatch'):
            p.load_plan(self.root, self.data, 'clear', 1.6)
        with self.assertRaisesRegex(ValueError, 'ceiling mismatch'):
            p.load_plan(self.root, self.data, 'clear', 2.8, profile='clear')
        result['lines'][0]['window_end'] += .1
        f.atomic_json(self.root/'pacing/clear/pacing.json', result)
        with self.assertRaisesRegex(ValueError, 'window/duration'):
            p.load_plan(self.root, self.data, 'clear', 1.6, profile='clear')
        # No trailing room: do not extend past the video, and keep the issue.
        self.data['source']['duration'] = self.data['lines'][0]['end']
        self.tone(2)
        self.assertEqual(p.create(SimpleNamespace(job='test', name='blocked', max_tempo=None, pacing_profile='clear')), 1)
        blocked = f.read_json(self.root/'pacing/blocked/pacing.json')['lines'][0]
        self.assertEqual(blocked['window_end'], self.data['source']['duration'])
        self.assertEqual(blocked['status'], 'needs_review')

    def test_clear_line_069_geometry_and_next_turn_limit(self):
        row = self.data['lines'][0]
        row.update(start=129.767, end=130.867)
        following = {**row, 'id': 'line_002', 'start': 134.4, 'end': 135.4, 'chosen_take': 'second'}
        self.data['lines'].append(following)
        self.data['source']['duration'] = 140
        self.data['approved_audition'] = f.script_signature(self.data)
        self.tone(1.84)
        catalog = f.records(self.root)
        catalog['second'] = {**catalog['selected'], 'line_id': 'line_002'}
        f.atomic_json(self.root/'takes.json', catalog)
        args = SimpleNamespace(job='test', name='clear-gap', max_tempo=None, pacing_profile='clear')
        self.assertEqual(p.create(args), 0)
        plan = f.read_json(self.root/'pacing/clear-gap/pacing.json')
        self.assertEqual(plan['lines'][0]['tempo'], 1)
        self.assertAlmostEqual(plan['lines'][0]['window_end'], 131.627)
        self.assertEqual(p.load_plan(self.root, self.data, args.name, 1.6, profile='clear')['line_001'], 1)
        row['chosen_take'] = 'other'
        with self.assertRaisesRegex(ValueError, 'take changed'):
            p.load_plan(self.root, self.data, args.name, 1.6, profile='clear')
        row['chosen_take'] = 'selected'
        following.update(start=131, end=132)
        self.data['approved_audition'] = f.script_signature(self.data)
        args.name = 'clear-tight'
        self.assertEqual(p.create(args), 0)
        entry = f.read_json(self.root/'pacing/clear-tight/pacing.json')['lines'][0]
        self.assertEqual(entry['window_end'], 131)
        self.assertGreater(entry['tempo'], 1)
        self.assertLessEqual(entry['tempo'], 1.6)
        self.assertLessEqual(row['start']+entry['duration'], following['start']+1/48000)

    def test_legacy_plan_cannot_supply_clear_tempos(self):
        self.tone(.8)
        self.create('old')
        with self.assertRaisesRegex(ValueError, 'profile mismatch'):
            p.load_plan(self.root, self.data, 'old', 1.6, profile='clear')

    def check_render(self, profile):
        self.tone(1.2)
        video = self.root/'video.mp4'
        f.ffmpeg('-f', 'lavfi', '-i', 'color=c=blue:s=320x180:r=30', '-t', '3',
                 '-c:v', 'libx264', '-pix_fmt', 'yuv420p', video)
        info = f.probe(video); stream = info['streams'][0]
        self.data['source'] = {'path': str(video), 'sha256': f.file_hash(video), 'duration': 3,
            'width': 320, 'height': 180, 'fps': stream['avg_frame_rate'],
            'frames': int(stream['nb_frames']), 'video_start': float(stream.get('start_time', 0))}
        bg = self.root/'background.wav'
        f.ffmpeg('-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', '-t', '3', '-c:a', 'pcm_s24le', bg)
        self.data['background'] = {'path': bg.name, 'sha256': f.file_hash(bg), 'approved': True,
            'no_source_speech': True, 'effects_ok': True, 'rights_reviewed': True}
        self.data['lines'][0]['take_auto_selection'] = {'script': f.script_signature(self.data), 'take': 'selected'}
        p.create(SimpleNamespace(job='test', name='v1', max_tempo=1.4, pacing_profile=profile))
        with patch.object(f, 'fit_audio', wraps=f.fit_audio) as fitter:
            f.render(SimpleNamespace(job='test', name='paced', for_review=True,
                background_gain_db=-6, max_tempo=1.4, pacing='v1', pacing_profile=profile))
            self.assertEqual(fitter.call_args.args[0], self.wav)
        fit = f.read_json(self.root/'renders/paced/render.json')['fits'][0]
        if profile == 'clear':
            self.assertEqual(fit['tempo'], 1)
        else:
            self.assertGreaterEqual(fit['tempo'], 1.2)
        self.assertLessEqual(fit['tempo'], 1.4)
        self.assertLessEqual(fit['end'], (1.4 if profile == 'clear' else 1.2)+1/48000)
        self.assertAlmostEqual(fit['source_duration'], 1.2)


if __name__ == '__main__':
    unittest.main()
