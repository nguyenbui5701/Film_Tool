import copy
from pathlib import Path
import tempfile
import unittest

import filmdub as f
import film_confirmed_lane as lane
import film_subtitle_style as style
from test_film_confirmed_lane import evidence, item


class TemporalLaneTests(unittest.TestCase):
    def model(self):
        e = evidence()
        e['neighbors'] = []
        e['lane']['center_y'] = 964
        e['temporal_anchors'] = [
            {'frame': 700, 'center_y': 933, 'median_text_height': 80},
            {'frame': 3502, 'center_y': 933, 'median_text_height': 80},
            {'frame': 7004, 'center_y': 993, 'median_text_height': 78}]
        return e

    def test_early_chinese_uses_local_row_not_whole_video_median(self):
        e = self.model()
        chinese = item('a', '\u4f60\u597d\u4e16\u754c', 760, 22, 400, 82, start=360, end=392)
        korean = item('b', '\u4eba', 870, 126, 100, 55, start=360, end=392)
        original = copy.deepcopy([chinese, korean])
        _, rows, _, _ = lane.classify(original, 1920, 30, e)
        self.assertEqual(rows[0]['status'], 'subtitle')
        self.assertNotEqual(rows[1]['status'], 'subtitle')
        self.assertEqual(original, [chinese, korean])

    def test_position_change_is_not_interpolated(self):
        e = self.model()
        self.assertEqual(lane.lane_at_frame(e, 5000, 30), e['lane'])
        self.assertEqual(lane.lane_at_frame(e, 7004, 30)['center_y'], 993)
        self.assertEqual(lane.lane_at_frame(e, 2500, 30)['center_y'], 933)
        self.assertEqual(lane.lane_at_frame(e, 50000, 30), e['lane'])

    def paired_rows(self):
        rows = []
        for i, word in enumerate(('\u7532', '\u4e59', '\u4e19')):
            a, b = 1000+100*i, 1059+100*i
            rows += [item(f'upper_{i}', '\u4f60\u597d\u4e16\u754c'+word, 760, 22, 400, 82, start=a, end=b),
                     item(f'lower_{i}', '\u4e0d', 850, 128, 200, 50, start=a, end=b)]
        return rows

    def test_hallucinated_han_in_recurring_lower_row_is_not_chinese_dialogue(self):
        _, rows, _, _ = lane.classify(self.paired_rows(), 1920, 30, self.model())
        self.assertTrue(all(r['status'] == 'subtitle' for r in rows[::2]))
        self.assertTrue(all(r['status'] == 'other-subtitle' for r in rows[1::2]))
        self.assertEqual(len(rows[1]['other_row_witness_ids']), 3)

    def test_nearby_label_or_repeated_single_turn_cannot_confirm_another_row(self):
        for variant in ('one_turn', 'same_text', 'different_time', 'colored', 'overlapping_glyphs'):
            rows = self.paired_rows()
            if variant == 'one_turn': rows = rows[:2]
            elif variant == 'same_text':
                for r in rows[::2]: r['text'] = rows[0]['text']
            elif variant == 'different_time':
                for r in rows[1::2]:
                    r['segment']['first_visible_frame'] += 5000
                    r['segment']['last_visible_frame'] += 5000
            elif variant == 'colored':
                for r in rows[1::2]: r['visual'] = 'colored'
            else:
                for r in rows[1::2]: r['cy'] = 981
            with self.subTest(variant=variant):
                actual = lane.classify(rows, 1920, 30, self.model())[1]
                self.assertTrue(all(r['status'] != 'other-subtitle' for r in actual[1::2]))

    def test_mixed_two_row_bbox_stays_review(self):
        r = item('mixed', '\u4f60\u597d\u4e16\u754c', 450, 0, 1000, 182, start=1689, end=1753)
        self.assertEqual(lane.classify([r], 1920, 30, self.model())[1][0]['status'], 'review')

    def test_short_repeated_caption_coalesces_without_discarding_evidence(self):
        from film_ocr import convert_timeline
        rows = [item(f'ocr_{i}', '\u4f60\u597d\u4e16\u754c', 760, 22, 400, 82,
                     start=360+4*i, end=363+4*i) for i in range(8)]
        _, classified, groups, _ = lane.classify(rows, 1920, 30, self.model())
        raw = {'type': 'chinese-ocr-localization-timeline-v1', 'analysis': {},
               'video': dict(width=1920, height=182, total_frames=9000, frame_rate=30),
               'segments': [r['segment'] for r in rows]}
        report = dict(signature='new', confirmed_lane=self.model(), items=classified, caption_groups=groups)
        kept, _, pending = style.apply_decisions(raw, report)
        source = dict(width=1920, height=1080, fps='30/1', frames=9000, duration=300, sha256='x', video_start=0)
        converted, _ = convert_timeline(kept, {'source': source, 'lines': []}, [0,870,1920,182], 9000)
        self.assertEqual(pending, [])
        self.assertEqual(len(converted), 1)
        self.assertEqual(len(converted[0]['ocr_segment_ids']), 8)

    def test_anchor_selection_rejects_foreign_mixed_and_unobserved_boxes(self):
        box = dict(x=700, y=890, width=500, height=80)
        report = {'source': {'width': 1920}, 'detections': []}
        for frame in (100, 200, 300):
            report['detections'].append(dict(frame=frame, text='\u4f60\u597d\u4e16\u754c', confidence=.99, bbox=box))
        l = dict(center_y=964, median_text_height=78, glyph_bounds=[887,1036], observed_frames=[100,200,300,400,500])
        report['detections'] += [dict(frame=400, text='Xu \u4f60\u597d\u4e16\u754c', confidence=.99, bbox=box),
                                dict(frame=500, text='\u4eba', confidence=.99, bbox=box),
                                dict(frame=600, text='\u4f60\u597d\u4e16\u754c', confidence=.99, bbox=box)]
        self.assertEqual([a['frame'] for a in lane.temporal_anchors(report, l)], [100,200,300])


