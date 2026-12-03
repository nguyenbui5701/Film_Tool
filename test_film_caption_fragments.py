import copy
from pathlib import Path
import tempfile
import unittest

import filmdub as f
import film_caption_fragments as m
from film_ocr_repairs import prepare_reuse, commit
from test_film_ocr_repairs import fixture, catalog_for


def inputs():
    data, _, _ = fixture()
    for row in data['lines'][:2]:
        row.update(original='same', spoken_vi='Same', subtitle_vi='Same',
                   caption_bbox={'x': 100, 'y': 900, 'width': 200, 'height': 100})
    data['lines'][0].update(start=1, end=1.067)
    data['lines'][1].update(start=1.2, end=1.267)
    patch = {'type': 'filmdub-manual-caption-merge-v1', 'dialogue_digest': f.digest(data),
             'ids': ['a', 'b'], 'start': 1, 'end': 1.267, 'reason': 'Reviewed continuous subtitle'}
    return data, patch


class FragmentTests(unittest.TestCase):
    def test_warning_reports_short_repeat_without_editing(self):
        data, _ = inputs()
        before = copy.deepcopy(data)
        found = m.find_fragments(data)
        self.assertEqual(found[0]['ids'], ['a', 'b'])
        self.assertAlmostEqual(found[0]['gap_seconds'], .133)
        self.assertEqual(data, before)

    def test_different_lanes_long_gap_and_speakers_not_warned(self):
        for change in ('bbox', 'gap', 'speaker'):
            data, _ = inputs()
            b = data['lines'][1]
            if change == 'bbox':
                b['caption_bbox']['y'] = 600
            elif change == 'gap':
                b.update(start=2, end=2.1)
            else:
                b['speaker'] = 'other'
            self.assertFalse(m.find_fragments(data))

    def test_manual_merge_keeps_ids_provenance_and_invalidates_approval(self):
        data, patch = inputs()
        before = copy.deepcopy(data)
        after, donors, changes = m.merged_dialogue(data, patch)
        self.assertEqual([r['id'] for r in after['lines']], ['a', 'c'])
        self.assertEqual(after['lines'][0]['ocr_segment_ids'], ['a', 'b'])
        self.assertEqual(after['lines'][0]['spoken_vi'], 'Same')
        self.assertEqual(donors, {'a': 'a'})
        self.assertIsNone(after['approved_audition'])
        self.assertNotIn('take_approval', after['lines'][1])
        self.assertEqual(data, before)

    def test_rejects_stale_nonconsecutive_overlap_and_invalid_times(self):
        for case in ('stale', 'skip', 'duplicate', 'overlap', 'nan', 'negative'):
            data, patch = inputs()
            if case == 'stale':
                data['changed'] = True
            elif case == 'skip':
                patch['ids'] = ['a', 'c']
            elif case == 'duplicate':
                patch['ids'] = ['a', 'a']
            elif case == 'overlap':
                patch['end'] = 3.1
            elif case == 'nan':
                patch['end'] = float('nan')
            else:
                patch['start'] = -1
            with self.subTest(case=case), self.assertRaises(ValueError):
                m.merged_dialogue(data, patch)

    def test_different_translation_requires_explicit_wording(self):
        data, patch = inputs()
        data['lines'][1]['spoken_vi'] = 'Other'
        patch['dialogue_digest'] = f.digest(data)
        with self.assertRaisesRegex(ValueError, 'Translations differ'):
            m.merged_dialogue(data, patch)
        patch['spoken_vi'] = 'Reviewed'
        after, _, _ = m.merged_dialogue(data, patch)
        self.assertEqual(after['lines'][0]['subtitle_vi'], 'Reviewed')

    def test_reuse_backup_and_original_audio_preserved(self):
        data, patch = inputs()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            catalog = catalog_for(root, data)
            patch['dialogue_digest'] = f.digest(data)
            f.atomic_json(root/'dialogue.json', data)
            f.atomic_json(root/'takes.json', catalog)
            hashes = {p: f.file_hash(p) for p in (root/'takes').glob('*.wav')}
            after, donors, _ = m.merged_dialogue(data, patch)
            updated, transfers, pending = prepare_reuse(root, data, after, donors, catalog)
            self.assertFalse(pending)
            self.assertFalse(transfers)
            backup = commit(root, data, after, catalog, updated, transfers, patch)
            self.assertEqual(f.read_json(backup/'dialogue.json'), data)
            self.assertEqual(hashes, {p: f.file_hash(p) for p in hashes})
            self.assertEqual(len(f.read_json(root/'dialogue.json')['lines']), 2)


if __name__ == '__main__':
    unittest.main()
