import copy
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import film_workflow as w


class WorkflowTests(unittest.TestCase):
    def workflow(self, stage, *flags):
        config = copy.deepcopy(w.f.read_json(w.f.ROOT/'film_workflow.example.json'))
        return w.Workflow(config, w.parser().parse_args([stage, *flags]))

    def test_audio_review_is_explicit_and_steps_are_ordered(self):
        flow = self.workflow('audio')
        with patch.object(flow, 'load', return_value=(Path('job'), {})), patch.object(flow, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'wording-reviewed'):
                flow.execute('audio')
            run.assert_not_called()
            flow.args.wording_reviewed = True
            flow.execute('audio')
            self.assertEqual([c.args[1] for c in run.call_args_list],
                             ['approve-audition', 'generate', 'separate'])
            self.assertIn('--for-review', run.call_args_list[1].args)
            generation = run.call_args_list[1].args
            self.assertEqual(generation[generation.index('--max-tempo')+1], flow.c['max_tempo'])

    def test_subprocess_failure_stops_following_steps(self):
        flow = self.workflow('audio', '--wording-reviewed')
        with patch.object(flow, 'load', return_value=(Path('job'), {})), patch.object(flow, 'run', side_effect=[
                None, subprocess.CalledProcessError(2, ['generate'])]) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                flow.execute('audio')
            self.assertEqual(run.call_count, 2)

    def test_render_does_not_silently_approve_background(self):
        for reviewed in (False, True):
            flow = self.workflow('render', *(['--background-reviewed'] if reviewed else []))
            with patch.object(flow, 'load', return_value=(Path('job'), {})), patch.object(flow, 'run') as run, \
                    patch.object(flow, 'ensure_package') as package:
                flow.execute('render')
                self.assertEqual([c.args[1] for c in run.call_args_list],
                                 ['review-background', 'render'] if reviewed else ['render'])
                args = run.call_args_list[-1].args
                self.assertEqual(args[args.index('--max-tempo')+1], 1.6)
                self.assertIn('following-gap', args)
                package.assert_called_once()

    def test_failed_render_does_not_package(self):
        flow = self.workflow('render')
        with patch.object(flow, 'load', return_value=(Path('job'), {})), patch.object(flow, 'run', side_effect=ValueError('timing')), \
                patch.object(flow, 'ensure_package') as package:
            with self.assertRaisesRegex(ValueError, 'timing'):
                flow.execute('render')
            package.assert_not_called()

    def test_review_gates_prevent_ocr_and_export(self):
        for stage, flag in [('ocr', 'roi-reviewed'), ('export', 'captions-reviewed')]:
            flow = self.workflow(stage)
            with patch.object(flow, 'load', return_value=(Path('job'), {})), patch.object(flow, 'run') as run:
                with self.assertRaisesRegex(ValueError, flag):
                    flow.execute(stage)
                run.assert_not_called()

    def test_all_stages_dry_run_do_not_launch_or_write(self):
        with patch.object(w.subprocess, 'run') as run, patch.object(w.f, 'atomic_json') as write:
            for stage in w.STAGES:
                flow = self.workflow(stage, '--dry-run')
                with patch.object(flow, 'load', return_value=(Path('job'), {'lines': []})):
                    flow.execute(stage)
            run.assert_not_called()
            write.assert_not_called()

    def test_reserved_or_colliding_output_names_are_rejected(self):
        flow = self.workflow('export')
        for value in ('dialogue.json', '../outside.json', flow.c['translations_file']):
            config = {**flow.c, 'request_file': value}
            with self.subTest(value=value), self.assertRaises(ValueError):
                w.Workflow(config, flow.args)

    def test_source_job_cannot_be_silently_reused_for_another_video(self):
        flow = self.workflow('prepare')
        with patch.object(w.f, 'load_job', return_value=(Path('job'), {
                'source': {'path': 'D:/another-video.mp4'}})):
            with self.assertRaisesRegex(ValueError, 'different video'):
                flow.load(flow.source_job)

    def test_config_keeps_paths_with_spaces_as_single_arguments(self):
        flow = self.workflow('capcut')
        with patch.object(w.subprocess, 'run') as run:
            flow.run('builder.py', '--template-project', 'D:/User Data/Film Template')
            args = run.call_args.args[0]
            self.assertEqual(args[-1], 'D:/User Data/Film Template')
            self.assertTrue(run.call_args.kwargs['check'])
            self.assertNotIn('shell', run.call_args.kwargs)

    def test_stale_package_is_rejected_without_overwriting(self):
        flow = self.workflow('package')
        with patch.object(Path, 'exists', return_value=True), \
                patch.object(flow, 'load', return_value=(Path('job'), {})), \
                patch('prepare_capcut_film.package', return_value={'revision': 'new'}), \
                patch.object(w.f, 'read_json', return_value={'revision': 'old'}), \
                patch.object(flow, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'stale'):
                flow.ensure_package()
            run.assert_not_called()

    def test_capcut_uses_package_audio_and_preserves_original_audio(self):
        flow = self.workflow('capcut')
        package = {'audio': {'background': {'path': 'D:/Audio Files/bg.wav'},
                             'dialogue': {'path': 'D:/Audio Files/vi.wav'}}}
        with patch.object(flow, 'load', return_value=(Path('job'), {})), patch.object(flow, 'ensure_package'), \
                patch.object(w.f, 'read_json', return_value=package), patch.object(flow, 'run') as run:
            flow.execute('capcut')
            args = run.call_args.args
            self.assertEqual(args[args.index('--background')+1], 'D:/Audio Files/bg.wav')
            self.assertEqual(args[args.index('--dialogue')+1], 'D:/Audio Files/vi.wav')
            self.assertEqual(args[args.index('--original-audio')+1], 'keep')
            self.assertEqual(args[args.index('--layout-mode')+1], 'template')
            self.assertTrue(run.call_args.kwargs['capcut'])

    def test_crop_storage_options_are_forwarded_without_changing_roi(self):
        flow = self.workflow('ocr', '--roi-reviewed')
        flow.c.update(crop_storage='legacy', keep_crop_video=True, chinese_roi=[0, 900, 1920, 100])
        with patch.object(flow, 'load'), patch.object(flow, 'run') as run:
            flow.execute('ocr')
            args = run.call_args.args
            self.assertEqual(args[args.index('--crop-storage')+1], 'legacy')
            self.assertIn('--keep-crop-video', args)
            self.assertEqual(args[args.index('--roi')+1:args.index('--roi')+5], (0, 900, 1920, 100))

    def test_caption_layout_is_opt_in_and_forwarded(self):
        flow = self.workflow('ocr', '--roi-reviewed')
        flow.c.update(caption_layout='centered', chinese_roi=[0, 900, 1920, 100])
        with patch.object(flow, 'load'), patch.object(flow, 'run') as run:
            flow.execute('ocr')
            args = run.call_args.args
            self.assertEqual(args[args.index('--caption-layout')+1], 'centered')
        with self.assertRaisesRegex(ValueError, 'caption_layout'):
            w.Workflow({**flow.c, 'caption_layout': 'anything'}, flow.args)


if __name__ == '__main__':
    unittest.main()