class CachedAppearanceTests(unittest.TestCase):
    def fixture(self, root):
        old_dir = root/'subtitle-style-old'
        old_dir.mkdir()
        (old_dir/'crop.jpg').write_bytes(b'image fixture')
        e = evidence()
        rows = [item('a', '\u4f60\u597d', 850, 22, 200, 82)]
        for s in rows[0]['samples']:
            s['preview'] = 'crop.jpg'
        raw = {'segments': [rows[0]['segment']]}
        source = {'fps': '30/1', 'width': 1920, 'sha256': 'source'}
        old = {'source': source, 'roi': [0,870,1920,126], 'items': rows, 'confirmed_lane': e,
               'appearance_version': style.APPEARANCE_VERSION, 'signature': 'old'}
        f.atomic_json(old_dir/'report.json', old)
        f.atomic_json(old_dir/'decisions.reviewed.json', {'signature': 'old', 'decisions': {'a': 'screen-text'}})
        output = root/'subtitle-style-new'; output.mkdir()
        manifest = {'source': source, 'roi': old['roi'], 'confirmed_lane': copy.deepcopy(e), 'signature': 'new'}
        return raw, manifest, output, old_dir

    def test_cache_reclassifies_and_keeps_old_decisions_untouched(self):
        with tempfile.TemporaryDirectory() as name:
            raw, manifest, output, old = self.fixture(Path(name))
            hashes = {p.name: f.file_hash(p) for p in old.iterdir()}
            self.assertTrue(style.reuse_appearance(raw, manifest, output))
            self.assertEqual(f.read_json(output/'report.json')['signature'], 'new')
            self.assertFalse((output/'decisions.reviewed.json').exists())
            self.assertEqual(hashes, {p.name: f.file_hash(p) for p in old.iterdir()})
            with self.assertRaisesRegex(ValueError, 'different OCR'):
                style.apply_decisions(raw, f.read_json(output/'report.json'), f.read_json(old/'decisions.reviewed.json'))

    def test_cache_rejects_changed_input_geometry_source_or_missing_images(self):
        for change in ('raw', 'roi', 'source', 'lane', 'image'):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as name:
                raw, m, out, old = self.fixture(Path(name))
                if change == 'raw': raw['segments'][0]['text'] = 'changed'
                elif change == 'roi': m['roi'][1] += 1
                elif change == 'source': m['source'] = {**m['source'], 'sha256': 'changed'}
                elif change == 'lane': m['confirmed_lane']['lane']['center_y'] += 1
                else: (old/'crop.jpg').unlink()
                self.assertFalse(style.reuse_appearance(raw, m, out))


if __name__ == '__main__':
    unittest.main()
