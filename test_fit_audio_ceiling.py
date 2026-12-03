import unittest
from unittest.mock import patch

import filmdub as f


class FitAudioCeilingTests(unittest.TestCase):
    def test_overshooting_correction_measures_ceiling_before_rejecting(self):
        with patch.object(f, 'duration', side_effect=[1.12, .573417, .562937]), \
                patch.object(f, 'ffmpeg') as encode:
            result = f.fit_audio('source.wav', 'output.wav', 34/60, 0, 'natural', 2)
        self.assertEqual(encode.call_count, 2)
        args = encode.call_args.args
        self.assertIn('atempo=2.000000000', args[args.index('-af')+1])
        self.assertEqual(result['tempo'], 2)
        self.assertAlmostEqual(result['requested_tempo'], 1.976470588)
        self.assertLess(result['duration'], 34/60)
        self.assertTrue(result['needs_listening_review'])

    def test_ceiling_still_too_long_fails_without_trimming_or_exceeding_it(self):
        with patch.object(f, 'duration', side_effect=[1.12, .573417, .569]), \
                patch.object(f, 'ffmpeg') as encode:
            with self.assertRaisesRegex(ValueError, 'No words were cut'):
                f.fit_audio('source.wav', 'output.wav', 34/60, 0, 'natural', 2)
        self.assertEqual(encode.call_count, 2)
        for call in encode.call_args_list:
            args = call.args
            filters = args[args.index('-af')+1]
            tempo = float(filters.split(',')[0].split('=')[1])
            self.assertLessEqual(tempo, 2)
            self.assertNotIn('atrim', filters)
            self.assertNotIn('-t', args)

    def test_initial_ratio_already_at_ceiling_does_not_loop(self):
        with patch.object(f, 'duration', side_effect=[1, .51]), patch.object(f, 'ffmpeg') as encode:
            with self.assertRaisesRegex(ValueError, 'overrun'):
                f.fit_audio('source.wav', 'output.wav', .5, 0, 'natural', 2)
        self.assertEqual(encode.call_count, 1)

    def test_in_range_retry_and_natural_take_remain_unchanged(self):
        with patch.object(f, 'duration', side_effect=[1.3, 1.005, .999]), patch.object(f, 'ffmpeg'):
            result = f.fit_audio('source.wav', 'output.wav', 1, 0, 'natural', 2)
        self.assertGreater(result['tempo'], 1.3)
        self.assertLess(result['tempo'], 2)
        with patch.object(f, 'duration', side_effect=[.8, .8]), patch.object(f, 'ffmpeg') as encode:
            result = f.fit_audio('source.wav', 'output.wav', 1, 0, 'natural', 2)
        self.assertEqual(result['tempo'], 1)
        self.assertNotIn('atempo', str(encode.call_args))


if __name__ == '__main__':
    unittest.main()
