import copy
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import film_confirmed_lane as lane
from film_temporal_roi import plan, filters


def report():
    def detection(frame, text, y, h):
        return {'frame': frame, 'text': text, 'confidence': .99,
                'bbox': {'x': 110, 'y': y, 'width': 100, 'height': h}}
    rows = []
    for frame, top, lower in ((0, 85, 112), (30, 75, 100), (60, 75, 100)):
        rows.extend([detection(frame, '\u4f60\u597d', top, 20), detection(frame, 'HELLO', lower, 12)])
    return {'source': {'sha256': 'test', 'width': 320, 'height': 180, 'fps': '30/1'},
            'sampled_frames': [0, 30, 60], 'detections': rows,
            'candidates': [
                {'id': 'lane_001', 'roi': [0, 60, 320, 60], 'center_y': 90,
                 'median_text_height': 20, 'glyph_bounds': [75, 105], 'observed_frames': [0, 30, 60]},
                {'id': 'lane_002', 'roi': [0, 96, 320, 30], 'center_y': 112,
                 'median_text_height': 12, 'glyph_bounds': [100, 124], 'observed_frames': [0, 30, 60]}]}


class TemporalRoiTests(unittest.TestCase):
    def test_cross_time_overlap_is_not_simultaneous_overlap(self):
        data = report(); before = copy.deepcopy(data)
        value = plan(data, 'lane_001')
        self.assertEqual(lane.safe_roi(data, 'lane_001'), [0, 60, 320, 60])
        self.assertEqual(value['lane_id'], 'lane_001')
        self.assertEqual(value['review_intervals'], [])
        self.assertTrue(any(w['first_frame'] == 30 and w['last_frame'] == 60 for w in value['windows']))
        self.assertFalse(any(w['first_frame'] < 30 < w['last_frame'] for w in value['windows']))
        self.assertEqual(data, before)
        for observation in value['observations']:
            for window in value['windows']:
                if window['first_frame'] <= observation['frame'] <= window['last_frame']:
                    self.assertGreater(window['bottom'], observation['bottom'])
                    self.assertLess(window['bottom'], observation['lower_top'])

    def test_missing_samples_and_long_gaps_not_interpolated(self):
        data = report(); data['sampled_frames'].append(45)
        self.assertTrue(all(w['first_frame'] == w['last_frame'] for w in plan(data, 'lane_001')['windows']))
        data = report(); data['detections'][-1]['frame'] = data['detections'][-2]['frame'] = 600
        data['candidates'][0]['observed_frames'] = data['sampled_frames'] = [0, 30, 600]
        self.assertTrue(all(w['first_frame'] == w['last_frame'] for w in plan(data, 'lane_001')['windows']))

    def test_true_overlap_retains_pixels_and_requests_review(self):
        data = report(); data['detections'][-1]['bbox']['y'] = 94
        value = plan(data, 'lane_001')
        self.assertEqual(value['review_intervals'][0]['first_frame'], 60)
        self.assertFalse(any(w['first_frame'] <= 60 <= w['last_frame'] for w in value['windows']))
        from test_film_confirmed_lane import item
        row = item('bad', '\u4f60\u597d', 110, 0, 100, 20, start=60, end=70)
        evidence = {'lane': data['candidates'][0], 'neighbors': [], 'temporal_roi': value}
        self.assertEqual(lane.classify([row], 320, 30, evidence)[1][0]['status'], 'review')

    def test_unwitnessed_foreign_text_and_manual_roi_not_guessed(self):
        data = report()
        data['detections'] = [r for r in data['detections'] if r['text'] != 'HELLO']
        self.assertEqual(plan(data, 'lane_001')['windows'], [])
        data = report()
        value = plan(data, 'lane_001', [0, 60, 320, 30])
        self.assertEqual(value['windows'], [])
        self.assertEqual(len(value['review_intervals']), 3)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg required')
    def test_filter_preserves_dimensions_glyphs_and_uncovered_frames(self):
        value = {'roi': [0, 60, 320, 60], 'windows': [
            {'first_frame': 1, 'last_frame': 1, 'bottom': 98}]}
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp)/'filter.txt'
            script.write_text(filters(value, 3), encoding='utf-8')
            result = subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                'color=c=white:size=320x180:rate=30', '-filter_script:v', str(script),
                '-frames:v', '3', '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1'],
                check=True, capture_output=True)
            size = 320*60*3
            self.assertEqual(len(result.stdout), size*3)
            for n in range(3):
                def pixel(y):
                    start = n*size+(y*320+160)*3
                    return result.stdout[start:start+3]
                self.assertTrue(all(v >= 250 for v in pixel(25)))
                self.assertEqual(pixel(50), b'\x00\x00\x00' if n == 1 else b'\xff\xff\xff')


if __name__ == '__main__':
    unittest.main()
