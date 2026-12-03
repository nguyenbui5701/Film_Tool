import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch as mock_patch

import filmdub as f
import film_ocr_repairs as r


def fixture():
    def line(key, start, end, text, vi):
        return {'id': key, 'start': start, 'end': end, 'original': text, 'spoken_vi': vi,
                'subtitle_vi': vi, 'direction': '', 'speaker': 'narrator', 'dub': True,
                'caption_start': start, 'caption_end': end, 'chosen_take': None,
                'take_approval': 'old', 'take_auto_selection': {'script': 'old'},
                'ocr_segment_ids': [key], 'ocr_raw_texts': [text]}
    data = {'type': 'filmdub-dialogue-v1', 'language': 'zh',
            'source': {'duration': 10, 'frames': 600, 'fps': '60/1', 'video_start': 0, 'sha256': 'source'},
            'lines': [line('a', 1, 1.1, 'bad', 'Wrong'), line('b', 1.1, 2, 'good', 'Right'),
                      line('c', 3, 4, 'other', 'Other')],
            'cast': {'narrator': {'engine': 'vieneu', 'voice': 'preset'}},
            'background': {'path': 'background.wav', 'approved': True},
            'approved_script': 'old', 'approved_audition': 'old', 'translation_import': {'old': True}}
    review = {'source': data['source'], 'script': f.script_signature(data), 'windows': [
        {'window': {'id': 'w', 'first_frame': 30, 'end_frame': 150, 'line_ids': ['a', 'b']},
         'observed_runs': []}]}
    patch = {'type': 'filmdub-ocr-repairs-v1', 'dialogue_digest': f.digest(data), 'review_digest': f.digest(review),
             'operations': [{'ids': ['a', 'b'], 'window_id': 'w', 'first_frame': 60, 'end_frame': 120,
                             'original': 'good', 'translation_from': 'b', 'reason': 'direct OCR and image'}]}
    return data, review, patch


def catalog_for(root, data):
    catalog = {}
    (root/'takes').mkdir()
    for row in data['lines']:
        spec = f.synthesis_spec(row, 'vieneu', 'preset', 1)
        key = row['id']+'-'+f.digest(spec)[:20]
        path = root/'takes'/(key+'.wav')
        path.write_bytes(row['spoken_vi'].encode())
        catalog[key] = {'key': key, 'line_id': row['id'], 'spec': spec, 'path': str(path.relative_to(root)),
                        'sha256': f.file_hash(path), 'duration': .5}
        row['chosen_take'] = key
    return catalog


