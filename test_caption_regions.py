import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import filmdub as f
import film_caption_regions as c
from film_auto_subtitle_rect import select_region


class CaptionRegionTests(unittest.TestCase):
    def test_full_multiline_block_supersedes_its_long_first_row_only(self):
        first = '\u4eca\u5929\u5e26\u4f60\u4eec\u770b\u770b\u6211\u4eec\u61d2\u4eba\u4e3a\u4e86'
        last = '\u591a\u5077\u61d2'
        samples = [dict(id='line_001', frame=n, text=first+'\n'+last) for n in (10, 20, 30)]
        rows = [dict(frame=n, text=text, confidence=.99, bbox=box)
                for n in (10, 20, 30) for text, box in (
                    (first, dict(x=110, y=1609, width=840, height=53)),
                    (last, dict(x=460, y=1660, width=156, height=54)))]
        source = dict(width=1080, height=1920)
        before = copy.deepcopy(rows)
        result = c.select_captions(rows, samples, source)
        self.assertTrue(result['complete'])
        self.assertEqual(result['rects']['line_001'], [99, 1598, 862, 127])
        self.assertEqual(rows, before)
        # An unrelated duplicate remains ambiguous, even with an exact block.
        duplicate = copy.deepcopy(rows[:1])[0]
        duplicate['bbox']['y'] = 200
        self.assertTrue(c.select_captions(rows+[duplicate], samples, source)
                        ['evidence']['line_001']['ambiguous'])

    def block_fixture(self, count=2, explicit=False):
        texts = ['\u4e00\u52fa' + chr(0x7532+i) for i in range(count)]
        source = dict(width=1080, height=1920)
        samples = [dict(id='line_001', frame=frame, text=('\n' if explicit else '').join(texts))
                   for frame in (10, 20, 30)]
        rows = [dict(frame=s['frame'], text=text, confidence=.98,
                     bbox=dict(x=400, y=900+i*52, width=180, height=50))
                for s in samples for i, text in enumerate(texts)]
        return source, samples, rows

    def test_stacked_two_rows_without_source_newline(self):
        source, samples, rows = self.block_fixture()
        before = copy.deepcopy((samples, rows))
        result = c.select_captions(rows, samples, source)
        self.assertTrue(result['complete'])
        self.assertEqual(result['rects']['line_001'], [390, 890, 200, 122])
        for match in result['evidence']['line_001']['matches']:
            self.assertEqual(len(match['observed']['components']), 2)
        self.assertEqual((samples, rows), before)

    def test_inferred_two_row_heading_can_use_different_font_sizes_only_for_exact_text(self):
        source, samples, rows = self.block_fixture()
        for row in rows:
            if row['bbox']['y'] > 900:
                row['bbox']['height'] = 85
        self.assertTrue(c.select_captions(rows, samples, source)['complete'])
        for sample in samples:
            sample['text'] += '\u4eba'
        self.assertFalse(c.select_captions(rows, samples, source)['complete'])

    def test_per_caption_adjacent_boxes_may_overlap_slightly(self):
        from film_auto_subtitle_rect import match_samples
        source, samples, rows = self.block_fixture()
        for row in rows:
            if row['bbox']['y'] > 900:
                row['bbox'].update(y=900, x=575)
        result = c.select_captions(rows, samples, source)
        self.assertTrue(result['complete'])
        self.assertFalse(match_samples(rows, samples, allow_short=True)['matches'])
        for row in rows:
            if row['bbox']['x'] > 400:
                row['bbox']['x'] = 450
        self.assertFalse(c.select_captions(rows, samples, source)['complete'])

    def test_resolve_probe_and_retry_share_proxy_identity(self):
        import film_caption_geometry as geo
        data, ids, samples, rows = self.fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root/'source.mp4'; original.write_bytes(b'original')
            proxy = root/'proxy.mp4'; proxy.write_bytes(b'proxy')
            data['source'].update(path=str(original), sha256=f.file_hash(original))
            decoded = {**data['source'], 'path': str(proxy), 'sha256': f.file_hash(proxy)}
            def ensure(folder, source, frames, available):
                self.assertEqual(source, decoded)
                available.update({n: [r for r in rows if r['frame'] == n] for n in frames})
            def retry(root, detections, samples, received, strict, positioned, lanes):
                self.assertEqual(received['source'], decoded)
                return positioned, []
            with patch.object(f, 'load_job', return_value=(root, data)), \
                    patch.object(c, 'ocr_source', return_value=decoded), \
                    patch.object(c, 'ensure_frames', side_effect=ensure), \
                    patch.object(geo, 'retry_positions', side_effect=retry), patch.object(c, 'write_review'):
                rects, receipt = c.resolve('test', ids)
            spec = f.read_json(receipt['report'])['spec']
            self.assertEqual(spec['source'], data['source'])
            self.assertEqual(spec['detection_source'], decoded)
            self.assertEqual(set(rects), set(ids))


    def test_seven_rows_match_with_one_missing_character_and_compact_padding(self):
        source, samples, rows = self.block_fixture(7, explicit=True)
        for row in rows:
            if row['bbox']['y'] == 900+4*52:
                row['text'] = row['text'][1:]
        result = c.select_captions(rows, samples, source)
        self.assertTrue(result['complete'])
        self.assertEqual(result['rects']['line_001'], [390, 890, 200, 382])

    def test_stacked_rows_reject_wrong_column_gap_missing_row_or_frame(self):
        for reason in ('column', 'gap', 'missing', 'frame', 'height'):
            with self.subTest(reason=reason):
                source, samples, rows = self.block_fixture(7, explicit=True)
                if reason == 'missing':
                    rows = [r for r in rows if r['bbox']['y'] != 900+3*52]
                else:
                    for row in rows:
                        if row['bbox']['y'] == 900+3*52:
                            if reason == 'column':
                                row['bbox']['x'] += 300
                            elif reason == 'gap':
                                row['bbox']['y'] += 500
                            elif reason == 'height':
                                row['bbox']['height'] *= 2
                            else:
                                row['frame'] += 100
                self.assertIn('line_001', c.select_captions(rows, samples, source)['issues'])

    def test_stacked_duplicate_blocks_are_ambiguous(self):
        source, samples, rows = self.block_fixture()
        others = copy.deepcopy(rows)
        for row in others:
            row['bbox']['x'] += 300
        result = c.select_captions(rows+others, samples, source)
        self.assertTrue(result['evidence']['line_001']['ambiguous'])
        self.assertFalse(result['complete'])

    def test_emoji_does_not_block_exact_han_position_or_change_source(self):
        from film_auto_subtitle_rect import match_samples
        source, samples, rows = self.block_fixture(1)
        for sample in samples:
            sample['text'] = '\u8292\u679c\U0001f96d'
        for row in rows:
            row['text'] = '\u8292\u679c'
        before = copy.deepcopy((samples, rows))
        result = c.select_captions(rows, samples, source)
        self.assertTrue(result['complete'])
        self.assertTrue(all(m['position_emoji_ignored'] and m['text'] == samples[0]['text']
                            for m in result['evidence']['line_001']['matches']))
        self.assertEqual((samples, rows), before)
        self.assertFalse(match_samples(rows, samples, allow_short=True)['matches'])
        self.assertFalse(c.select_captions(rows[:1], samples, source)['complete'])

    def test_short_text_keeps_digits_letters_and_operators(self):
        source, samples, rows = self.block_fixture(1)
        for row in rows:
            row['text'] = '\u8292\u679c'
        for suffix in ('2', 'A', '+', '\u5143'):
            for sample in samples:
                sample['text'] = '\u8292\u679c'+suffix+'\U0001f96d'
            self.assertFalse(c.select_captions(rows, samples, source)['complete'], suffix)

    def variant_fixture(self, observed='\u56de\u6765\u4f60\u90c1\u95f7'):
        data, ids, samples, rows = self.fixture()
        for sample, row in zip(samples[:3], rows[:3]):
            sample['text'] = '\u56de\u6765\u4f60\u90fd\u95f7'
            row['text'] = observed
        return data, ids, samples, rows

    def test_position_variant_80_percent_with_consensus_and_source_unchanged(self):
        from film_auto_subtitle_rect import match_samples
        data, ids, samples, rows = self.variant_fixture()
        before = copy.deepcopy((data, samples, rows))
        report = c.select_captions(rows, samples, data['source'])
        self.assertTrue(report['complete'])
        hits = report['evidence'][ids[0]]['matches']
        self.assertEqual(len(hits), 3)
        self.assertTrue(all(m['position_only_fallback'] and m['similarity'] == .8 for m in hits))
        self.assertEqual(match_samples(rows, samples[:3], allow_short=True)['matches'], [])
        self.assertEqual((data, samples, rows), before)

    def test_position_variant_70_percent_boundary(self):
        data, ids, samples, rows = self.variant_fixture()
        for sample, row in zip(samples[:3], rows[:3]):
            sample['text'] = '\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341'
            row['text'] = '\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u7532\u4e59\u4e19'
        self.assertTrue(c.select_captions(rows, samples, data['source'])['complete'])
        for row in rows[:3]:
            row['text'] = '\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e01\u7532\u4e59\u4e19'
        self.assertIn(ids[0], c.select_captions(rows, samples, data['source'])['issues'])

    def test_position_variant_rejects_low_confidence_ambiguity_motion_and_inconsistent_text(self):
        for variant in ('weak', 'competing', 'moving', 'changing', 'contaminated'):
            data, ids, samples, rows = self.variant_fixture()
            if variant == 'weak':
                for row in rows[:3]:
                    row['confidence'] = .94
            elif variant == 'competing':
                other = copy.deepcopy(rows[0]); other['bbox']['y'] = 100; rows.append(other)
            elif variant == 'moving':
                rows[0]['bbox']['y'] -= 100
            elif variant == 'changing':
                rows[0]['text'] = '\u56de\u6765\u6211\u90fd\u95f7'
            else:
                for row in rows[:3]:
                    row['text'] += 'AB'
            report = c.select_captions(rows, samples, data['source'])
            self.assertIn(ids[0], report['issues'], variant)

    def test_strict_matches_take_priority_over_relaxed_candidate_elsewhere(self):
        data, ids, samples, rows = self.variant_fixture()
        for row, sample in zip(rows[:3], samples[:3]):
            other = copy.deepcopy(row); other['bbox']['y'] = 100; rows.append(other)
            row['text'] = sample['text']
        report = c.select_captions(rows, samples, data['source'])
        self.assertTrue(report['complete'])
        self.assertTrue(all(not m.get('position_only_fallback') for m in report['evidence'][ids[0]]['matches']))

    def fixture(self):
        source = dict(width=1920, height=1080, fps='30/1', frames=180, duration=6.0, video_start=0)
        data = {'source': source, 'lines': [
            dict(id='line_001', start=0, end=2, original='\u5c0f\u732b\u4f60\u957f\u7684\u8fd8\u4e0d\u9519\u561b'),
            dict(id='line_002', start=3, end=5, original='\u4e3a\u4ec0\u4e48\u8981\u6b3a\u8d1f\u6211')]}
        ids = [r['id'] for r in data['lines']]
        samples = c.samples_for(data, ids)
        boxes = [dict(x=666, y=904, width=592, height=63), dict(x=1207, y=808, width=558, height=81)]
        rows = [dict(frame=s['frame'], text=s['text'], confidence=.98,
                     bbox=copy.deepcopy(boxes[ids.index(s['id'])])) for s in samples]
        return data, ids, samples, rows

    def test_each_caption_stable_but_global_region_unsafe(self):
        data, ids, samples, rows = self.fixture()
        before = copy.deepcopy(rows)
        report = c.select_captions(rows, samples, data['source'])
        self.assertTrue(report['complete'])
        self.assertEqual(report['rects'], {ids[0]: [653, 891, 618, 89], ids[1]: [1190, 791, 592, 115]})
        self.assertEqual(rows, before)
        self.assertIsNone(select_region(rows, samples, data['source'])['rect'])

    def test_requires_two_distinct_matching_frames(self):
        data, ids, samples, rows = self.fixture()
        report = c.select_captions(rows[1:], samples, data['source'])
        self.assertTrue(report['complete'])
        report = c.select_captions(rows[2:], samples, data['source'])
        self.assertEqual(set(report['issues']), {ids[0]})
        self.assertNotIn(ids[0], report['rects'])
        self.assertIn('two matching frames', report['issues'][ids[0]])

    def test_motion_ambiguity_and_outside_frame_are_not_widened(self):
        for variant in ('motion', 'duplicate', 'outside'):
            data, ids, samples, rows = self.fixture()
            if variant == 'motion':
                rows[0]['bbox']['x'] += 200
            elif variant == 'duplicate':
                other = copy.deepcopy(rows[0]); other['bbox']['y'] = 100; rows.append(other)
            else:
                rows[0]['bbox']['x'] = 1900
            report = c.select_captions(rows, samples, data['source'])
            self.assertFalse(report['complete'], variant)
            self.assertNotIn(ids[0], report['rects'])
            self.assertIn(ids[1], report['rects'])

    def test_short_text_exact_matches_and_padding_stays_in_frame(self):
        data, ids, samples, rows = self.fixture()
        for sample, row in zip(samples[:3], rows[:3]):
            sample['text'] = row['text'] = '\u4f60\u597d'
        for row in rows[3:]:
            row['bbox'] = dict(x=1, y=1, width=558, height=81)
        report = c.select_captions(rows, samples, data['source'])
        self.assertTrue(report['complete'])
        self.assertIn(ids[0], report['rects'])
        self.assertEqual(report['rects'][ids[1]][:2], [0, 0])

    def test_one_character_high_confidence_and_legacy_matching_unchanged(self):
        from film_auto_subtitle_rect import match_samples
        data, ids, samples, rows = self.fixture()
        for sample, row, confidence in zip(samples[:3], rows[:3], (.946, .983, .973)):
            sample['text'] = row['text'] = '\u54ce'
            row['confidence'] = confidence
        report = c.select_captions(rows, samples, data['source'])
        self.assertTrue(report['complete'])
        self.assertEqual(report['evidence'][ids[0]]['matched_frames'], [s['frame'] for s in samples[:3]])
        self.assertTrue(report['evidence'][ids[0]]['matches'][0]['position_literal'])
        self.assertEqual(match_samples(rows, samples[:3])['matches'], [])

    def test_short_text_rejects_noise_substrings_and_wrong_character(self):
        for observed in ('\u4f60\u597d\u554a', '\u4ed6\u597d', 'A\u4f60\u597d', '\u4f60\u597d0'):
            data, ids, samples, rows = self.fixture()
            for sample, row in zip(samples[:3], rows[:3]):
                sample['text'] = '\u4f60\u597d'
                row['text'] = observed
            report = c.select_captions(rows, samples, data['source'])
            self.assertIn('Fewer than two', report['issues'][ids[0]], observed)
            self.assertEqual(report['evidence'][ids[0]]['matches'], [])

    def test_short_text_punctuation_allowed_but_ambiguity_still_blocks(self):
        data, ids, samples, rows = self.fixture()
        for sample, row in zip(samples[:3], rows[:3]):
            sample['text'], row['text'] = '\u8001\u677f\uff01', '\u8001 \u677f'
        self.assertTrue(c.select_captions(rows, samples, data['source'])['complete'])
        other = copy.deepcopy(rows[0]); other['bbox']['y'] = 200; rows.append(other)
        self.assertIn('multiple positions', c.select_captions(rows, samples, data['source'])['issues'][ids[0]])

    def test_short_text_one_match_stays_blocked_and_recovery_is_bounded(self):
        data, ids, samples, rows = self.fixture()
        for sample, row in zip(samples[:3], rows[:3]):
            sample['text'] = row['text'] = '\u54ce'
        rows[1]['confidence'] = rows[2]['confidence'] = .79
        report = c.select_captions(rows, samples, data['source'])
        self.assertIn('Fewer than two', report['issues'][ids[0]])
        extra = c.recovery_samples(data, samples, report)
        self.assertEqual(len(extra), 4)
        self.assertEqual({s['id'] for s in extra}, {ids[0]})

    def test_missing_matches_not_reported_as_clipped_geometry(self):
        from film_auto_subtitle_rect import stable_region
        data, ids, samples, _ = self.fixture()
        report = c.select_captions([], samples, data['source'])
        self.assertTrue(all('Fewer than two' in message for message in report['issues'].values()))
        raw = stable_region({'matches': [], 'rect': None}, data['source'])
        self.assertIn('No matching OCR', raw['issue'])

    def test_sample_caption_timing_even_when_dub_disabled(self):
        data, ids, _, _ = self.fixture()
        data['lines'][0].update(dub=False, caption_start=1, caption_end=1.1)
        samples = c.samples_for(data, [ids[0]])
        self.assertTrue(all(30 <= s['frame'] < 33 for s in samples))
        self.assertEqual({s['id'] for s in samples}, {ids[0]})
        with self.assertRaises(ValueError):
            c.samples_for(data, [ids[0], ids[0]])

    def test_recovery_samples_only_unconfirmed_caption_near_its_match(self):
        data, ids, samples, rows = self.fixture()
        rows = [rows[0], *rows[3:]]
        initial = c.select_captions(rows, samples, data['source'])
        before = copy.deepcopy(data)
        extra = c.recovery_samples(data, samples, initial)
        self.assertEqual({s['id'] for s in extra}, {ids[0]})
        anchor = samples[0]['frame']
        self.assertEqual([s['frame'] for s in extra], [anchor-4, anchor-2, anchor+2, anchor+4])
        additions = [{**copy.deepcopy(rows[0]), 'frame': s['frame']} for s in extra]
        final = c.select_captions([*rows, *additions], [*samples, *extra], data['source'])
        self.assertTrue(final['complete'])
        self.assertEqual(final['rects'][ids[0]], [653, 891, 618, 89])
        self.assertEqual(data, before)

    def test_recovery_does_not_relax_threshold_or_borrow_neighbor_caption(self):
        data, ids, samples, rows = self.fixture()
        rows = [rows[0], *rows[3:]]
        initial = c.select_captions(rows, samples, data['source'])
        extra = c.recovery_samples(data, samples, initial)
        # Nearby frames contain a different cue: no accepted position or timing guess.
        additions = [{**copy.deepcopy(rows[-1]), 'frame': s['frame']} for s in extra]
        result = c.select_captions([*rows, *additions], [*samples, *extra], data['source'])
        self.assertIn(ids[0], result['issues'])
        self.assertNotIn(ids[0], result['rects'])
        # Even matching text must have stable geometry across recovery frames.
        additions = [{**copy.deepcopy(rows[0]), 'frame': s['frame']} for s in extra]
        additions[0]['bbox']['y'] -= 100
        result = c.select_captions([*rows, *additions], [*samples, *extra], data['source'])
        self.assertIn(ids[0], result['issues'])

    def test_no_recovery_for_zero_matches_ambiguity_or_already_moving_caption(self):
        for variant in ('missing', 'ambiguous', 'moving'):
            data, ids, samples, rows = self.fixture()
            if variant == 'missing':
                rows = rows[3:]
            elif variant == 'ambiguous':
                other = copy.deepcopy(rows[0]); other['bbox']['y'] = 100
                rows = [rows[0], other, *rows[3:]]
            else:
                rows[0]['bbox']['y'] -= 100
            initial = c.select_captions(rows, samples, data['source'])
            self.assertEqual(c.recovery_samples(data, samples, initial), [], variant)

    def test_recovery_never_samples_outside_caption_or_video(self):
        data, ids, _, _ = self.fixture()
        data['lines'][0].update(caption_start=0, caption_end=.1)
        samples = [{'id': ids[0], 'text': data['lines'][0]['original'], 'frame': 0}]
        rows = [dict(frame=0, text=samples[0]['text'], confidence=.99,
                     bbox=dict(x=700, y=900, width=400, height=60))]
        initial = c.select_captions(rows, samples, data['source'])
        extra = c.recovery_samples(data, samples, initial)
        self.assertEqual([s['frame'] for s in extra], [2])

    def test_recovery_probe_cache_and_warning_without_source_edits(self):
        import film_ocr
        import film_subtitle_lanes
        data, ids, samples, rows = self.fixture()
        rows = [rows[0], *rows[3:]]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root/'source.mp4'; video.write_bytes(b'fixture')
            data['source'].update(path=str(video), sha256=f.file_hash(video))
            before = copy.deepcopy(data)
            old = root/'subtitle-regions/previous'; old.mkdir(parents=True)
            f.atomic_json(old/'regions.json', {'spec': {'source': data['source'],
                'worker_revision': f.file_hash(Path(film_subtitle_lanes.__file__))}})
            f.atomic_json(old/'ocr.json', {'source': data['source'],
                'sampled_frames': [s['frame'] for s in samples], 'detections': rows})
            old_hashes = {p.name: f.file_hash(p) for p in old.iterdir()}
            probe = {'streams': [dict(codec_type='video', avg_frame_rate='30/1', r_frame_rate='30/1')]}

            def worker(command, cuda):
                out = Path(command[-1]); manifest = f.read_json(out/'manifest.json')
                self.assertEqual(manifest['sampled_frames'], [8, 10, 14, 16])
                detections = [{**copy.deepcopy(rows[0]), 'frame': frame} for frame in manifest['sampled_frames']]
                f.atomic_json(out/'report.json', {**manifest, 'detections': detections})

            with patch.object(f, 'load_job', return_value=(root, data)), patch.object(f, 'probe', return_value=probe), \
                    patch.object(film_ocr, 'DEFAULT_PYTHON', video), \
                    patch.object(film_ocr, 'run_paddle', side_effect=worker) as run, patch.object(f, 'ffmpeg'):
                rects, receipt = c.resolve('example', ids)
                self.assertEqual(len(rects), 2)
                report = f.read_json(receipt['report'])
                self.assertEqual(set(report['warnings']), {ids[0]})
                self.assertEqual(len(report['recovery_samples']), 4)
                self.assertEqual(c.resolve('example', ids), (rects, receipt))
                self.assertEqual(run.call_count, 1)
                self.assertEqual(data, before)
                self.assertEqual({p.name: f.file_hash(p) for p in old.iterdir()}, old_hashes)

    def test_cached_raw_frames_reused_but_changed_source_rejected(self):
        import film_ocr
        import film_subtitle_lanes
        data, ids, samples, rows = self.fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root/'source.mp4'; video.write_bytes(b'source fixture')
            data['source'].update(path=str(video), sha256=f.file_hash(video))
            old = root/'subtitle-rect-auto/old'; old.mkdir(parents=True)
            spec = {'source': data['source'], 'worker_revision': f.file_hash(Path(film_subtitle_lanes.__file__))}
            f.atomic_json(old/'region.json', {'spec': spec})
            f.atomic_json(old/'report.json', {'source': data['source'], 'sampled_frames': [rows[0]['frame']],
                                            'detections': rows[:1]})
            probe = {'streams': [dict(codec_type='video', avg_frame_rate='30/1', r_frame_rate='30/1')]}

            def worker(command, cuda):
                if Path(command[-1]).suffix == '.json':
                    manifest = f.read_json(command[command.index('--manifest')+1])
                    f.atomic_json(command[-1], {'spec': manifest, 'signature': f.digest(manifest),
                        'results': [{'id': t['id'], 'frame': t['frame'], 'detections': []} for t in manifest['tasks']]})
                    return
                out = Path(command[-1]); manifest = f.read_json(out/'manifest.json')
                self.assertEqual(len(manifest['sampled_frames']), 5)
                f.atomic_json(out/'report.json', {**manifest, 'detections': rows[1:]})

            with patch.object(f, 'load_job', return_value=(root, data)), patch.object(f, 'probe', return_value=probe), \
                    patch.object(film_ocr, 'DEFAULT_PYTHON', video), \
                    patch.object(film_ocr, 'run_paddle', side_effect=worker) as run, patch.object(f, 'ffmpeg'):
                rects, receipt = c.resolve('example', ids)
                self.assertEqual(len(rects), 2)
                self.assertEqual(c.resolve('example', ids), (rects, receipt))
                self.assertEqual(run.call_count, 1)
                data['lines'][0]['original'] = '\u5b8c\u5168\u4e0d\u540c\u6587\u5b57'
                with self.assertRaisesRegex(ValueError, 'need review'):
                    c.resolve('example', ids)
                self.assertEqual(run.call_count, 3)
                video.write_bytes(b'changed source')
                with self.assertRaisesRegex(ValueError, 'Source video changed'):
                    c.resolve('example', ids)


if __name__ == '__main__':
    unittest.main()
