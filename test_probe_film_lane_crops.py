import tempfile
import unittest
from pathlib import Path

from probe_film_lane_crops import cases, write_review


class CropProbeTests(unittest.TestCase):
    def test_cases_preserve_source_frame_and_roi(self):
        source = {'fps': '30/1', 'frames': 60000, 'width': 1920, 'height': 1080}
        roi = [0, 870, 1920, 182]
        result = cases(['12.4:870:112', '233.07:944:104'], source, roi)
        self.assertEqual(result[0]['frame'], 372)
        self.assertEqual(result[0]['narrow'], [0, 870, 1920, 112])
        self.assertEqual(result[1]['frame'], 6992)
        self.assertEqual(roi, [0, 870, 1920, 182])

    def test_invalid_cases_are_rejected(self):
        source = {'fps': '30/1', 'frames': 60, 'width': 1920, 'height': 1080}
        for spec in ([], ['nan:0:100'], ['-1:0:100'], ['2:0:100'], ['1:1000:200'], ['1:0.1:100']):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                cases(spec, source, [0, 870, 1920, 182])

    def test_review_escapes_recognized_text(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            row = {'case': {'time': 1, 'frame': 30, 'baseline': [0, 0, 20, 20],
                            'narrow': [0, 0, 20, 10]},
                   'images': {'source': 'source.jpg', 'baseline': 'baseline.jpg', 'narrow': 'narrow.jpg'},
                   'baseline': [{'text': '<script>bad</script>', 'confidence': .9}], 'narrow': []}
            write_review(path, {}, [row])
            self.assertIn('&lt;script&gt;', (path/'review.html').read_text('utf-8'))
            self.assertTrue((path/'comparison.json').is_file())


if __name__ == '__main__':
    unittest.main()
