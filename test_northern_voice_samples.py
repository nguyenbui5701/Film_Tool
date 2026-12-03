import copy
from pathlib import Path
import unittest
from unittest.mock import patch

import sample_northern_voices as samples


class NorthernSamplesTests(unittest.TestCase):
    def test_six_samples_one_worker_no_cast_change(self):
        data = {'lines': [{'id': key, 'dub': True} for key in ('line_001', 'line_010')],
                'cast': {'narrator': {'voice': 'existing'}}, 'approved_script': None}
        before = copy.deepcopy(data)
        with patch.object(samples.f, 'load_job', return_value=(Path('job'), data)), \
                patch.object(samples.f, 'audition_approved') as approval, \
                patch.object(samples.f, 'validate_spoken'), \
                patch.object(samples.f, 'synthesize') as synth:
            samples.sample('job')
            approval.assert_called_once_with(data)
            synth.assert_called_once()
            requests = synth.call_args.args[1]
            self.assertEqual(len(requests), 6)
            self.assertEqual(len({(r[0]['id'], r[1]) for r in requests}), 6)
            self.assertEqual(samples.VOICES[0], 'Ng\u1ecdc Huy\u1ec1n')
            self.assertEqual(data, before)

    def test_unapproved_script_cannot_generate(self):
        with patch.object(samples.f, 'load_job', return_value=(Path('job'), {})), \
                patch.object(samples.f, 'audition_approved', side_effect=ValueError('Review first')), \
                patch.object(samples.f, 'synthesize') as synth:
            with self.assertRaises(ValueError):
                samples.sample('job')
            synth.assert_not_called()


if __name__ == '__main__':
    unittest.main()
