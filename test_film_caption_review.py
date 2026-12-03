import copy
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import filmdub as f
from film_caption_review import warnings
from film_caption_fragments import find_fragments, write_warnings, text_key


def fixture():
    source = {'duration': 20, 'fps': '30/1', 'sha256': 'source'}
    row = {'id': 'line_001', 'original': '\u4f60\u597d\uff01', 'spoken_vi': '',
           'speaker': 'narrator', 'kind': 'speech', 'dub': True, 'start': 1, 'end': 3,
           'ocr_segment_ids': ['ocr_001'],
           'caption_bbox': dict(x=100, y=100, width=300, height=50)}
    data = {'source': source, 'language': 'zh', 'lines': [row]}
    ref = {**copy.deepcopy(row), 'id': 'asr_001', 'original': '\uc548\ub155',
           'asr_quality': dict(avg_logprob=-.3, no_speech_prob=.05, compression_ratio=1.1)}
    asr = {'source': copy.deepcopy(source), 'language': 'ko', 'lines': [ref],
           'asr_provenance': {'complete': True, 'source_sha256': 'source'}}
    return data, asr


class CaptionReviewTests(unittest.TestCase):
    def test_long_duplicates_and_sentence_punctuation_warn_all_pairs(self):
        data, _ = fixture()
        for i, text in enumerate(('\u4f60 \u597d', '\u4f60\u597d\u3002'), 2):
            data['lines'].append({**copy.deepcopy(data['lines'][0]), 'id': f'line_{i:03}',
                                  'original': text, 'start': 1+2*(i-1), 'end': 3+2*(i-1)})
        before = copy.deepcopy(data)
        found = find_fragments(data)
        self.assertEqual([r['ids'] for r in found], [['line_001', 'line_002'], ['line_002', 'line_003']])
        self.assertEqual(data, before)
        # Manual merge equality remains strict; warnings cannot authorize a merge.
        self.assertNotEqual(text_key(data['lines'][0]['original']), text_key(data['lines'][1]['original']))

    def test_no_duplicate_warning_for_different_numbers_speakers_lanes_or_long_gap(self):
        for difference in ('number', 'decimal', 'sign', 'lane', 'speaker', 'gap'):
            data, _ = fixture()
            a = data['lines'][0]
            b = {**copy.deepcopy(a), 'id': 'line_002', 'start': 3, 'end': 5}
            if difference == 'number': a['original'], b['original'] = '15', '16'
            elif difference == 'decimal': a['original'], b['original'] = '1.5', '15'
            elif difference == 'sign': a['original'], b['original'] = '-15', '15'
            elif difference == 'lane': b['caption_bbox']['y'] += 100
            elif difference == 'speaker': b['speaker'] = 'other'
            else: b['start'], b['end'] = 8, 10
            data['lines'].append(b)
            with self.subTest(difference=difference): self.assertFalse(find_fragments(data))

    def test_overlapping_duplicates_also_warn(self):
        data, _ = fixture()
        data['lines'].append({**copy.deepcopy(data['lines'][0]), 'id': 'line_002', 'start': 2, 'end': 4})
        self.assertTrue(find_fragments(data))

    def test_korean_timing_supports_chinese_without_text_comparison(self):
        data, asr = fixture()
        before = copy.deepcopy((data, asr))
        issues, status = warnings(data, asr)
        self.assertEqual(issues, [])
        self.assertTrue(status['available'])
        self.assertEqual((data, asr), before)

    def test_no_speech_and_weak_speech_have_distinct_warnings(self):
        data, asr = fixture()
        asr['lines'][0].update(start=10, end=11)
        self.assertEqual(warnings(data, asr)[0][0]['code'], 'ocr_without_speech_reference')
        asr['lines'][0].update(start=3.1, end=4)  # Small timing error is tolerated.
        self.assertEqual(warnings(data, asr)[0], [])
        asr['lines'][0]['asr_quality']['no_speech_prob'] = .95
        self.assertEqual(warnings(data, asr)[0][0]['code'], 'weak_speech_reference')

    def test_incomplete_absent_or_other_video_asr_not_used_as_silence(self):
        for case in ('absent', 'incomplete', 'different', 'sha'):
            data, asr = fixture()
            if case == 'absent': asr = None
            elif case == 'incomplete': asr['asr_provenance']['complete'] = False
            elif case == 'different': asr['source']['sha256'] = 'other'
            else: asr['asr_provenance']['source_sha256'] = 'other'
            issues, status = warnings(data, asr)
            with self.subTest(case=case):
                self.assertFalse(status['available'])
                self.assertEqual(issues, [])

    def test_word_timing_can_reveal_silence_inside_a_long_asr_segment(self):
        data, asr = fixture()
        ref = asr['lines'][0]
        ref.update(start=0, end=10, asr_words=[dict(word='first', start=0, end=.5),
                                             dict(word='last', start=8, end=10)])
        self.assertEqual(warnings(data, asr)[0][0]['code'], 'ocr_without_speech_reference')
        ref['asr_words'][0]['start'] = float('nan')
        self.assertEqual(warnings(data, asr)[0], [])  # Bad word timing falls back to segment.

    def test_screen_text_is_not_reflagged_and_source_review_is_visible(self):
        data, asr = fixture()
        asr['lines'] = []
        data['lines'][0]['source_review'] = {'status': 'needs_review', 'reason': 'Check image'}
        issues, _ = warnings(data, asr)
        self.assertEqual({r['code'] for r in issues}, {'source_needs_review', 'ocr_without_speech_reference'})
        data['lines'][0].update(dub=False, kind='screen-text')
        self.assertEqual(warnings(data, asr)[0], [])

    def test_cli_warning_report_does_not_modify_dialogue(self):
        data, asr = fixture()
        asr['lines'] = []
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            f.atomic_json(path/'dialogue.json', data)
            before = (path/'dialogue.json').read_bytes()
            with patch('film_caption_review.load_asr_reference', return_value=asr):
                write_warnings(path, data)
            self.assertEqual((path/'dialogue.json').read_bytes(), before)
            self.assertEqual(f.read_json(path/'caption-review.json')['issues'][0]['code'],
                             'ocr_without_speech_reference')


if __name__ == '__main__':
    unittest.main()
