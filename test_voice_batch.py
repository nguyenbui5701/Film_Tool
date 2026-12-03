import copy
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import filmdub as f
import voice_batch as b
import voice_pipeline as pipeline


class BatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root/'batch.json'
        self.data = {'defaults': {'source_dir': 'inputs', 'vietsub': True,
                                 'subtitle_format': 'template', 'project_name': '{job}_vietsub'},
                     'jobs': ['alpha', 'beta']}
        f.atomic_json(self.config, self.data)
        for module in (b, pipeline):
            loader = patch.object(module, 'ROOT', self.root)
            loader.start()
            self.addCleanup(loader.stop)

    def args(self, stage='all', *flags):
        return b.parser().parse_args([stage, '--config', str(self.config), *flags])

    def report(self):
        paths = list((self.root/'batch-runs').glob('*/report.json'))
        self.assertEqual(len(paths), 1)
        return f.read_json(paths[0])

    def test_plan_defaults_relative_paths_and_overrides(self):
        self.data['jobs'][1] = {'job': 'beta', 'subtitle_format': '9:16', 'max_tempo': 2}
        f.atomic_json(self.config, self.data)
        _, _, jobs = b.plan(self.args('finish', '--no-vietsub', '--max-tempo', '1.6',
                                      '--pacing-profile', 'clear', '--project-name', '{job}_voice'))
        for job in jobs:
            args = pipeline.parser().parse_args(job['steps'][0]['argv'])
            self.assertFalse(args.vietsub)
            self.assertEqual(args.max_tempo, 1.6)
            self.assertEqual(args.project_name, job['job']+'_voice')
            self.assertEqual(args.source_dir, self.root/'inputs')
        self.assertEqual(pipeline.parser().parse_args(jobs[1]['steps'][0]['argv']).subtitle_format, '9:16')

    def test_explicit_video_path_and_environment(self):
        self.data['jobs'] = [{'video': '%BATCH_TEST_DIR%/with spaces/alpha.mp4', 'subtitle_rect': 'auto'}]
        f.atomic_json(self.config, self.data)
        with patch.dict(os.environ, {'BATCH_TEST_DIR': str(self.root)}):
            _, _, jobs = b.plan(self.args())
        args = pipeline.parser().parse_args(jobs[0]['steps'][0]['argv'])
        self.assertEqual(args.job, 'alpha')
        self.assertEqual(args.source_dir, self.root/'with spaces')
        self.assertEqual(args.subtitle_rect, ['auto'])

    def test_invalid_configs_fail_before_any_processing(self):
        changes = [
            {'jobs': ['alpha', 'ALPHA']},
            {'jobs': [{'job': '../bad'}]},
            {'jobs': [{'job': 'alpha', 'video': 'beta.mp4'}]},
            {'jobs': [{'video': 'video.mov'}]},
            {'jobs': []},
            {'defaults': {'vietsub': 'true'}},
            {'defaults': {'project_name': 'same'}},
            {'defaults': {'subtitle_format': 'region'}},
            {'defaults': {'max_tempo': 'nan'}},
            {'defaults': {'run_shell': 'arbitrary command'}},
        ]
        for change in changes:
            with self.subTest(change=change):
                data = copy.deepcopy(self.data)
                data.update(change)
                f.atomic_json(self.config, data)
                execute = Mock()
                with self.assertRaises(ValueError):
                    b.run(self.args(), execute)
                execute.assert_not_called()
        self.assertFalse((self.root/'batch-runs').exists())

    def test_per_caption_regions_in_config_and_override(self):
        self.data['defaults']['subtitle_rect'] = 'auto-per-caption'
        f.atomic_json(self.config, self.data)
        for flags in ((), ('--subtitle-rect', 'auto-per-caption')):
            _, _, jobs = b.plan(self.args('finish', *flags))
            for job in jobs:
                args = pipeline.parser().parse_args(job['steps'][0]['argv'])
                self.assertEqual(args.subtitle_rect, ['auto-per-caption'])

    def test_all_runs_sequentially_and_only_import_and_build_for_vietsub(self):
        for name in ('.venvs/control/Scripts/python.exe', '.venvs/capcut/Scripts/python.exe',
                     'template/draft_content.json', 'template/draft_meta_info.json',
                     'inputs/alpha.json', 'inputs/alpha.mp4', 'inputs/beta.json', 'inputs/beta.mp4'):
            path = self.root/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        self.data['defaults']['template_project'] = 'template'
        f.atomic_json(self.config, self.data)
        before = self.config.read_bytes()
        ask = Mock(return_value='y')
        execute = lambda args, runner: pipeline.run(args, runner=runner, ask=ask)
        with patch.object(b, 'run_capture', return_value=subprocess.CompletedProcess([], 0)) as child:
            self.assertEqual(b.run(self.args(), execute), 0)
        calls = [c.args[0] for c in child.call_args_list]
        self.assertEqual([Path(c[5]).name for c in calls],
                         ['film_chatgpt_input.py', 'build_film_voice_project.py']*2)
        self.assertEqual([c[c.index('--job')+1] for c in calls], ['alpha', 'alpha', 'beta', 'beta'])
        self.assertEqual(ask.call_count, 0)
        self.assertEqual([x['status'] for x in self.report()['jobs']], ['success', 'success'])
        self.assertEqual(self.config.read_bytes(), before)
        self.assertTrue(all('shell' not in c.kwargs for c in child.call_args_list))

    def test_failed_job_skips_finish_but_next_job_runs(self):
        calls = []
        def execute(args, runner):
            calls.append((args.job, args.stage))
            return 3 if args.job == 'alpha' else 0
        self.assertEqual(b.run(self.args(), execute), 3)
        self.assertEqual(calls, [('alpha', 'prepare'), ('beta', 'prepare'), ('beta', 'finish')])
        report = self.report()
        self.assertEqual(report['jobs'][0]['status'], 'needs_review')
        self.assertEqual(report['jobs'][0]['stopped_at'], 'prepare')
        self.assertEqual(len(report['jobs'][0]['results']), 1)

    def test_stop_on_error_and_exception_report(self):
        execute = Mock(side_effect=ValueError('Project exists; no overwrite.'))
        self.assertEqual(b.run(self.args('finish', '--stop-on-error'), execute), 2)
        self.assertEqual(execute.call_count, 1)
        jobs = self.report()['jobs']
        self.assertEqual(jobs[0]['results'][0]['status'], 'failed')
        self.assertEqual(jobs[0]['stopped_at'], 'finish')
        self.assertEqual(jobs[1]['status'], 'not_run')

    def test_cancel_never_starts_next_job(self):
        execute = Mock(side_effect=KeyboardInterrupt)
        self.assertEqual(b.run(self.args(), execute), 130)
        self.assertEqual(execute.call_count, 1)
        self.assertEqual([x['status'] for x in self.report()['jobs']], ['interrupted', 'not_run'])

    def test_only_and_dry_run_do_not_write_or_execute(self):
        execute = Mock()
        self.assertEqual(b.run(self.args('finish', '--only', 'beta', '--dry-run'), execute), 0)
        execute.assert_not_called()
        self.assertFalse((self.root/'batch-runs').exists())
        with self.assertRaisesRegex(ValueError, 'Unknown --only'):
            b.plan(self.args('finish', '--only', 'missing'))
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            b.plan(self.args('finish', '--only', 'alpha', 'alpha'))

    def test_resume_validation_and_pacing_options(self):
        with self.assertRaisesRegex(ValueError, 'resume_from'):
            b.plan(self.args('finish', '--resume-from', 'align'))
        with self.assertRaisesRegex(ValueError, 'no pacing'):
            b.plan(self.args('pacing'))
        _, _, jobs = b.plan(self.args('finish', '--no-vietsub', '--only', 'beta', '--resume-from', 'align',
                                      '--pacing', 'pace_v2', '--render', 'review_v2'))
        args = pipeline.parser().parse_args(jobs[0]['steps'][0]['argv'])
        self.assertEqual((args.resume_from, args.pacing, args.render), ('align', 'pace_v2', 'review_v2'))


if __name__ == '__main__':
    unittest.main()
