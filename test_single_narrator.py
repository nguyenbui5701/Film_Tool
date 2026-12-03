import argparse
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import filmdub as f
import film_translation as translation
from test_filmdub import fixture


class SingleNarratorTests(unittest.TestCase):
    def test_assignment_preserves_content_and_excluded_labels(self):
        data = fixture()
        data['lines'].append({**copy.deepcopy(data['lines'][0]), 'id': 'label', 'dub': False})
        data['approved_script'] = data['approved_audition'] = 'old'
        data['lines'][0].update(chosen_take='old', take_approval='old', take_review_approval='old')
        before = copy.deepcopy(data)
        self.assertEqual(f.use_single_narrator(data), ['line_001'])
        row = data['lines'][0]
        self.assertEqual(row['speaker'], 'narrator')
        for key in ('id', 'original', 'spoken_vi', 'start', 'end', 'kind', 'direction', 'dub'):
            self.assertEqual(row[key], before['lines'][0][key])
        self.assertEqual(data['lines'][1], before['lines'][1])
        self.assertIsNone(row['chosen_take'])
        self.assertNotIn('take_review_approval', row)
        self.assertNotIn('take_approval', row)
        self.assertIsNone(data['approved_script'])
        self.assertIsNone(data['approved_audition'])
        self.assertEqual(data['cast']['narrator']['voice'], 'Tr\u00fac Ly')
        self.assertFalse(data['cast']['narrator']['rights_reviewed'])

    def test_idempotent_assignment_keeps_matching_takes(self):
        data = fixture()
        f.use_single_narrator(data)
        data['lines'][0]['chosen_take'] = 'matching'
        data['approved_audition'] = 'reviewed'
        before = copy.deepcopy(data)
        self.assertEqual(f.use_single_narrator(data), [])
        self.assertEqual(data, before)

    def test_existing_job_backup_and_export(self):
        data = fixture()
        data['source'].update(path='input.mp4', sha256='abc', frames=90)
        data['lines'][0]['speaker'] = 'unassigned'
        before = copy.deepcopy(data)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(f, 'load_job', return_value=(root, data)), patch.object(f, 'review'):
                f.assign_narrator(argparse.Namespace(job='test'))
            self.assertEqual(f.read_json(next(root.glob('dialogue.before-narrator-*.json'))), before)
            saved = f.read_json(root / 'dialogue.json')
            self.assertEqual(translation.request_payload(saved)['lines'][0]['speaker'], 'narrator')

    def test_new_asr_uses_single_narrator_without_running_model(self):
        data = fixture()
        data['source']['sha256'] = 'source-fixture-sha'
        data['lines'] = []
        data['cast'] = {}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            f.atomic_json(root / 'asr.result.json', {'complete': True, 'language': 'zh',
                          'language_probability': 1, 'segments': [{'start': 0, 'end': 1, 'text': 'source'}]})
            with patch.object(f, 'load_job', return_value=(root, data)), \
                    patch.object(f, 'worker'), patch.object(f, 'review'):
                f.transcribe(argparse.Namespace(job='new', language='zh'))
            saved = f.read_json(root / 'dialogue.json')
            self.assertEqual(saved['lines'][0]['speaker'], 'narrator')
            self.assertEqual(saved['cast']['narrator']['voice'], 'Tr\u00fac Ly')
            self.assertIsNone(saved['approved_script'])


if __name__ == '__main__':
    unittest.main()
