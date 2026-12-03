import argparse
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import filmdub as f
from test_filmdub import fixture


class TimingCeilingTests(unittest.TestCase):
    def test_generate_forwards_ceiling_without_changing_tts_spec(self):
        data = fixture()
        data['approved_audition'] = f.script_signature(data)
        data['cast'] = {data['lines'][0]['speaker']: {'voice': 'preset', 'engine': 'vieneu'}}
        args = argparse.Namespace(job='test', for_review=True, max_tempo=2)
        with patch.object(f, 'load_job', return_value=(Path('job'), data)), \
                patch.object(f, 'synthesize') as synth, patch.object(f, 'select_first_takes'), \
                patch.object(f, 'timing_report') as report:
            f.generate(args)
            report.assert_called_once_with(Path('job'), data, max_tempo=2)
            self.assertEqual(synth.call_args.args[1][0][2], 1)

    def test_parser_keeps_old_default_and_accepts_explicit_ceiling(self):
        for command in ('render', 'generate', 'timing'):
            args = f.parser().parse_args([command, '--job', 'test', '--max-tempo', '2'])
            self.assertEqual(args.max_tempo, 2)
            args = f.parser().parse_args([command, '--job', 'test'])
            self.assertEqual(args.max_tempo, f.DEFAULT_MAX_TEMPO)

    def test_report_ceiling_is_diagnostic_not_permission_to_extend_timing(self):
        data = fixture()
        row = data['lines'][0]
        row.update(start=0, end=1, chosen_take='selected')
        data['source']['duration'] = 1
        data['cast'] = {row['speaker']: {'voice': 'preset', 'engine': 'vieneu'}}
        cat = {'selected': {'line_id': row['id'], 'spec': {'engine': 'vieneu', 'voice': 'preset', 'take': 1}}}
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(f, 'records', return_value=cat), \
                    patch.object(f, 'checked_take', return_value=({}, Path('take.wav'))), \
                    patch.object(f, 'duration', return_value=1.8):
                low = f.timing_report(Path(tmp), data, max_tempo=1.4)
                high = f.timing_report(Path(tmp), data, max_tempo=2)
            self.assertEqual(low['lines'][0]['takes'][0]['status'], 'needs_rewrite_or_timing_review')
            take = high['lines'][0]['takes'][0]
            self.assertEqual(take['status'], 'needs_speedup')
            self.assertTrue(take['selected'])
            self.assertTrue(take['needs_listening_review'])
            self.assertAlmostEqual(take['required_speed'], 1.8)
            self.assertEqual(row['end'], 1)

    def test_timing_command_does_not_generate_or_render(self):
        args = f.parser().parse_args(['timing', '--job', 'test', '--max-tempo', '2'])
        data = fixture()
        with patch.object(f, 'load_job', return_value=(Path('job'), data)), \
                patch.object(f, 'timing_report') as report, patch.object(f, 'synthesize') as synth:
            args.fn(args)
            report.assert_called_once_with(Path('job'), data, max_tempo=2)
            synth.assert_not_called()


if __name__ == '__main__':
    unittest.main()
