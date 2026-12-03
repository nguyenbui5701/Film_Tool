import copy
import unittest
from pathlib import Path
import tempfile

from film_caption_witness import recover
from film_ui_edits import (apply_candidate_edits, append_candidate_edit,
                           audit_patch_identity, legacy_candidate_patch)
import filmdub as f
from film_ocr_recheck import make_audit_plan
from film_caption_recheck_proposals import from_evidence, audit_proposals


def row(i, text, start, end, x, width, y=100, height=50):
    return {'id': 'line_%03d' % i, 'original': text, 'start': start, 'end': end,
            'caption_start': start, 'caption_end': end,
            'caption_bbox': dict(x=x, y=y, width=width, height=height),
            'ocr_segment_ids': ['ocr_%03d' % i], 'ocr_raw_texts': [text],
            'ocr_confidence': 'high', 'speaker': 'narrator', 'spoken_vi': '',
            'direction': '', 'kind': 'speech', 'dub': True, 'chosen_take': None}


def pieces():
    return [row(1, 'ABCDE', 0, 2, 100, 200), row(2, 'FGHIJ', 0, 1.8, 300, 200),
            row(3, 'KLMNO', 0, 2, 500, 200), row(4, 'FGHIJ', 1.8, 2, 300, 200),
            row(5, 'ABCDE FGHIJ, KLMNO!', 2, 2.5, 100, 600)]