class RepairTests(unittest.TestCase):
    def test_merge_preserves_ids_and_clears_approvals_without_mutating_input(self):
        data, review, patch = fixture()
        before = copy.deepcopy(data)
        after, donors, changes = r.repaired_dialogue(data, patch, review)
        self.assertEqual([x['id'] for x in after['lines']], ['a', 'c'])
        self.assertEqual(after['lines'][0]['spoken_vi'], 'Right')
        self.assertEqual(after['lines'][0]['ocr_segment_ids'], ['a', 'b'])
        self.assertEqual(donors, {'a': 'b'})
        self.assertEqual(after['background'], data['background'])
        self.assertIsNone(after['approved_audition'])
        self.assertNotIn('take_approval', after['lines'][1])
        self.assertNotIn('translation_import', after)
        self.assertEqual(data, before)

    def test_stale_dialogue_and_evidence_are_rejected(self):
        for what in ('data', 'review'):
            data, review, patch = fixture()
            (data if what == 'data' else review)['changed'] = True
            with self.assertRaisesRegex(ValueError, 'changed'):
                r.repaired_dialogue(data, patch, review)

    def test_duplicate_or_overlapping_or_outside_repairs_fail(self):
        for case in ('duplicate', 'overlap', 'outside', 'donor'):
            data, review, patch = fixture()
            if case == 'duplicate':
                patch['operations'] *= 2
            elif case == 'overlap':
                data['lines'][2].update(start=1.5, end=1.8)
                patch['dialogue_digest'] = f.digest(data)
                review['script'] = f.script_signature(data)
                patch['review_digest'] = f.digest(review)
            elif case == 'outside':
                patch['operations'][0]['end_frame'] = 200
            else:
                patch['operations'][0]['translation_from'] = 'c'
            with self.subTest(case=case), self.assertRaises(ValueError):
                r.repaired_dialogue(data, patch, review)

    def test_changed_wording_requires_new_take_and_same_spec_reuses_donor(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data, review, patch = fixture()
            cat = catalog_for(root, data)
            patch['dialogue_digest'] = f.digest(data)
            after, donors, _ = r.repaired_dialogue(data, patch, review)
            catalog, transfers, pending = r.prepare_reuse(root, data, after, donors, cat)
            self.assertEqual(pending, [])
            self.assertEqual(len(transfers), 1)
            alias = catalog[after['lines'][0]['chosen_take']]
            self.assertEqual(alias['line_id'], 'a')
            self.assertEqual(alias['sha256'], cat[data['lines'][1]['chosen_take']]['sha256'])
            after['lines'][0]['spoken_vi'] = 'New wording'
            _, _, pending = r.prepare_reuse(root, data, after, donors, cat)
            self.assertEqual(pending, ['a'])

    def test_corrupted_wav_is_not_reused(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data, review, patch = fixture()
            cat = catalog_for(root, data)
            patch['dialogue_digest'] = f.digest(data)
            after, donors, _ = r.repaired_dialogue(data, patch, review)
            (root/cat[data['lines'][1]['chosen_take']]['path']).write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'modified'):
                r.prepare_reuse(root, data, after, donors, cat)

    def test_apply_keeps_backup_original_wavs_and_valid_new_selection(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data, review, patch = fixture()
            cat = catalog_for(root, data)
            patch['dialogue_digest'] = f.digest(data)
            after, donors, _ = r.repaired_dialogue(data, patch, review)
            catalog, transfers, _ = r.prepare_reuse(root, data, after, donors, cat)
            f.atomic_json(root/'dialogue.json', data)
            f.atomic_json(root/'takes.json', cat)
            backup = r.commit(root, data, after, cat, catalog, transfers, patch)
            self.assertEqual(f.read_json(backup/'dialogue.json'), data)
            self.assertEqual(f.read_json(root/'dialogue.json'), after)
            self.assertTrue(all((root/x['path']).exists() for x in cat.values()))
            f.checked_take(root, after, after['lines'][0], after['lines'][0]['chosen_take'])

    def test_publish_failure_rolls_back_json(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data, review, patch = fixture()
            cat = catalog_for(root, data)
            patch['dialogue_digest'] = f.digest(data)
            after, donors, _ = r.repaired_dialogue(data, patch, review)
            catalog, transfers, _ = r.prepare_reuse(root, data, after, donors, cat)
            f.atomic_json(root/'dialogue.json', data)
            f.atomic_json(root/'takes.json', cat)
            write = f.atomic_json
            failed = []
            def fail_once(path, value):
                if Path(path) == root/'dialogue.json' and value == after and not failed:
                    failed.append(True)
                    raise OSError('fixture failure')
                write(path, value)
            with mock_patch.object(f, 'atomic_json', side_effect=fail_once), self.assertRaises(OSError):
                r.commit(root, data, after, cat, catalog, transfers, patch)
            self.assertEqual(f.read_json(root/'dialogue.json'), data)
            self.assertEqual(f.records(root), cat)

    def test_concurrent_job_change_blocks_apply(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data, _, patch = fixture()
            f.atomic_json(root/'dialogue.json', {**data, 'changed': True})
            with self.assertRaisesRegex(ValueError, 'changed'):
                r.commit(root, data, data, {}, {}, [], patch)


if __name__ == '__main__':
    unittest.main()
