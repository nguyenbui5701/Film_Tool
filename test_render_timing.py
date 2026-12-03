import copy
from pathlib import Path
import tempfile
import unittest

import filmdub as f
from test_filmdub import fixture


class RenderTimingTests(unittest.TestCase):
    def test_adaptive_ratio_is_required_speed_not_ceiling(self):
        self.assertEqual(f.fit_ratio(.8, 1, max_tempo=1.4), 1)
        self.assertAlmostEqual(f.fit_ratio(1.12, .96, max_tempo=1.4), 1.1666666667)
        self.assertAlmostEqual(f.fit_ratio(1.3, 1, max_tempo=1.4), 1.3)
        self.assertAlmostEqual(f.fit_ratio(1.45, 1, max_tempo=1.5), 1.45)
        with self.assertRaises(ValueError):
            f.fit_ratio(1.12, .96, max_tempo=1.1)

    def test_ceiling_validation_even_for_short_audio(self):
        for value in (0, .9, 7.8, float('nan'), float('inf')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                f.fit_ratio(.5, 1, max_tempo=value)
        args = f.parser().parse_args(['render', '--job', 'test', '--max-tempo', '1.3'])
        self.assertEqual(args.max_tempo, 1.3)

    def test_issue_respects_configured_ceiling(self):
        row = fixture()['lines'][0]
        self.assertIsNone(f.take_timing_issue(row, 1.3, row['end'], max_tempo=1.4))
        issue = f.take_timing_issue(row, 1.3, row['end'], max_tempo=1.2)
        self.assertEqual(issue['max_tempo'], 1.2)
        self.assertFalse(issue['could_fit_before_next_turn_at_max_tempo'])

    def test_gap_window_preserves_onset_and_boundaries(self):
        row = {**fixture()['lines'][0], 'start': 5.46, 'end': 6.86}
        before = copy.deepcopy(row)
        end = f.fitting_window_end(row, 2, 8.75)
        self.assertAlmostEqual(end, 7.48)
        self.assertEqual(f.fit_ratio(2, end-row['start']), 1)
        self.assertIsNone(f.take_timing_issue(row, 2, 8.75, window_end=end))
        self.assertEqual(f.fitting_window_end(row, 2, 6.86), 6.86)
        self.assertEqual(f.fitting_window_end(row, 2, 8.75, 'strict'), 6.86)
        self.assertEqual(f.fitting_window_end(row, 1, 8.75), 6.86)
        self.assertEqual(row, before)

    def test_insufficient_gap_still_rejects_excess_speed(self):
        row = fixture()['lines'][0]
        end = f.fitting_window_end(row, 2, 1.5)
        self.assertEqual(end, 1.5)
        issue = f.take_timing_issue(row, 2, 1.5, window_end=end)
        self.assertIsNotNone(issue)
        self.assertGreater(issue['required_speed'], 1.1)

    def test_reports_id_and_gap_without_altering_timing(self):
        row = {**fixture()['lines'][0], 'start': 5.46, 'end': 6.86}
        before = copy.deepcopy(row)
        issue = f.take_timing_issue(row, 2, 8.75)
        self.assertEqual(issue['id'], row['id'])
        self.assertAlmostEqual(issue['required_speed'], 2/1.4)
        self.assertTrue(issue['could_fit_before_next_turn_at_max_tempo'])
        self.assertEqual(row, before)

    def test_contiguous_turns_and_short_take(self):
        row = fixture()['lines'][0]
        issue = f.take_timing_issue(row, 2, row['end'])
        self.assertFalse(issue['could_fit_before_next_turn_at_max_tempo'])
        self.assertIsNone(f.take_timing_issue(row, .8, row['end']))
        self.assertIsNone(f.take_timing_issue(row, 1.1, row['end']))

    def test_report_lists_all_issues_and_preserves_dialogue(self):
        data = fixture()
        before = copy.deepcopy(data)
        issue = f.take_timing_issue(data['lines'][0], 2, 2)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaisesRegex(ValueError, '2 selected takes'):
                f.write_render_timing_report(root, data, 'natural', [issue, {**issue, 'id': 'line_002'}])
            report = f.read_json(root / 'render-timing-issues.json')
            self.assertEqual([r['id'] for r in report['issues']], ['line_001', 'line_002'])
            f.write_render_timing_report(root, data, 'natural', [])
            self.assertEqual(f.read_json(root / 'render-timing-issues.json')['issue_count'], 0)
        self.assertEqual(data, before)


if __name__ == '__main__':
    unittest.main()