class CaptionWitnessTests(unittest.TestCase):
    def test_asynchronous_three_parts_with_only_a_later_witness(self):
        rows = pieces()
        before = copy.deepcopy(rows)
        result, repairs = recover(rows, 30)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['original'], rows[-1]['original'])
        self.assertEqual((result[0]['start'], result[0]['end']), (0, 2.5))
        self.assertEqual(set(result[0]['ocr_segment_ids']), {r['ocr_segment_ids'][0] for r in rows})
        self.assertEqual(len(result[0]['caption_observations']), 5)
        self.assertEqual(result[0]['source_review']['status'], 'needs_review')
        self.assertEqual(repairs[0]['witness_ids'], ['ocr_005'])
        self.assertEqual(rows, before)

    def test_short_prefix_and_internal_detector_dropout(self):
        rows = [row(1, 'A,', 0, .5, 100, 50), row(2, 'BCDEFGHIJKLMNO', 0, .5, 140, 560),
                row(3, 'A,BCDEFGHIJKLMNO', .5, .7, 140, 560),
                row(4, 'A,', .6, .9, 100, 50),
                row(5, 'A,BCDEFGHIJKLMNO', .96, 3, 100, 600)]
        result, _ = recover(rows, 30)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['end'], 3)

    def test_partial_tail_cannot_extend_whole_caption(self):
        rows = pieces() + [row(6, 'ABCDE', 2.5, 3, 100, 200)]
        result, _ = recover(rows, 30)
        self.assertGreater(len(result), 1)

    def test_repeated_utterance_after_hidden_gap_stays_separate(self):
        rows = pieces() + [row(6, 'ABCDEFGHIJKLMNO', 3, 4, 100, 600)]
        result, _ = recover(rows, 30)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[-1]['start'], 3)

    def test_rejects_changed_words_lane_geometry_order_and_weak_witness(self):
        for change in ('word', 'lane', 'position', 'order', 'weak', 'missing_part', 'long_gap'):
            rows = pieces()
            if change == 'word': rows[1]['original'] = 'FGHXJ'
            elif change == 'lane': rows[1]['caption_bbox']['y'] = 170
            elif change == 'position': rows[1]['caption_bbox']['x'] = 800
            elif change == 'order':
                rows[0]['caption_bbox']['x'], rows[2]['caption_bbox']['x'] = 500, 100
            elif change == 'weak': rows[-1]['ocr_confidence'] = 'low'
            elif change == 'missing_part': rows.pop(2)
            else: rows[-1]['start'], rows[-1]['end'] = 3, 4
            with self.subTest(change=change):
                result, _ = recover(rows, 30)
                self.assertGreater(len(result), 1)

    def test_other_lane_is_retained_not_consumed(self):
        rows = pieces() + [row(6, 'ABCDEF', 0, 2.5, 100, 600, y=190)]
        result, _ = recover(rows, 30)
        self.assertEqual(len(result), 2)
        self.assertIn('line_006', [r['id'] for r in result])

    def test_manual_edit_is_preserved_and_not_extended(self):
        rows = pieces()
        rows[1]['source_review'] = {'status': 'manually_reviewed'}
        result, _ = recover(rows, 30)
        self.assertEqual(len(result), len(rows))

    def test_legacy_patch_verified_then_upgraded_without_id_remapping(self):
        rows = pieces() + [row(6, 'LABEL', 4, 5, 100, 200)]
        source, raw, roi = {'duration': 10, 'fps': '30/1'}, {'segments': []}, [0, 0, 1000, 200]
        old = {'type': 'filmdub-caption-edits-v1',
               'revision': audit_patch_identity(raw, source, roi, rows), 'operations': [
                   {'kind': 'edit', 'ids': ['line_006'], 'reason': 'Reviewed label',
                    'values': {'kind': 'screen-text', 'dub': False}}]}
        before = copy.deepcopy(old)
        visible = apply_candidate_edits(rows, source, roi, raw, old)
        self.assertEqual(len(visible), 2)
        operation = {'kind': 'edit', 'ids': [visible[0]['id']], 'reason': 'Checked source',
                     'values': {'original': 'ABCDE FGHIJ, KLMNO!'}}
        updated = append_candidate_edit(rows, source, roi, raw, old, operation)
        self.assertTrue(legacy_candidate_patch(updated))
        result = apply_candidate_edits(rows, source, roi, raw, updated)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[-1]['kind'], 'screen-text')
        self.assertEqual(result[0]['source_review']['status'], 'manually_reviewed')
        self.assertEqual(old, before)
        self.assertEqual(updated['legacy_patch'], before)
        rows[1]['end'] -= .1
        with self.assertRaisesRegex(ValueError, 'revision'):
            apply_candidate_edits(rows, source, roi, raw, updated)

    def test_audit_recheck_is_bounded_and_does_not_edit_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            audit = Path(temp)
            source = dict(duration=30, fps='30/1', frames=900, width=1920, height=1080, sha256='source')
            f.atomic_json(audit/'manifest.json', {'source': source, 'probe_only': False})
            f.atomic_json(audit/'paddle.timeline.json', {'segments': []})
            f.atomic_json(audit/'dialogue.candidates.json', {'lines': pieces()})
            before = {p.name: p.read_bytes() for p in audit.iterdir()}
            plan = make_audit_plan({'source': source}, audit, [0, 870, 1920, 112], 0, 3.5)
            self.assertEqual(plan['total_frames_to_check'], 105)
            self.assertFalse(plan['settings']['reuse'])
            self.assertEqual(plan['windows'][0]['line_ids'], ['line_%03d' % i for i in range(1, 6)])
            self.assertEqual({p.name: p.read_bytes() for p in audit.iterdir()}, before)
            for start, end in ((0, 25), (-1, 2), (0, float('inf')), (8, 9)):
                with self.subTest(interval=(start, end)), self.assertRaises(ValueError):
                    make_audit_plan({'source': source}, audit, [0, 870, 1920, 112], start, end)
            with self.assertRaisesRegex(ValueError, 'another source'):
                make_audit_plan({'source': {**source, 'sha256': 'different'}}, audit,
                                [0, 870, 1920, 112], 0, 3.5)

    def test_recheck_proposal_and_padded_old_bbox_do_not_drop_good_frames(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            audit = root/'ocr-run-test'
            audit.mkdir()
            source = dict(duration=3, fps='30/1', frames=90, width=1920, height=1080, sha256='source')
            lines = [row(1, 'ABCDEFGHIJKLMNO', 0, 1, 400, 1100, y=870, height=182),
                     row(2, 'ABCDXFGHIJKLMNO', 1, 2, 400, 1100, y=870, height=182)]
            data = {'source': source, 'lines': lines}
            f.atomic_json(audit/'manifest.json', {'source': source, 'probe_only': False})
            f.atomic_json(audit/'paddle.timeline.json', {'segments': []})
            f.atomic_json(audit/'dialogue.candidates.json', {'lines': lines})
            plan = make_audit_plan(data, audit, [0, 870, 1920, 112], 0, 2)
            # Actual Han source with two inconsistent old OCR readings.
            text = '\u8bb8\u6696\u6696\u4f60\u505a\u5d14\u65f6\u664f\u65c1\u8fb9\u7684\u7a7a\u4f4d'
            lines[0]['original'] = text
            plan['lines'] = copy.deepcopy(lines)
            result = {'plan_hash': f.digest(plan), 'window': plan['windows'][0], 'frames': [
                {'frame': i, 'detections': [{'text': text if i != 40 else text+'\u7231',
                    'confidence': .98, 'bbox': dict(x=420, y=894, width=1076, height=80)}]}
                for i in range(60)]}
            proposal = from_evidence(data, plan, [result])
            self.assertEqual(len(proposal), 1)
            self.assertEqual(proposal[0]['evidence_frames'], 59)
            self.assertEqual(proposal[0]['sampled_frames'], 60)
            self.assertEqual(proposal[0]['end'], 2)
            folder = root/'caption-recheck-test'
            folder.mkdir()
            f.atomic_json(folder/'plan.json', plan)
            f.atomic_json(folder/'window_001.json', result)
            self.assertEqual(len(audit_proposals(root, audit, data)), 1)
            f.atomic_json(audit/'paddle.timeline.json', {'segments': ['changed']})
            self.assertEqual(audit_proposals(root, audit, data), [])
            with self.assertRaisesRegex(ValueError, 'Incomplete'):
                from_evidence(data, plan, [])
            changed = copy.deepcopy(result)
            changed['frames'].pop()
            with self.assertRaisesRegex(ValueError, 'Incomplete'):
                from_evidence(data, plan, [changed])
            lines[0]['source_review'] = {'status': 'manually_reviewed'}
            self.assertEqual(from_evidence(data, plan, [result]), [])


if __name__ == '__main__':
    unittest.main()
