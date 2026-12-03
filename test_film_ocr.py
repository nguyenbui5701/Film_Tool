import copy
import argparse
from pathlib import Path
import tempfile
import unittest
import subprocess
from unittest.mock import patch

import film_ocr as o
import film_translation as t
import filmdub as f
from test_filmdub import fixture


def inputs():
    data = fixture()
    data['source'].update(path='source.mp4', sha256='abc', duration=10, width=1920,
                          height=1080, fps='30/1', frames=300, video_start=.1)
    data['lines'][0].update(start=.2, end=1.1, original='asr reference')
    roi = [160, 868, 1600, 90]
    raw = {'type': 'chinese-ocr-localization-timeline-v1',
           'video': {'width': 1600, 'height': 90, 'frame_rate': 30, 'total_frames': 300},
           'analysis': {'partial': False}, 'segments': [
               {'id': 'ocr_001', 'text': '\u80fd \u7406 \u89e3', 'first_visible_frame': 0,
                'last_visible_frame': 29, 'cover_bbox': {'x': 100, 'y': 20, 'width': 160, 'height': 40},
                'ocr_confidence': 'high'}]}
    return data, roi, raw


class FilmOcrTests(unittest.TestCase):
    def bracketed_fixture(self):
        data, roi, raw = inputs()
        base = raw['segments'][0]
        full = '\u6211\u8fde\u5e7b\u672f\u90fd\u7528\u4e0a\u4e86\u4ed6\u5012\u597d\u4e24\u53e5\u8bdd\u5c31\u641e\u5b9a'
        spec = [('full', full, 0, 13, 100, 977),
                ('left', full[:8]+'\u4ebb', 14, 35, 100, 490),
                ('right', full[8:], 14, 33, 550, 527),
                ('suffix', full[11:], 34, 35, 724, 352),
                ('full2', full, 36, 43, 100, 977),
                ('left2', full[:8]+'\u4ebb', 44, 59, 100, 490),
                ('right2', full[8:], 44, 59, 550, 527),
                ('full3', full, 60, 74, 100, 977)]
        raw['segments'] = [{**base, 'id': sid, 'text': text,
            'first_visible_frame': start, 'last_visible_frame': end,
            'cover_bbox': {'x': x, 'y': 10, 'width': w, 'height': 67}}
            for sid, text, start, end, x, w in spec]
        return data, roi, raw

    def test_bracketed_asynchronous_fragments_restore_full_caption(self):
        data, roi, raw = self.bracketed_fixture()
        before = copy.deepcopy(raw)
        rows, review = o.convert_timeline(raw, data, roi, 300)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['original'], raw['segments'][0]['text'])
        self.assertAlmostEqual(rows[0]['start'], .1)
        self.assertAlmostEqual(rows[0]['end'], 2.6)
        self.assertEqual(set(rows[0]['ocr_segment_ids']), {s['id'] for s in raw['segments']})
        self.assertEqual(len(rows[0]['ocr_raw_texts']), len(raw['segments']))
        self.assertEqual(review['overlapping_lines'], [])
        self.assertEqual(rows[0]['source_review']['status'], 'needs_review')
        self.assertEqual(raw, before)

    def test_bracketed_recovery_rejects_missing_or_conflicting_evidence(self):
        for change in ('no_witness', 'different_word', 'different_lane', 'gap', 'low_confidence'):
            data, roi, raw = self.bracketed_fixture()
            raw['segments'] = raw['segments'][:5]
            if change == 'no_witness': raw['segments'].pop()
            elif change == 'different_word': raw['segments'][1]['text'] = '\u6211\u8fde\u9b54\u672f\u90fd\u7528\u4e0a\u4e86\u4ebb'
            elif change == 'different_lane': raw['segments'][2]['cover_bbox'].update(y=70, height=18)
            elif change == 'gap': raw['segments'][2]['first_visible_frame'] += 1
            else: raw['segments'][4]['ocr_confidence'] = 'low'
            rows, review = o.convert_timeline(raw, data, roi, 300)
            with self.subTest(change=change):
                self.assertGreater(len(rows), 1)
                self.assertTrue(review['overlapping_lines'])

    def test_source_coordinates_and_exclusive_timing(self):
        data, roi, raw = inputs()
        before = copy.deepcopy(data)
        rows, review = o.convert_timeline(raw, data, roi, 300)
        row = rows[0]
        self.assertEqual(row['original'], '\u80fd\u7406\u89e3')
        self.assertAlmostEqual(row['start'], .1)
        self.assertAlmostEqual(row['end'], 1.1)
        self.assertEqual(row['caption_bbox'], {'x': 260, 'y': 888, 'width': 160, 'height': 40})
        self.assertEqual(row['asr_references'][0]['text'], 'asr reference')
        self.assertEqual(review['asr_unmatched'], [])
        self.assertEqual(data, before)

    def test_kana_rejected_and_unmatched_asr_not_automatically_dubbed(self):
        data, roi, raw = inputs()
        japanese = {**raw['segments'][0], 'id': 'japanese', 'text': '\u3042\u308a\u304c\u3068\u3046'}
        raw['segments'].append(japanese)
        data['lines'].append({**data['lines'][0], 'id': 'line_002', 'start': 3, 'end': 4})
        rows, review = o.convert_timeline(raw, data, roi, 300)
        self.assertEqual(len(rows), 1)
        self.assertEqual(review['rejected'][0]['id'], 'japanese')
        self.assertEqual(review['asr_unmatched'][0]['id'], 'line_002')
        self.assertTrue(review['human_review_required'])

    def test_adjacent_duplicates_merge_but_later_repeated_caption_stays_separate(self):
        data, roi, raw = inputs()
        base = raw['segments'][0]
        raw['segments'] += [{**base, 'id': 'ocr_002', 'first_visible_frame': 31, 'last_visible_frame': 50},
                            {**base, 'id': 'ocr_003', 'first_visible_frame': 90, 'last_visible_frame': 110}]
        rows, _ = o.convert_timeline(raw, data, roi, 300)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['ocr_segment_ids'], ['ocr_001', 'ocr_002'])

    def test_partial_wrong_metadata_and_duplicate_ids_rejected(self):
        data, roi, raw = inputs()
        for change in ('partial', 'fps', 'frames', 'dimensions', 'duplicate'):
            bad = copy.deepcopy(raw)
            if change == 'partial': bad['analysis']['partial'] = True
            elif change == 'fps': bad['video']['frame_rate'] = 24
            elif change == 'frames': bad['video']['total_frames'] = 299
            elif change == 'dimensions': bad['video']['height'] = 1080
            else: bad['segments'] *= 2
            with self.subTest(change=change), self.assertRaises(ValueError):
                o.convert_timeline(bad, data, roi, 300)

    def test_punctuation_variants_merge_without_changing_words_or_repeat_timing(self):
        data, roi, raw = inputs()
        base = raw['segments'][0]
        raw['segments'] += [{**base, 'id': 'b', 'text': '\u80fd\u7406\u89e3!',
                             'first_visible_frame': 30, 'last_visible_frame': 40},
                            {**base, 'id': 'c', 'text': '\u80fd\u7406\u89e3!',
                             'first_visible_frame': 60, 'last_visible_frame': 80}]
        rows, review = o.convert_timeline(raw, data, roi, 300)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['original'], '\u80fd\u7406\u89e3!')
        self.assertAlmostEqual(rows[0]['end'], .1+41/30)
        self.assertEqual(review['caption_repairs'][0]['reason'], 'punctuation_variant')

    def split_fixture(self):
        data, roi, raw = inputs()
        base = raw['segments'][0]
        raw['segments'] = [
            {**base, 'id': 'right', 'text': '\u7406\u89e3', 'last_visible_frame': 9,
             'cover_bbox': {'x': 160, 'y': 20, 'width': 100, 'height': 40}},
            {**base, 'id': 'left', 'text': '\u80fd', 'last_visible_frame': 9,
             'cover_bbox': {'x': 100, 'y': 20, 'width': 50, 'height': 40}},
            {**base, 'id': 'full', 'first_visible_frame': 10, 'last_visible_frame': 49}]
        raw['segments'] += [{**row, 'id': row['id']+'_tail',
                             'first_visible_frame': 50, 'last_visible_frame': 55}
                            for row in raw['segments'][:2]]
        return data, roi, raw

    def test_alternating_parts_full_caption_restores_order_and_geometry(self):
        data, roi, raw = self.split_fixture()
        before = copy.deepcopy(raw)
        rows, review = o.convert_timeline(raw, data, roi, 300)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['original'], '\u80fd\u7406\u89e3')
        self.assertEqual(rows[0]['ocr_segment_ids'], ['left', 'right', 'full', 'left_tail', 'right_tail'])
        self.assertAlmostEqual(rows[0]['end'], .1+56/30)
        self.assertEqual(rows[0]['caption_bbox']['width'], 160)
        self.assertEqual(len(review['caption_repairs']), 2)
        self.assertEqual(review['overlapping_lines'], [])
        self.assertEqual(raw, before)

    def test_no_join_without_nearby_matching_full_caption_or_same_lane(self):
        for change in ('text', 'lane', 'gap', 'far_geometry', 'no_witness'):
            data, roi, raw = self.split_fixture()
            if change == 'text':
                raw['segments'][2]['text'] = '\u4e0d\u7406\u89e3'
            elif change == 'lane':
                raw['segments'][0]['cover_bbox']['y'] = 48
            elif change == 'gap':
                raw['segments'][2].update(first_visible_frame=100, last_visible_frame=129)
            elif change == 'far_geometry':
                raw['segments'][2]['cover_bbox'] = {'x': 500, 'y': 20, 'width': 160, 'height': 40}
            else:
                del raw['segments'][2]
            rows, review = o.convert_timeline(raw, data, roi, 300)
            with self.subTest(change=change):
                self.assertGreater(len(rows), 1)
                self.assertTrue(review['overlapping_lines'])

    def test_numeric_change_is_not_a_punctuation_variant(self):
        data, roi, raw = inputs()
        raw['segments'][0]['text'] = '\u7b2c8\u4ee3'
        raw['segments'].append({**raw['segments'][0], 'id': 'b', 'text': '\u7b2c9\u4ee3',
                                'first_visible_frame': 30, 'last_visible_frame': 50})
        rows, _ = o.convert_timeline(raw, data, roi, 300)
        self.assertEqual(len(rows), 2)

    def test_probe_partial_asr_uses_only_analyzed_interval(self):
        data, roi, raw = inputs()
        raw['video']['total_frames'] = 30
        data['lines'][0].update(start=.2, end=4)
        data['lines'].append({**data['lines'][0], 'id': 'later', 'start': 5, 'end': 6})
        rows, review = o.convert_timeline(raw, data, roi, 30)
        self.assertEqual(review['asr_unmatched'], [])
        self.assertEqual(review['asr_partial_coverage'], [])
        self.assertEqual(rows[0]['asr_references'][0]['evaluated_interval'], [.2, 1.1])

    def test_roi_and_bbox_validation(self):
        data, roi, _ = inputs()
        for bad in ([161, 868, 1600, 90], [0, 1000, 100, 100], [0, 0, -2, 20]):
            with self.assertRaises(ValueError):
                o.roi_checked(bad, data['source'])
        with self.assertRaises(ValueError):
            o.source_bbox({'x': 1599, 'y': 2, 'width': 90, 'height': 20}, roi)

    def test_overlapping_different_captions_reported_not_silently_deleted(self):
        data, roi, raw = inputs()
        raw['segments'].append({**raw['segments'][0], 'id': 'ocr_002', 'text': '\u8c22\u8c22'})
        rows, review = o.convert_timeline(raw, data, roi, 300)
        self.assertEqual(len(rows), 2)
        self.assertEqual(review['overlapping_lines'], [['line_001', 'line_002']])

    def test_nested_overlap_checked_against_all_active_captions(self):
        data, roi, raw = inputs()
        base = raw['segments'][0]
        raw['segments'] = [{**base, 'id': 'a', 'text': '\u957f\u53e5', 'last_visible_frame': 89},
                           {**base, 'id': 'b', 'text': '\u7b2c\u4e00', 'first_visible_frame': 10, 'last_visible_frame': 19},
                           {**base, 'id': 'c', 'text': '\u7b2c\u4e8c', 'first_visible_frame': 30, 'last_visible_frame': 39}]
        _, review = o.convert_timeline(raw, data, roi, 300)
        self.assertEqual(review['overlapping_lines'], [['line_001', 'line_002'], ['line_001', 'line_003']])

    def test_crop_boundary_is_reported_without_inventing_missing_text(self):
        data, roi, raw = inputs()
        raw['segments'][0]['text_bbox'] = {'x': 100, 'y': 0, 'width': 160, 'height': 30}
        rows, review = o.convert_timeline(raw, data, roi, 300)
        self.assertEqual(rows[0]['original'], '\u80fd\u7406\u89e3')
        self.assertEqual(rows[0]['source_review']['status'], 'needs_review')
        self.assertEqual(review['crop_boundary_candidates'][0]['ocr_id'], 'ocr_001')

    def test_publish_separate_job_preserves_parent_and_exports_ocr_source(self):
        data, roi, raw = inputs()
        rows, review = o.convert_timeline(raw, data, roi, 300)
        with tempfile.TemporaryDirectory() as temp:
            jobs = Path(temp)
            parent = jobs/'parent'
            parent.mkdir()
            (parent/'original.wav').write_bytes(b'fixture original audio')
            f.atomic_json(parent/'dialogue.json', data)
            before = f.file_hash(parent/'dialogue.json')
            with patch.object(f, 'JOBS', jobs):
                o.publish_job('ocr', parent, data, rows, review, parent/'audit')
                with self.assertRaises(ValueError):
                    o.publish_job('ocr', parent, data, rows, review, parent/'audit')
            result = f.read_json(jobs/'ocr/dialogue.json')
            request = t.request_payload(result)
            self.assertEqual(request['lines'][0]['sourceText'], '\u80fd\u7406\u89e3')
            self.assertEqual(request['lines'][0]['transcriptSource'], 'paddle-chinese-roi')
            self.assertEqual(request['lines'][0]['captionBBox']['x'], 260)
            self.assertIsNone(result['approved_audition'])
            self.assertEqual(result['cast']['narrator']['voice'], 'Tr\u00fac Ly')
            self.assertEqual(f.file_hash(parent/'dialogue.json'), before)

    def test_paddle_invocation_does_not_change_meme_code_or_enable_asset_zip(self):
        cmd = o.paddle_command('python', 'canonical.py', 'crop.mkv', 'out.json')
        self.assertEqual(cmd[:3], ['python', '-B', 'canonical.py'])
        self.assertEqual(cmd[cmd.index('--sample-step-frames')+1], '1')
        self.assertNotIn('--inpaint-assets-zip', cmd)

    def test_import_full_audit_does_not_run_ocr_and_rejects_probe(self):
        data, roi, raw = inputs()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            audit = root/'ocr-run-fixture'
            audit.mkdir()
            manifest = {'source': data['source'], 'roi': roi, 'expected_frames': 300, 'probe_only': False}
            f.atomic_json(audit/'manifest.json', manifest)
            f.atomic_json(audit/'paddle.timeline.json', raw)
            args = argparse.Namespace(command='import', job='parent', new_job='child', roi=roi,
                                      audit_dir=str(audit), asr_fallback=False)
            with patch.object(f, 'load_job', return_value=(root, data)), \
                    patch.object(f, 'JOBS', root), patch.object(o, 'publish_job') as publish, \
                    patch.object(o, 'run_paddle') as paddle:
                o.process(args)
                publish.assert_called_once()
                paddle.assert_not_called()
                manifest['probe_only'] = True
                f.atomic_json(audit/'manifest.json', manifest)
                with self.assertRaisesRegex(ValueError, 'probe'):
                    o.process(args)

    def test_crop_cleanup_keeps_all_results_and_only_removes_generated_video(self):
        with tempfile.TemporaryDirectory() as temp:
            audit = Path(temp)
            crop = audit/'chinese-roi.mkv'
            crop.write_bytes(b'crop')
            f.atomic_json(audit/'manifest.json', {'probe_only': False})
            for name in ('paddle.timeline.json', 'dialogue.candidates.json', 'ocr-review.json'):
                f.atomic_json(audit/name, {'fixture': name})
            original = audit/'source.mp4'
            original.write_bytes(b'original')
            o.finish_crop_storage(audit, keep=True)
            self.assertTrue(crop.exists())
            o.finish_crop_storage(audit)
            self.assertFalse(crop.exists())
            self.assertEqual(original.read_bytes(), b'original')
            self.assertEqual(f.read_json(audit/'paddle.timeline.json'), {'fixture': 'paddle.timeline.json'})
            self.assertEqual(f.read_json(audit/'manifest.json')['crop_artifact']['status'], 'removed_after_success')
            o.finish_crop_storage(audit)  # Re-import without crop remains possible.

    def test_incomplete_crop_and_probe_are_not_deleted(self):
        with tempfile.TemporaryDirectory() as temp:
            audit = Path(temp)
            crop = audit/'chinese-roi.mkv'
            crop.write_bytes(b'crop')
            f.atomic_json(audit/'manifest.json', {'probe_only': True})
            with self.assertRaisesRegex(ValueError, 'completed'):
                o.finish_crop_storage(audit)
            self.assertTrue(crop.exists())
            for name in ('paddle.timeline.json', 'dialogue.candidates.json', 'ocr-review.json'):
                f.atomic_json(audit/name, {})
            o.finish_crop_storage(audit)
            self.assertTrue(crop.exists())

    def test_failed_publication_does_not_clean_crop(self):
        data, roi, raw = inputs()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            audit = root/'ocr-run-fixture'
            audit.mkdir()
            (audit/'chinese-roi.mkv').write_bytes(b'crop')
            f.atomic_json(audit/'manifest.json', {'source': data['source'], 'roi': roi,
                          'expected_frames': 300, 'probe_only': False})
            f.atomic_json(audit/'paddle.timeline.json', raw)
            args = argparse.Namespace(command='import', job='parent', new_job='child', roi=roi,
                                      audit_dir=str(audit), asr_fallback=False)
            with patch.object(f, 'load_job', return_value=(root, data)), patch.object(f, 'JOBS', root), \
                    patch.object(o, 'publish_job', side_effect=ValueError('publish failed')):
                with self.assertRaisesRegex(ValueError, 'publish failed'):
                    o.process(args)
            self.assertTrue((audit/'chinese-roi.mkv').exists())

    def test_lossless_storage_modes_decode_to_identical_bgr_frames(self):
        with tempfile.TemporaryDirectory() as temp:
            hashes = []
            for mode in ('legacy', 'compact'):
                path = Path(temp)/(mode+'.mkv')
                f.ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=320x240:rate=30',
                         '-frames:v', '12', '-an', *o.crop_codec_options(mode), path)
                output = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(path),
                    '-map', '0:v:0', '-pix_fmt', 'bgr24', '-f', 'framemd5', '-'], text=True)
                hashes.append([line for line in output.splitlines() if not line.startswith('#')])
            self.assertEqual(len(hashes[0]), 12)
            self.assertEqual(hashes[0], hashes[1])


if __name__ == '__main__':
    unittest.main()
