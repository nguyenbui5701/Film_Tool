import argparse
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import prepare_voice as p


class PrepareVoiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.args = argparse.Namespace(job='example', pacing='pace_v1', max_tempo=2.8)
        loader = patch.object(p.f, 'load_job', return_value=(self.root, {'background': {'path': 'background.wav'}}))
        loader.start()
        self.addCleanup(loader.stop)

    def test_order_voice_and_review(self):
        runner = Mock()
        p.prepare(self.args, runner, lambda _: 'y')
        commands = [call.args[0] for call in runner.call_args_list]
        self.assertEqual([c[6] for c in commands], ['cast', 'approve-audition', 'generate', 'separate', '--job', 'review-background'])
        self.assertIn(p.VOICE, commands[0])
        self.assertTrue(all('example' in c for c in commands))
        self.assertIn('--for-review', commands[2])
        self.assertIn('pace_v1', commands[4])
        self.assertIn('--effects-ok', commands[5])

    def test_decline_or_eof_does_not_approve(self):
        for ask in (lambda _: 'n', Mock(side_effect=EOFError)):
            runner = Mock()
            p.prepare(self.args, runner, ask)
            self.assertEqual(runner.call_count, 5)

    def test_clear_ceiling_forwarded_to_generate_and_pacing(self):
        self.args.max_tempo = None
        self.args.pacing_profile = 'clear'
        runner = Mock()
        p.prepare(self.args, runner, lambda _: 'n')
        commands = [call.args[0] for call in runner.call_args_list]
        for command in (commands[2], commands[4]):
            self.assertEqual(command[command.index('--max-tempo')+1], '1.6')
        self.assertEqual(commands[4][commands[4].index('--pacing-profile')+1], 'clear')

    def test_failure_stops_following_steps(self):
        runner = Mock(side_effect=[None, None, subprocess.CalledProcessError(3, 'generate')])
        ask = Mock()
        with self.assertRaises(subprocess.CalledProcessError):
            p.prepare(self.args, runner, ask)
        self.assertEqual(runner.call_count, 3)
        ask.assert_not_called()

    def test_existing_pacing_rejected_before_mutation(self):
        (self.root / 'pacing' / 'pace_v1').mkdir(parents=True)
        runner = Mock()
        with self.assertRaisesRegex(ValueError, 'exists'):
            p.prepare(self.args, runner)
        runner.assert_not_called()


if __name__ == '__main__':
    unittest.main()
