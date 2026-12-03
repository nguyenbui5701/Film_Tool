import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

import filmdub as f
import voice_failure_report as r


class FailureReportTests(unittest.TestCase):
    def test_capture_streams_unicode_and_only_retains_failure_summary(self):
        with contextlib.redirect_stdout(io.StringIO()) as console:
            result = r.run_capture([sys.executable, '-X', 'utf8', '-c',
                "print('ordinary progress'); print('ERROR: \\u4f60\\u597d'); raise SystemExit(2)"])
        self.assertEqual(result.returncode, 2)
        self.assertIn('ordinary progress', console.getvalue())
        self.assertEqual(result.failure_details['messages'], ['ERROR: \u4f60\u597d'])

    def test_success_has_no_failure_details_and_buffers_are_bounded(self):
        with contextlib.redirect_stdout(io.StringIO()):
            result = r.run_capture([sys.executable, '-c', "print('ok')"])
        self.assertEqual(result.failure_details, {})
        parser = r.Diagnostics()
        for i in range(500):
            parser.feed(f'ERROR: {i}\n')
        self.assertEqual(len(parser.finish()['messages']), 100)
        self.assertEqual(len(parser.tail), 12)

    def test_current_region_report_and_retry_command_are_in_one_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); folder = root/'batch-runs/test'; folder.mkdir(parents=True)
            region = root/'jobs/alpha/subtitle-regions/current/regions.json'
            region.parent.mkdir(parents=True)
            f.atomic_json(region, {'spec': {'source': {'path': 'source.mp4'},
                'caption_bounds': {'line_001': [30, 60]},
                'samples': [{'id': 'line_001', 'text': '\u4f60\u597d'}]},
                'issues': {'line_001': 'Missing bbox'},
                'scale_retries': [{'tasks': [{'id': 'line_001', 'scale': 2}]},
                                  {'tasks': [{'id': 'line_001', 'scale': 3}]}]})
            parser = r.Diagnostics()
            parser.feed('progress\nFilm voice project failed: review. Re')
            parser.feed('port: '+str(region)+'; images: review.html\n')
            report = {'jobs': [dict(job='alpha', status='failed', exit_code=2, stopped_at='finish',
                steps=[dict(stage='finish', argv=['finish', '--job', 'alpha', '--vietsub'])],
                results=[dict(stage='finish', exit_code=2, commands=[dict(exit_code=2,
                              failure_details=parser.finish())])]),
                dict(job='beta', status='success')]}
            path = r.write_summary(folder, report, root)
            text = path.read_text(encoding='utf-8')
            for expected in ('line_001', 'Missing bbox', 'frames=[30, 60]', 'retry_scales=[2, 3]',
                             '.\\run_voice_pipeline.cmd finish --job alpha --vietsub', '\u4f60\u597d'):
                self.assertIn(expected, text)
            self.assertNotIn('beta', text)
            self.assertNotIn('progress', text)
            self.assertEqual(list(folder.iterdir()), [path])


if __name__ == '__main__':
    unittest.main()
