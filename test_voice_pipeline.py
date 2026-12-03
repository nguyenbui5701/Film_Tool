import subprocess
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import voice_pipeline as v


class VoicePipelineTests(unittest.TestCase):
    def test_vietsub_prepare_imports_only(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0))
        self.assertEqual(v.run(self.args('prepare', '--vietsub'), runner), 0)
        self.assertEqual(runner.call_count, 1)
        self.assertIn(str(self.root/'film_chatgpt_input.py'), runner.call_args.args[0])

    def test_vietsub_finish_skips_render_alignment_and_preserves_layout_flags(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0))
        args = self.args('finish', '--vietsub', '--subtitle-rect', 'auto', '--project-name', 'a4_vietsub')
        self.assertEqual(v.run(args, runner, lambda _: 'y'), 0)
        self.assertEqual(runner.call_count, 1)
        command = runner.call_args.args[0]
        self.assertIn('--vietsub', command)
        self.assertEqual(command[command.index('--subtitle-rect')+1], 'auto')
        self.assertEqual(command[command.index('--project-name')+1], 'a4_vietsub')
        for flag in ('--render', '--karaoke', '--karaoke-review', '--original-gain-db', '--dialogue-gain-db'):
            self.assertNotIn(flag, command)
        runner.reset_mock()
        with self.assertRaisesRegex(ValueError, 'no speech pacing'):
            v.run(self.args('pacing', '--vietsub'), runner)
        with self.assertRaisesRegex(ValueError, 'does not belong'):
            v.run(self.args('finish', '--vietsub', '--resume-from', 'align'), runner)
        runner.assert_not_called()

    def test_vietsub_builds_without_manual_confirmation(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0))
        self.assertEqual(v.run(self.args('finish', '--vietsub'), runner, lambda _: 'n'), 0)
        runner.assert_called_once()

    def test_clear_pacing_only_does_not_prepare_or_render(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 3))
        args = self.args('pacing', '--pacing-profile', 'clear', '--pacing', 'pace_clear_v1')
        self.assertEqual(v.run(args, runner), 3)
        self.assertEqual(runner.call_count, 1)
        command = runner.call_args.args[0]
        self.assertIn(str(self.root/'film_pacing.py'), command)
        self.assertEqual(command[command.index('--max-tempo')+1], '1.6')
        self.assertEqual(command[command.index('--pacing-profile')+1], 'clear')

    def test_clear_profile_forwarded_and_explicit_ceiling_retained(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0))
        v.run(self.args('finish', '--pacing-profile', 'clear', '--max-tempo', '1.5'), runner, lambda _: 'y')
        render = runner.call_args_list[0].args[0]
        self.assertEqual(render[render.index('--max-tempo')+1], '1.5')
        self.assertEqual(render[render.index('--pacing-profile')+1], 'clear')
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in ('.venvs/control/Scripts/python.exe', '.venvs/capcut/Scripts/python.exe',
                     'template/draft_content.json', 'template/draft_meta_info.json', 'a4.json', 'a4.mp4'):
            p = self.root/name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.touch()
        patcher = patch.object(v, 'ROOT', self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def args(self, stage, *extra):
        return v.parser().parse_args([stage, '--job', 'a4', '--source-dir', str(self.root),
                                     '--template-project', str(self.root/'template'), *extra])

    def test_prepare_resolves_names_and_order(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0))
        self.assertEqual(v.run(self.args('prepare'), runner), 0)
        calls = [c.args[0] for c in runner.call_args_list]
        self.assertIn(str(self.root/'a4.json'), calls[0])
        self.assertIn(str(self.root/'a4.mp4'), calls[0])
        self.assertIn(str(self.root/'prepare_voice.py'), calls[1])

    def test_preparation_exit_three_stops(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 3))
        self.assertEqual(v.run(self.args('prepare'), runner), 3)
        self.assertEqual(runner.call_count, 1)

    def test_finish_flags_and_alignment_preview(self):
        runner = Mock(side_effect=[subprocess.CompletedProcess([], n) for n in (0, 3, 0)])
        self.assertEqual(v.run(self.args('finish'), runner, lambda _: 'y'), 0)
        calls = [c.args[0] for c in runner.call_args_list]
        self.assertIn('--pacing', calls[0])
        self.assertIn('--karaoke-review', calls[2])
        self.assertEqual(calls[2][calls[2].index('--subtitle-format')+1], '9:16')
        self.assertEqual(calls[2][calls[2].index('--project-name')+1], 'a4')
        self.assertIn(str(self.root/'.venvs/capcut/Scripts/python.exe'), calls[2])

    def test_alignment_failure_stops_build(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 2))
        self.assertEqual(v.run(self.args('finish', '--resume-from', 'align'), runner), 2)
        self.assertEqual(runner.call_count, 1)

    def test_region_forwarding_and_missing_rect_rejected(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0))
        with self.assertRaisesRegex(ValueError, 'requires --subtitle-rect'):
            v.run(self.args('finish', '--subtitle-format', 'region'), runner)
        runner.assert_not_called()
        args = self.args('finish', '--resume-from', 'build', '--subtitle-format', 'region',
                         '--subtitle-rect', '448', '954', '464', '60')
        self.assertEqual(v.run(args, runner, lambda _: 'y'), 0)
        command = runner.call_args.args[0]
        self.assertEqual(command[command.index('--subtitle-rect')+1:], ['448.0', '954.0', '464.0', '60.0'])

    def test_auto_rect_selects_region_without_changing_other_defaults(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0))
        args = self.args('finish', '--resume-from', 'build', '--subtitle-rect', 'auto')
        self.assertEqual(v.run(args, runner, lambda _: 'y'), 0)
        command = runner.call_args.args[0]
        self.assertEqual(command[command.index('--subtitle-format')+1], 'region')
        self.assertEqual(command[-2:], ['--subtitle-rect', 'auto'])

    def test_template_format_is_forwarded_when_resuming_build(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0))
        args = self.args('finish', '--resume-from', 'build', '--subtitle-format', 'template',
                         '--pacing', 'pace_v2', '--max-tempo', '3.2')
        self.assertEqual(v.run(args, runner, lambda _: 'y'), 0)
        self.assertEqual(runner.call_count, 1)
        command = runner.call_args.args[0]
        self.assertEqual(command[command.index('--subtitle-format')+1], 'template')
        self.assertIn('--karaoke-review', command)

    def test_per_caption_vietsub_build_only(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0))
        args = self.args('finish', '--vietsub', '--subtitle-rect', 'auto-per-caption')
        self.assertEqual(v.run(args, runner, lambda _: 'y'), 0)
        self.assertEqual(runner.call_count, 1)
        command = runner.call_args.args[0]
        self.assertEqual(command[-2:], ['--subtitle-rect', 'auto-per-caption'])
        self.assertEqual(command[command.index('--subtitle-format')+1], 'region')
        self.assertIn('--vietsub', command)
        self.assertNotIn('--karaoke', command)

    def test_resume_build_runs_without_manual_confirmation(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0))
        self.assertEqual(v.run(self.args('finish', '--resume-from', 'build'), runner, lambda _: 'n'), 0)
        runner.assert_called_once()

    def test_invalid_resume_or_missing_input_runs_nothing(self):
        runner = Mock()
        with self.assertRaises(ValueError):
            v.run(self.args('prepare', '--resume-from', 'build'), runner)
        (self.root/'a4.json').unlink()
        with self.assertRaises(ValueError):
            v.run(self.args('prepare'), runner)
        runner.assert_not_called()


if __name__ == '__main__':
    unittest.main()
