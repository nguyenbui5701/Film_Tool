import copy
import unittest

from film_caption_cleanup import clean_centered_captions
from film_ocr import canonical_captions, merge_caption_rows


def row(text, start, end, x=760, width=400, y=950, height=80, sid=None):
    return {'original': text, 'start': start, 'end': end,
            'caption_start': start, 'caption_end': end,
            'caption_bbox': dict(x=x, y=y, width=width, height=height),
            'ocr_confidence': 'high', 'ocr_segment_ids': [sid or str(start)+text],
            'ocr_raw_texts': [text]}


def anchors():
    return [row('caption'+str(i), 50+i*3, 51+i*3) for i in range(24)]


class CleanupTests(unittest.TestCase):
    def clean(self, rows):
        return clean_centered_captions(anchors()+rows, 60, 1920)

    def test_low_evidence_layout_is_unchanged(self):
        rows = [row('one', 0, 1), row('two', 0, 1, x=20)]
        result, excluded, repairs, model = clean_centered_captions(rows, 60, 1920)
        self.assertEqual(result, rows)
        self.assertEqual(excluded, [])
        self.assertIsNone(model)

    def test_staggered_fragments_retain_last_name_with_companion_gap(self):
        rows = [row('long sentence', 0, 1.57, x=552, width=681),
                row('name', 0, 1.05, x=1187, width=181),
                row('name', 1.183333, 1.47, x=1187, width=181)]
        before = copy.deepcopy(rows)
        kept, excluded, _, _ = self.clean(rows)
        kept = [r for r in kept if r['start'] < 5]
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]['original'], 'long sentence name')
        self.assertEqual(len(kept[0]['ocr_segment_ids']), 3)
        self.assertEqual(kept[0]['end'], 1.57)
        self.assertEqual(excluded, [])
        self.assertEqual(rows, before)

    def test_new_short_turn_is_not_contained_noise_or_bridged_over(self):
        rows = [row('previous caption', 0, 1),
                row('new?', .9666667, 1.0333333, x=900, width=120),
                row('previous caption', 1.0333333, 1.0666667)]
        kept, excluded, _, _ = self.clean(rows)
        kept = [r for r in kept if r['start'] < 5]
        self.assertEqual([r['original'] for r in kept], ['previous caption', 'new?', 'previous caption'])
        self.assertAlmostEqual(kept[0]['end'], kept[1]['start'])
        self.assertEqual(excluded, [])

    def test_background_sign_is_audited_not_joined_to_centered_caption(self):
        kept, excluded, _, _ = self.clean([
            row('spoken words', 0, 1), row('shop sign', 0, 1, x=1470, width=200)])
        self.assertIn('spoken words', [r['original'] for r in kept])
        self.assertEqual(excluded[0]['original'], 'shop sign')
        self.assertFalse(excluded[0]['dub'])

    def test_wrong_baseline_packet_is_not_a_spoken_caption(self):
        kept, excluded, _, _ = self.clean([
            row('spoken words', 0, 1), row('packet', 0, 1, x=850, width=220, y=1020, height=40)])
        self.assertEqual([r['original'] for r in excluded], ['packet'])

    def test_embedded_different_glyph_requires_wording_review(self):
        kept, excluded, repairs, _ = self.clean([
            row('A', 0, 1, x=920, width=80), row('B', .3, .3333333, x=921, width=80)])
        a = next(r for r in kept if r['original'] == 'A')
        self.assertEqual(a['source_review']['status'], 'needs_review')
        self.assertEqual(a['source_review']['alternatives'], ['A', 'B'])
        self.assertEqual(len(a['ocr_segment_ids']), 2)
        self.assertEqual(excluded, [])

    def test_whole_concurrent_conflicting_captions_are_not_discarded(self):
        kept, _, _, _ = self.clean([row('first caption', 0, 1), row('second caption', 0, 1)])
        self.assertEqual(len([r for r in kept if r['start'] < 5]), 2)

    def test_neighbor_full_caption_removes_duplicated_boundary_glyph(self):
        kept, _, _, _ = self.clean([
            row('abcdef', 0, .5, x=640, width=640),
            row('abc', .5, .65, x=640, width=340),
            row('Xdef', .5, .65, x=940, width=340)])
        kept, _ = canonical_captions(kept, 60)
        kept = [r for r in kept if r['start'] < 5]
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]['original'], 'abcdef')
        self.assertEqual(len(kept[0]['ocr_segment_ids']), 3)

    def test_conflicting_witness_does_not_rewrite_words(self):
        kept, _, _, _ = self.clean([
            row('abcYdef', 0, .5, x=640, width=640),
            row('abc', .5, .65, x=640, width=340),
            row('Xdef', .5, .65, x=940, width=340)])
        self.assertIn('abc Xdef', [r['original'] for r in kept])

    def test_source_review_survives_canonical_merge(self):
        a, b = row('same', 0, 1), row('same', 1, 2)
        b['source_review'] = {'status': 'needs_review', 'reason': 'crop boundary'}
        merge_caption_rows(a, b)
        self.assertEqual(a['source_review'], b['source_review'])


if __name__ == '__main__':
    unittest.main()
