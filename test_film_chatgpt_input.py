import copy
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import filmdub as f
import film_chatgpt_input as importer
from film_caption_review import warnings


class ChatGPTInputTests(unittest.TestCase):
    def setUp(self):
        self.source = {'path': 'clip.mp4', 'duration': 3, 'sha256': 'source',
                       'width': 320, 'height': 180, 'fps': '30/1', 'frames': 90}
        self.payload = {'video': 'clip.mp4', 'segments': [
            {'start': 0, 'end': 1, 'text_zh': '\u4f60\u597d', 'text_vi': 'Xin chao.'},
            {'start': 1, 'end': 2, 'text_zh': '\u518d\u89c1', 'text_vi': 'Tam biet.',
             'needs_review': True, 'review_note': 'Check pacing.'}]}

    def test_lossless_import_no_approval_or_fake_geometry(self):
        before = copy.deepcopy(self.payload)
        data = importer.dialogue(self.payload, self.source)
        self.assertEqual(self.payload, before)
        self.assertEqual([r['id'] for r in data['lines']], ['line_001', 'line_002'])
        for source, row in zip(self.payload['segments'], data['lines']):
            self.assertEqual(row['external_segment'], source)
            self.assertEqual(row['original'], source['text_zh'])
            self.assertEqual(row['spoken_vi'], source['text_vi'])
            self.assertNotIn('caption_bbox', row)
            self.assertIsNone(row['chosen_take'])
        self.assertIsNone(data['approved_script'])
        self.assertIsNone(data.get('approved_audition'))
        self.assertEqual(data['language'], 'und')
        self.assertFalse(data['cast']['narrator']['rights_reviewed'])

    def test_rejects_bad_timing_and_wrong_video(self):
        for key, value in [('start', True), ('end', float('nan')), ('end', 4),
                           ('end', 0), ('text_vi', ''), ('needs_review', 'yes')]:
            with self.subTest(key=key, value=value):
                payload = copy.deepcopy(self.payload)
                payload['segments'][0][key] = value
                with self.assertRaises(ValueError):
                    importer.dialogue(payload, self.source)
        payload = copy.deepcopy(self.payload)
        payload['segments'][1]['start'] = .9
        with self.assertRaisesRegex(ValueError, 'overlapping'):
            importer.dialogue(payload, self.source)
        with self.assertRaisesRegex(ValueError, 'filename'):
            importer.dialogue({**payload, 'video': 'wrong.mp4'}, self.source)

    def test_separate_speech_and_subtitle_preserve_reference(self):
        segment = self.payload['segments'][0]
        segment.update(spoken_vi='Xin chao, ban.', subtitle_vi='Xin chao,\nBan.', direction='Calm.')
        before = copy.deepcopy(self.payload)
        row = importer.dialogue(self.payload, self.source)['lines'][0]
        self.assertEqual(row['spoken_vi'], segment['spoken_vi'])
        self.assertEqual(row['subtitle_vi'], segment['subtitle_vi'])
        self.assertEqual(row['direction'], 'Calm.')
        self.assertEqual(row['external_segment']['text_vi'], 'Xin chao.')
        self.assertEqual(self.payload, before)

    def test_explicit_screen_text_can_overlap_speech_without_renumber_or_dub(self):
        payload = copy.deepcopy(self.payload)
        payload['segments'].insert(1, {'start': .5, 'end': 1.8, 'text_zh': '\u6807\u7b7e',
                                      'text_vi': 'Chu thich.', 'kind': 'screen-text'})
        before = copy.deepcopy(payload)
        data = importer.dialogue(payload, self.source)
        self.assertEqual(data['lines'][1]['id'], 'line_002')
        self.assertEqual(data['lines'][1]['kind'], 'screen-text')
        self.assertFalse(data['lines'][1]['dub'])
        self.assertEqual([r['id'] for r in f.spoken_rows(data)], ['line_001', 'line_003'])
        self.assertNotIn('caption_bbox', data['lines'][1])
        self.assertEqual(payload, before)
        payload['segments'][1]['kind'] = 'speech'
        with self.assertRaisesRegex(ValueError, 'overlapping'):
            importer.dialogue(payload, self.source)
        payload['segments'][1]['kind'] = 'unknown'
        with self.assertRaisesRegex(ValueError, 'kind must'):
            importer.dialogue(payload, self.source)

    def test_explicit_empty_invalid_or_markup_not_silently_ignored(self):
        for field, value in [('spoken_vi', None), ('spoken_vi', ''), ('subtitle_vi', ''),
                             ('direction', []), ('spoken_vi', 'A\nB'),
                             ('spoken_vi', '<break time="1s"/>Xin chao.'),
                             ('spoken_vi', '[pause] Xin chao.'),
                             ('subtitle_vi', 'A\nB\nC')]:
            with self.subTest(field=field, value=value):
                payload = copy.deepcopy(self.payload)
                payload['segments'][0][field] = value
                with self.assertRaises(ValueError):
                    importer.dialogue(payload, self.source)

    def test_prompt_contract_covers_pacing_and_no_automatic_acting(self):
        root = Path(__file__).parent
        new_prompt = (root/'Prompt_film_chatgpt_speech_v2.txt').read_text(encoding='utf-8')
        for phrase in ('spoken_vi', 'subtitle_vi', 'text_vi', 'text_zh', 'end-start',
                       'needs_review=true', 'SSML', 'direction'):
            self.assertIn(phrase, new_prompt)
        legacy = (root/'Prompt_film_translation_v1.txt').read_text(encoding='utf-8')
        self.assertIn('3B.', legacy)
        self.assertIn('filmdub-translations-v1', legacy)

    def test_asr_opt_out_preserves_explicit_review_flags(self):
        data = importer.dialogue(self.payload, self.source)
        issues, status = warnings(data, {'bad_reference': True})
        self.assertTrue(status['disabled'])
        self.assertEqual([i['id'] for i in issues], ['line_002'])
        self.assertEqual(issues[0]['issue'], 'Check pacing.')
        _, old_status = warnings({'source': self.source, 'lines': []})
        self.assertNotIn('disabled', old_status)

    def test_job_publication_and_failure_do_not_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            video = root/'clip.mp4'; video.write_bytes(b'original')
            path = root/'input.json'; f.atomic_json(path, self.payload)
            info = {'format': {'duration': '3'}, 'streams': [
                {'codec_type': 'video', 'width': 320, 'height': 180,
                 'avg_frame_rate': '30/1', 'nb_frames': '90'}, {'codec_type': 'audio'}]}
            args = SimpleNamespace(video=str(video), translations=str(path), job='new', validate_only=False)
            def extract(*args):
                Path(args[-1]).write_bytes(b'wave-fixture')
            with patch.object(f, 'JOBS', root/'jobs'), patch.object(f, 'probe', return_value=info), \
                    patch.object(f, 'ffmpeg', side_effect=extract), patch.object(f, 'review'):
                importer.create(args)
                published = root/'jobs/new/dialogue.json'
                original = published.read_bytes()
                with self.assertRaisesRegex(ValueError, 'already exists'):
                    importer.create(args)
                self.assertEqual(published.read_bytes(), original)
                args.job = 'failed'
                with patch.object(f, 'ffmpeg', side_effect=ValueError('failure')):
                    with self.assertRaisesRegex(ValueError, 'failure'):
                        importer.create(args)
                self.assertFalse((root/'jobs/failed').exists())
                self.assertEqual(video.read_bytes(), b'original')
                self.assertEqual(f.read_json(path), self.payload)

    def test_sample_voice_leaves_cast_and_selection_unchanged(self):
        data = importer.dialogue(self.payload, self.source)
        data['approved_audition'] = f.script_signature(data)
        before = copy.deepcopy(data)
        args = f.parser().parse_args(['sample-voice', '--job', 'new', '--engine', 'vieneu',
                                     '--voice', 'another-preset', '--ids', 'line_001', 'line_002'])
        with patch.object(f, 'load_job', return_value=(Path('unused'), data)), \
                patch.object(f, 'synthesize') as synth:
            args.fn(args)
            self.assertEqual(len(synth.call_args.args[1]), 2)
            self.assertEqual(data, before)


if __name__ == '__main__':
    unittest.main()
