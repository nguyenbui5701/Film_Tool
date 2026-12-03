import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import filmdub as f
from film_auto_subtitle_rect import parse_rect, sample_captions, select_region, resolve


class AutoRegionTests(unittest.TestCase):
    def fixture(self):
        source = {'width': 1440, 'height': 1080}
        samples = [{'id': f'line_{i}', 'frame': i*30, 'text': text} for i, text in enumerate(
            ['\u8d77\u9505\u70e7\u6cb9', '\u7092\u65b9\u4fbf\u9762', '\u5012\u5165\u9e21\u86cb', '\u5207\u6210\u5c0f\u5757'])]
        detections = [{'frame': s['frame'], 'text': s['text'], 'confidence': .98,
                       'bbox': {'x': 600, 'y': 960, 'width': 160, 'height': 32}} for s in samples]
        return source, samples, detections

    def test_parse_and_absence(self):
        self.assertIsNone(parse_rect(None))
        self.assertEqual(parse_rect(['auto']), 'auto')
        self.assertEqual(parse_rect(['auto-per-caption']), 'auto-per-caption')
        self.assertEqual(parse_rect(['1', '2', '3', '4']), [1, 2, 3, 4])
        for values in ([], ['auto', '2'], ['1', '2'], ['1', '2', 'nan', '4']):
            with self.assertRaises(ValueError):
                parse_rect(values)

    def test_matches_captions_not_logo_and_padding_is_small(self):
        source, samples, rows = self.fixture()
        rows.append({'frame': 0, 'text': '\u6e38\u620f\u6807\u9898', 'confidence': .99,
                     'bbox': {'x': 20, 'y': 20, 'width': 200, 'height': 80}})
        before = copy.deepcopy(rows)
        result = select_region(rows, samples, source)
        self.assertEqual(result['rect'], [593, 953, 174, 46])
        self.assertEqual(rows, before)

    def test_moving_lane_duplicate_caption_and_low_coverage_fail_closed(self):
        for variant in ('moving', 'duplicate', 'missing'):
            source, samples, rows = self.fixture()
            if variant == 'moving':
                rows[-1]['bbox']['y'] = 600
            elif variant == 'duplicate':
                other = copy.deepcopy(rows[0]); other['bbox']['y'] = 100; rows.append(other)
            else:
                rows = rows[:2]
            self.assertIsNone(select_region(rows, samples, source)['rect'])

    def test_same_line_fragments_can_match_but_other_rows_cannot(self):
        source, samples, rows = self.fixture()
        a, b = copy.deepcopy(rows[0]), copy.deepcopy(rows[0])
        a['text'], b['text'] = a['text'][:2], b['text'][2:]
        a['bbox']['width'] = 70
        b['bbox'].update(x=680, width=80)
        rows = [a, b, *rows[1:]]
        self.assertIsNotNone(select_region(rows, samples, source)['rect'])
        b['bbox']['y'] += 80
        self.assertIsNone(select_region(rows, samples, source)['rect'])

    def test_samples_cover_whole_video_and_ignore_tiny_text(self):
        data = {'source': {'fps': '30/1', 'frames': 30000, 'video_start': 0},
                'lines': [{'id': f'line_{i}', 'start': i*2, 'end': i*2+1,
                           'original': '\u8d77\u9505\u70e7\u6cb9', 'dub': True, 'kind': 'speech'} for i in range(100)]}
        result = sample_captions(data)
        self.assertEqual(len(result), 32)
        self.assertEqual(result[0]['id'], 'line_0')
        self.assertEqual(result[-1]['id'], 'line_99')

    def test_resolve_caches_probe_and_invalidates_changed_caption(self):
        import film_ocr
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video = root/'source.mp4'
            video.write_bytes(b'read-only source fixture')
            source, samples, _ = self.fixture()
            source.update(path=str(video), sha256=f.file_hash(video), fps='30/1', frames=120, video_start=0)
            data = {'source': source, 'lines': [dict(id=s['id'], original=s['text'], start=i,
                    end=i+.5, dub=True, kind='speech') for i, s in enumerate(samples)]}
            probe = {'streams': [{'codec_type': 'video', 'avg_frame_rate': '30/1', 'r_frame_rate': '30/1'}]}

            def worker(command, cuda):
                out = Path(command[-1])
                manifest = f.read_json(out/'manifest.json')
                rows = [{'frame': sample['frame'], 'text': sample['text'], 'confidence': .99,
                         'bbox': {'x': 600, 'y': 960, 'width': 160, 'height': 32}}
                        for sample in sample_captions(data)]
                f.atomic_json(out/'report.json', {**manifest, 'detections': rows})

            with patch.object(f, 'load_job', return_value=(root, data)), patch.object(f, 'probe', return_value=probe), \
                    patch.object(film_ocr, 'DEFAULT_PYTHON', video), \
                    patch.object(film_ocr, 'run_paddle', side_effect=worker) as run, patch.object(f, 'ffmpeg'):
                rect, evidence = resolve('example')
                self.assertEqual(rect, [593, 953, 174, 46])
                self.assertTrue(Path(evidence['report']).is_file())
                self.assertEqual(resolve('example'), (rect, evidence))
                self.assertEqual(run.call_count, 1)
                data['lines'][0]['original'] = '\u65b0\u7684\u53e5\u5b50'
                self.assertNotEqual(resolve('example')[1]['signature'], evidence['signature'])
                self.assertEqual(run.call_count, 2)
                video.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'Source video changed'):
                    resolve('example')


if __name__ == '__main__':
    unittest.main()
