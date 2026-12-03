import copy
from pathlib import Path
import tempfile
import unittest

import filmdub as f
import film_hybrid_review as h
from film_ocr_repairs import repaired_dialogue

TEXT = '\u9b54\u7269\u5165\u4fb5\u9752\u4e18'
BAD = '\u9b54\u7269\u5165\u4fb5\u9752\u7acb'


def row(i, start, end, text=TEXT):
    return {'id': i, 'start': start, 'end': end, 'original': text,
            'speaker': 'narrator', 'spoken_vi': '', 'direction': '', 'dub': True,
            'caption_bbox': {'x': 500, 'y': 900, 'width': 500, 'height': 80},
            'ocr_raw_texts': [text], 'ocr_segment_ids': [i], 'chosen_take': None}


def source():
    return {'path': 'video.mp4', 'duration': 10, 'frames': 300, 'fps': '30/1',
            'video_start': 0, 'sha256': 'abc'}


def asr(text=TEXT, start=1, end=2):
    return {'source': source(), 'language': 'zh', 'language_mode': 'auto', 'language_probability': .99,
            'lines': [{**row('asr_001', start, end, text), 'asr_quality': {
                'avg_logprob': -.2, 'no_speech_prob': .01, 'compression_ratio': 1.1}}]}


class HybridTests(unittest.TestCase):
    def test_variant_split_proposal_never_mutates_original_or_timing(self):
        rows = [row('a', 1.1, 1.5, BAD), row('b', 1.53, 1.9)]
        before = copy.deepcopy(rows)
        annotated, report = h.analyze(rows, asr(), source())
        self.assertEqual(rows, before)
        self.assertEqual(len(annotated), 2)
        self.assertEqual(annotated[0]['original'], BAD)
        self.assertEqual(annotated[0]['start'], 1.1)
        proposal = report['proposals'][0]
        self.assertEqual(proposal['line_ids'], ['a', 'b'])
        self.assertEqual(proposal['suggested_original'], TEXT)
        self.assertEqual((proposal['first_frame'], proposal['end_frame']), (30, 60))

    def test_different_language_low_quality_and_short_exclamations_never_proposed(self):
        for case in ('language', 'quality', 'short', 'missing_quality'):
            reference = asr()
            rows = [row('a', 1.2, 1.5)]
            if case == 'language': reference['language'] = 'ja'
            if case == 'quality': reference['lines'][0]['asr_quality']['no_speech_prob'] = .9
            if case == 'missing_quality': reference['lines'][0].pop('asr_quality')
            if case == 'short':
                rows[0]['original'] = reference['lines'][0]['original'] = '\u554a'
            _, report = h.analyze(rows, reference, source())
            self.assertFalse(report['proposals'], case)

    def test_shared_asr_sentence_without_word_bounds_does_not_extend_individual_captions(self):
        reference = asr(TEXT+'\u5929\u5730\u5927\u53d8', 1, 4)
        _, report = h.analyze([row('a', 1, 2), row('b', 2, 4, '\u5929\u5730\u5927\u53d8')], reference, source())
        self.assertFalse(report['proposals'])

    def test_exact_word_span_does_not_borrow_full_sentence(self):
        ref = asr(TEXT+'\u5929\u5730\u5927\u53d8', 1, 4)['lines'][0]
        ref['asr_words'] = [{'word': TEXT, 'start': 1.1, 'end': 2, 'probability': .9},
                            {'word': '\u5929\u5730\u5927\u53d8', 'start': 2.2, 'end': 4, 'probability': .9}]
        span = h.excerpt(ref, TEXT)
        self.assertEqual((span['start'], span['end'], span['scope']), (1.1, 2, 'words'))
        ref['asr_words'][0]['probability'] = .1
        self.assertEqual(h.excerpt(ref, TEXT)['scope'], 'segment')

    def test_no_asr_only_lines_and_neighbor_crossing_not_proposed(self):
        reference = asr()
        reference['lines'].append({**reference['lines'][0], 'id': 'asr_002', 'start': 8, 'end': 9})
        rows = [row('a', 1.1, 1.5), row('next', 1.6, 2.2, 'unrelated')]
        annotated, report = h.analyze(rows, reference, source())
        self.assertEqual(len(annotated), 2)
        self.assertFalse(report['proposals'])
        self.assertIn('asr_002', [r['id'] for r in report['asr_without_strong_ocr_match']])

    def test_repeated_identical_asr_is_ambiguous(self):
        ref = asr()
        ref['lines'].append({**ref['lines'][0], 'id': 'asr_002', 'start': 2.1, 'end': 3})
        _, report = h.analyze([row('a', 1.9, 2)], ref, source())
        self.assertFalse(report['proposals'])

    def test_proposal_is_compatible_with_reviewed_repairs_and_stale_guard(self):
        rows = [row('a', 1.1, 1.5, BAD), row('b', 1.53, 1.9)]
        annotated, report = h.analyze(rows, asr(), source())
        data = {'source': source(), 'language': 'zh', 'lines': annotated, 'cast': {}}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'report.json'
            h.write_report(path, data, report)
            saved = f.read_json(path)
            evidence, patch = h.make_patch(data, saved, 'p001', 'evidence.json')
            after, _, _ = repaired_dialogue(data, patch, evidence)
            self.assertEqual(len(after['lines']), 1)
            self.assertEqual(after['lines'][0]['original'], TEXT)
            self.assertEqual(evidence['windows'][0]['observed_runs'], [])
            data['lines'][0]['original'] = 'edited'
            with self.assertRaisesRegex(ValueError, 'stale'):
                h.make_patch(data, saved, 'p001', 'evidence.json')

    def test_wrong_source_rejected(self):
        reference = asr()
        reference['source']['sha256'] = 'other'
        with self.assertRaises(ValueError):
            h.analyze([row('a', 1, 2)], reference, source())

    def test_conversion_off_compatible_and_on_does_not_add_asr_only(self):
        from test_film_ocr import inputs
        from film_ocr import convert_timeline
        data, roi, raw = inputs()
        old, _ = convert_timeline(raw, data, roi, 300)
        new, report = convert_timeline(raw, data, roi, 300, asr_assist='review')
        self.assertEqual([r['original'] for r in new], [r['original'] for r in old])
        self.assertEqual([r['start'] for r in new], [r['start'] for r in old])
        self.assertIn('hybrid', report)
        with self.assertRaises(ValueError):
            convert_timeline(raw, data, roi, 300, asr_assist='review', asr_fallback=True)

    def test_workflow_asr_standalone_and_config_validation(self):
        from test_film_workflow import WorkflowTests
        from unittest.mock import patch
        flow = WorkflowTests().workflow('asr', '--dry-run')
        with patch.object(flow, 'run') as run:
            flow.execute('asr')
            self.assertEqual(run.call_args.args[1], 'transcribe')
            self.assertEqual(run.call_count, 1)

    def test_partial_asr_coverage_remains_visible(self):
        ref = asr(TEXT+'\u5929\u5730\u5927\u53d8', 1, 4)
        ref['lines'][0]['asr_words'] = [
            {'word': TEXT, 'start': 1, 'end': 2, 'probability': .9},
            {'word': '\u5929\u5730\u5927\u53d8', 'start': 2, 'end': 4, 'probability': .9}]
        _, report = h.analyze([row('a', 1, 2)], ref, source())
        self.assertEqual(report['asr_partial_matches'][0]['matched_seconds'], 1)

    def test_transcribe_preserves_word_timestamps_quality_and_identity(self):
        from unittest.mock import patch
        from argparse import Namespace
        from test_filmdub import fixture
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data = fixture()
            data['lines'] = []
            data['source']['sha256'] = 'abc'
            reference = asr()['lines'][0]
            words = [{'word': TEXT, 'start': 1, 'end': 2, 'probability': .95}]

            def worker(*args):
                f.atomic_json(root/'asr.result.json', {'complete': True, 'language': 'zh',
                    'language_probability': .99, 'language_mode': 'auto', 'segments': [
                    {'start': 1, 'end': 2, 'text': TEXT, 'words': words, **reference['asr_quality']}]})

            with patch.object(f, 'load_job', return_value=(root, data)), \
                    patch.object(f, 'worker', side_effect=worker), patch.object(f, 'review'):
                f.transcribe(Namespace(job='test', language='auto'))
            saved = f.read_json(root/'dialogue.json')
            self.assertEqual(saved['lines'][0]['asr_words'], words)
            self.assertEqual(saved['lines'][0]['asr_quality']['no_speech_prob'], .01)
            self.assertEqual(saved['asr_provenance']['source_sha256'], 'abc')

    def test_existing_job_analyze_report_is_read_only_and_export_annotation(self):
        from film_translation import request_payload
        annotated, report = h.analyze([row('a', 1.1, 1.9)], asr(), source())
        annotated[0].update(kind='speech', transcript_source='paddle-chinese-roi')
        data = {'source': source(), 'language': 'zh', 'lines': annotated, 'cast': {}}
        before = copy.deepcopy(data)
        with tempfile.TemporaryDirectory() as temp:
            h.write_report(Path(temp)/'report.json', data, report)
        self.assertEqual(data, before)
        payload = request_payload(data)
        self.assertIn('hybridReview', payload['lines'][0])
        self.assertEqual(payload['lines'][0]['sourceText'], TEXT)


if __name__ == '__main__':
    unittest.main()
