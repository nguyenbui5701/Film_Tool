import copy
from fractions import Fraction
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

import filmdub as f
import film_karaoke_align as a
import film_capcut_karaoke as k


def item():
    return {'id': 'line_001', 'text': 'Xin ch\u00e0o!', 'start': 1.0, 'end': 2.5}


def words():
    return [{'word': 'Xin', 'start': 1.2, 'end': 1.5, 'probability': .9},
            {'word': 'ch\u00e0o!', 'start': 1.8, 'end': 2.4, 'probability': .9}]


class KaraokeTests(unittest.TestCase):
    def test_short_caption_alignment_uses_known_window_without_synthetic_gap(self):
        model = Mock()
        row = item()
        a.align_caption(model, Path('line.wav'), row)
        model.align_words.assert_called_once_with('line.wav',
            [{'start': 0.0, 'end': 1.5, 'text': row['text']}], language='vi',
            regroup=False, vad=False, verbose=None, gap_padding=None)
        model.align.assert_not_called()

    def test_alignment_is_complete_monotonic_and_not_invented(self):
        a.validate_words(item(), words())
        for bad in (words()[:1], [{**words()[0], 'probability': .01}, words()[1]],
                    [{**words()[0], 'word': 'wrong'}, words()[1]],
                    [{**words()[0], 'end': 1.9}, words()[1]],
                    [{**words()[0], 'end': 1.2}, words()[1]],
                    [words()[0], {**words()[1], 'end': 2.6}],
                    [{**words()[0], 'probability': None}, words()[1]]):
            with self.assertRaises(ValueError):
                a.validate_words(item(), bad)

    def test_adapter_offsets_final_wav_times_and_preserves_words(self):
        class Result:
            def to_dict(self):
                return {'segments': [{'words': [{**w, 'start': w['start']-1, 'end': w['end']-1}
                                               for w in words()]}]}
        self.assertEqual(a.aligned_words(Result(), item()), words())
        with self.assertRaises(ValueError):
            a.aligned_words(None, item())

    def test_numpy_timestamps_are_normalized_without_changing_alignment(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest('Run in the capcut or alignment environment for numpy regression coverage.')

        class Result:
            def to_dict(self):
                return {'segments': [{'words': [{**w, 'start': np.float64(w['start']-1),
                    'end': np.float64(w['end']-1), 'probability': np.float32(w['probability'])}
                    for w in words()]}]}
        actual = a.aligned_words(Result(), item())
        for observed, expected in zip(actual, words()):
            for name in ('start', 'end', 'probability'):
                self.assertIs(type(observed[name]), float)
                self.assertAlmostEqual(observed[name], expected[name])
        self.assertEqual(json.loads(json.dumps(actual)), actual)

    def test_invalid_numbers_still_rejected_with_word_and_field_details(self):
        for value in (True, '0.9', None, float('nan'), float('inf')):
            bad = [{**words()[0], 'probability': value}, words()[1]]
            with self.assertRaisesRegex(ValueError, "line_001 word 'Xin': probability"):
                a.validate_words(item(), bad)
        with self.assertRaisesRegex(ValueError, 'invalid word interval'):
            a.validate_words(item(), [{**words()[0], 'start': 0}, words()[1]])
        with self.assertRaisesRegex(ValueError, 'probability 0.010000'):
            a.validate_words(item(), [{**words()[0], 'probability': .01}, words()[1]])

    def test_stale_incomplete_and_changed_words_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            spec = {'audio': {'sha256': 'original'}, 'items': [item()]}
            path = folder/'karaoke'/('words-' + f.digest(spec)[:20] + '.json')
            path.parent.mkdir()
            report = {'type': a.VERSION, 'signature': f.digest(spec), 'complete': True,
                      'items': [{'id': 'line_001', 'words': words()}]}
            f.atomic_json(path, report)
            self.assertEqual(a.load_report(folder, spec)[0], path)
            changed = copy.deepcopy(spec); changed['audio']['sha256'] = 'new-wav'
            with self.assertRaises(ValueError):
                a.load_report(folder, changed)
            for field, value in [('complete', False), ('signature', 'old'), ('items', [])]:
                bad = {**report, field: value}
                f.atomic_json(path, bad)
                with self.assertRaises(ValueError):
                    a.load_report(folder, spec)

    def test_review_is_explicit_read_only_and_never_accepts_missing_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            spec = {'audio': {'sha256': 'original'}, 'items': [item()]}
            path = folder/'karaoke'/('words-' + f.digest(spec)[:20] + '.json')
            path.parent.mkdir()
            low = [{**words()[0], 'probability': .00001}, words()[1]]
            report = {'type': a.VERSION, 'signature': f.digest(spec), 'complete': False,
                      'items': [{'id': 'line_001', 'candidate_words': low, 'status': 'needs_review'}]}
            f.atomic_json(path, report)
            before = path.read_bytes()
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                a.load_report(folder, spec)
            _, preview = a.load_report(folder, spec, review=True)
            self.assertEqual(preview['items'][0]['mode'], 'karaoke')
            self.assertIn('Low model', preview['items'][0]['review_issue'])
            self.assertEqual(preview['items'][0]['words'], low)
            self.assertEqual(path.read_bytes(), before)
            self.assertFalse(preview['complete'])
            report['items'][0]['candidate_words'][0]['end'] = low[0]['start']
            f.atomic_json(path, report)
            _, preview = a.load_report(folder, spec, review=True)
            self.assertEqual(preview['items'][0]['mode'], 'static')
            self.assertEqual(preview['items'][0]['words'], [])
            report['items'] = []
            f.atomic_json(path, report)
            with self.assertRaisesRegex(ValueError, 'IDs'):
                a.load_report(folder, spec, review=True)
            report['signature'] = 'stale'
            f.atomic_json(path, report)
            with self.assertRaisesRegex(ValueError, 'stale'):
                a.load_report(folder, spec, review=True)

    def test_preview_relaxes_only_probability_threshold_not_timing(self):
        low = [{**words()[0], 'probability': .0001}, words()[1]]
        a.validate_words(item(), low, allow_low_confidence=True)
        for bad in ([{**low[0], 'end': low[0]['start']}, low[1]],
                    [{**low[0], 'probability': -1}, low[1]],
                    [{**low[0], 'probability': None}, low[1]],
                    [{**low[0], 'word': 'different'}, low[1]]):
            with self.assertRaises(ValueError):
                a.validate_words(item(), bad, allow_low_confidence=True)

    def test_white_then_cumulative_yellow_no_gaps_at_30fps(self):
        states = k.states(item()['text'], words(), 1_000_000, 3_000_000, Fraction(30))
        self.assertEqual(states, [(1000000, 1200000, 0), (1200000, 1800000, 3), (1800000, 3000000, 9)])
        self.assertEqual(sum(b-a for a, b, _ in states), 2000000)

    def test_words_in_same_frame_coalesce_and_no_early_highlight(self):
        fast = [{**words()[0], 'start': 1.201}, {**words()[1], 'start': 1.202}]
        states = k.states(item()['text'], fast, 1000000, 2500000, Fraction(30))
        self.assertEqual(len(states), 2)
        self.assertEqual(states[1][0], 1233333)
        self.assertEqual(states[1][2], 9)

    def test_rich_style_utf16_fill_stroke_shadow_preserves_font(self):
        text = '\U0001f600 Xin ch\u00e0o!'
        material = {'content': json.dumps({'text': text, 'styles': [
            {'range': [0, k.utf16(text)], 'size': 11, 'font': {'path': 'font.ttf'}}]})}
        k.style_material(material, k.utf16('\U0001f600 Xin'))
        styles = json.loads(material['content'])['styles']
        self.assertEqual([r['range'] for r in styles], [[0, 6], [6, 12]])
        self.assertEqual(styles[0]['fill']['content']['solid']['color'], [240/255, 1, 0])
        self.assertEqual(styles[1]['fill']['content']['solid']['color'], [1, 1, 1])
        for run in styles:
            self.assertEqual(run['font']['path'], 'font.ttf')
            self.assertEqual(run['size'], 11)
            self.assertEqual(run['strokes'][0]['width'], .06)
            self.assertEqual(run['strokes'][0]['content']['solid']['color'], [0, 0, 0])
            self.assertTrue(run['shadows'])
        self.assertTrue(material['has_shadow'])


if __name__ == '__main__':
    unittest.main()
