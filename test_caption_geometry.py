import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from unittest.mock import Mock
from types import SimpleNamespace

import filmdub as f
import film_caption_regions as c
import film_caption_geometry as g


class GeometryTests(unittest.TestCase):
    def fixture(self):
        data = {'source': dict(width=1920, height=1080, fps='30/1', frames=600, duration=20, video_start=0),
                'lines': [dict(id=f'line_{i}', start=i*2, end=i*2+1, original='\u4f60\u597d\u4e16\u754c', kind='speech')
                          for i in range(5)]}
        ids = [r['id'] for r in data['lines']]
        samples = c.samples_for(data, ids)
        detections = [dict(frame=s['frame'], text=s['text'] if s['id'] != ids[2] else '\u9519\u5b57',
                           confidence=.99 if s['id'] != ids[2] else .55,
                           bbox=dict(x=800, y=900, width=320, height=80)) for s in samples]
        strict = c.select_captions(detections, samples, data['source'])
        return data, ids, samples, detections, strict

    def test_geometry_ignores_word_mismatch_and_recognition_confidence(self):
        data, ids, samples, rows, strict = self.fixture()
        before = copy.deepcopy((data, rows, strict))
        result, lanes = g.apply_geometry(rows, samples, data, strict)
        self.assertTrue(result['complete'])
        self.assertEqual(result['evidence'][ids[2]]['position_method'], 'paddle-geometry')
        self.assertEqual(result['rects'][ids[2]], [784, 884, 352, 112])
        self.assertEqual(len(lanes[ids[2]]['anchors']), 4)
        self.assertEqual((data, rows, strict), before)

    def test_no_unrelated_lane_or_moving_or_ambiguous_box(self):
        for variant in ('other_lane', 'moving', 'ambiguous'):
            data, ids, samples, rows, strict = self.fixture()
            relevant = [r for r in rows if r['text'] == '\u9519\u5b57']
            if variant == 'other_lane':
                for r in relevant:
                    r['bbox']['y'] = 200
            elif variant == 'moving':
                relevant[0]['bbox']['x'] += 70
                relevant[2]['bbox']['x'] -= 70
            else:
                other = copy.deepcopy(relevant[0]); other['bbox']['x'] += 10; rows.append(other)
            result, _ = g.apply_geometry(rows, samples, data, strict)
            self.assertIn(ids[2], result['issues'], variant)

    def test_clothes_text_outside_center_is_not_subtitle(self):
        data, ids, samples, rows, strict = self.fixture()
        for r in rows:
            if r['text'] == '\u9519\u5b57':
                r['bbox'].update(x=1450, width=90)
        result, lanes = g.apply_geometry(rows, samples, data, strict)
        self.assertIn(ids[2], result['issues'])
        tasks = g.crop_tasks(samples, lanes, result, data['source'])
        self.assertEqual(len(tasks), 3)
        for task in tasks:
            x, y, w, h = task['crop']
            self.assertTrue(0 <= x < x+w <= 1920 and 0 <= y < y+h <= 1080)
        overrides = {(t['id'], t['frame']): [dict(frame=t['frame'], text='', detection_only=True,
            bbox=dict(x=850, y=900, width=220, height=80))] for t in tasks}
        result, _ = g.apply_geometry(rows, samples, data, strict, overrides)
        self.assertTrue(result['complete'])
        self.assertEqual(result['rects'][ids[2]], [834, 884, 252, 112])

    def test_no_inferred_lane_for_screen_text_or_insufficient_anchors(self):
        data, ids, samples, rows, strict = self.fixture()
        data['lines'][2]['kind'] = 'screen-text'
        self.assertIsNone(g.lane_for(ids[2], samples, data, strict))
        data['lines'][2]['kind'] = 'speech'
        strict['rects'] = {ids[0]: strict['rects'][ids[0]]}
        self.assertIsNone(g.lane_for(ids[2], samples, data, strict))

    def test_crop_coordinate_mapping_and_fragment_union(self):
        task = {'frame': 100, 'crop': [700, 800, 500, 250]}
        polygons = [[[200, 160], [360, 160], [360, 320], [200, 320]],
                    [[380, 160], [540, 160], [540, 320], [380, 320]]]
        rows = g.polygons_to_rows(polygons, task, 2)
        self.assertEqual(rows[0]['bbox'], dict(x=800, y=880, width=80, height=80))
        merged = g.detection_fragments(rows)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]['bbox']['width'], 170)
        self.assertEqual(g.polygons_to_rows([[[0, 0], [20, 0], [20, 20], [0, 20]]], task, 2), [])

    def test_crop_worker_result_cache_has_no_ocr_text_and_is_not_repeated(self):
        import film_ocr
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = {'sha256': 'fixture', 'path': 'test.mp4'}
            tasks = [{'id': 'line_001', 'frame': 12, 'crop': [0, 0, 400, 200]}]
            def run(command, cuda):
                manifest = f.read_json(command[command.index('--manifest')+1])
                f.atomic_json(command[-1], {'spec': manifest, 'signature': f.digest(manifest), 'results': [
                    {'id': 'line_001', 'frame': 12, 'detections': []}]})
            with patch.object(film_ocr, 'run_paddle', side_effect=run) as runner:
                self.assertEqual(g.detect_crops(root, source, tasks), {('line_001', 12): []})
                g.detect_crops(root, source, tasks)
                self.assertEqual(runner.call_count, 1)

    def test_exact_numbers_and_symbols_are_positions_not_cjk_only_strings(self):
        for text in ('\u6211\u624d26', '\uff08\u9707\u60ca~\uff09'):
            data, ids, samples, rows, _ = self.fixture()
            for s, row in zip(samples, rows):
                s['text'] = row['text'] = text
                row['confidence'] = .9
            self.assertTrue(c.select_captions(rows, samples, data['source'])['complete'])

    def test_worker_uses_detection_only_and_maps_source_coordinates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); video = root/'source.mp4'; video.write_bytes(b'test')
            source = dict(path=str(video), sha256=f.file_hash(video), width=1920, height=1080)
            task = {'id': 'line_001', 'frame': 10, 'crop': [700, 800, 500, 250]}
            manifest = root/'manifest.json'
            f.atomic_json(manifest, {'source': source, 'tasks': [task]})
            image = Mock(); image.shape = (1080, 1920, 3)
            image.__getitem__ = Mock(return_value=object())
            cap = Mock(); cap.read.return_value = (True, image)
            cv2 = Mock(); cv2.VideoCapture.return_value = cap
            engine = Mock(); engine.ocr.return_value = [[[[200, 160], [360, 160], [360, 320], [200, 320]]]]
            factory = Mock(return_value=engine)
            with patch.dict('sys.modules', {'cv2': cv2, 'paddleocr': SimpleNamespace(PaddleOCR=factory)}):
                g.worker(manifest, root/'report.json')
            self.assertEqual(engine.ocr.call_args.kwargs, {'det': True, 'rec': False, 'cls': False})
            result = f.read_json(root/'report.json')['results'][0]
            self.assertEqual(result['detections'][0]['bbox'], dict(x=800, y=880, width=80, height=80))
            cap.release.assert_called_once()

    def test_resolve_reuses_ocr_and_only_probes_missing_geometry(self):
        import film_ocr
        import film_subtitle_lanes
        data, ids, samples, rows, _ = self.fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); video = root/'source.mp4'; video.write_bytes(b'fixture')
            data['source'].update(path=str(video), sha256=f.file_hash(video))
            old = root/'subtitle-regions/old'; old.mkdir(parents=True)
            f.atomic_json(old/'regions.json', {'spec': {'source': data['source'],
                'worker_revision': f.file_hash(Path(film_subtitle_lanes.__file__))}})
            f.atomic_json(old/'ocr.json', {'source': data['source'], 'sampled_frames': [s['frame'] for s in samples],
                'detections': [r for r in rows if r['text'] != '\u9519\u5b57']})
            before = copy.deepcopy(data)
            def worker(command, cuda):
                spec = f.read_json(command[command.index('--manifest')+1])
                self.assertEqual(len(spec['tasks']), 3)
                self.assertTrue(all(t['id'] == ids[2] for t in spec['tasks']))
                results = [{'id': t['id'], 'frame': t['frame'], 'detections': [
                    dict(frame=t['frame'], text='', detection_only=True,
                         bbox=dict(x=850, y=900, width=220, height=80))]} for t in spec['tasks']]
                f.atomic_json(command[-1], {'spec': spec, 'signature': f.digest(spec), 'results': results})
            probe = {'streams': [dict(codec_type='video', avg_frame_rate='30/1', r_frame_rate='30/1')]}
            with patch.object(f, 'load_job', return_value=(root, data)), patch.object(f, 'probe', return_value=probe), \
                    patch.object(f, 'ffmpeg'), patch.object(film_ocr, 'run_paddle', side_effect=worker) as run:
                rects, receipt = c.resolve('test', ids)
                self.assertEqual(rects[ids[2]], [834, 884, 252, 112])
                self.assertIn(ids[2], f.read_json(receipt['report'])['warnings'])
                self.assertEqual(c.resolve('test', ids), (rects, receipt))
                self.assertEqual(run.call_count, 1)
            self.assertEqual(data, before)

    def test_two_scales_only_missing_frames_and_preserve_successes(self):
        data, ids, samples, rows, _ = self.fixture()
        rows = [r for r in rows if r['text'] != '\u9519\u5b57']
        strict = c.select_captions(rows, samples, data['source'])
        positioned, lanes = g.apply_geometry(rows, samples, data, strict)
        seen = []
        def detect(root, source, tasks):
            seen.append(copy.deepcopy(tasks))
            return {(t['id'], t['frame']): ([dict(frame=t['frame'], text='', detection_only=True,
                bbox=dict(x=850, y=900, width=220, height=80))]
                if len(seen) == 2 or t == tasks[0] else []) for t in tasks}
        with patch.object(g, 'detect_crops', side_effect=detect):
            result, attempts = g.retry_positions(Path('.'), rows, samples, data, strict, positioned, lanes)
        self.assertTrue(result['complete'])
        self.assertEqual([len(t) for t in seen], [3, 2])
        self.assertEqual([{t['scale'] for t in group} for group in seen], [{2}, {3}])
        self.assertEqual({t['id'] for group in seen for t in group}, {ids[2]})
        for key in strict['rects']:
            self.assertEqual(result['rects'][key], strict['rects'][key])
        self.assertEqual(len(attempts), 2)

    def test_retry_stops_after_two_failures_and_without_a_lane_uses_recognition(self):
        data, ids, samples, rows, strict = self.fixture()
        strict['rects'] = {}  # Not enough anchors to choose detection-only geometry.
        positioned, lanes = g.apply_geometry(rows, samples, data, strict)
        def empty(root, source, tasks):
            return {(t['id'], t['frame']): [] for t in tasks}
        with patch.object(g, 'detect_crops', side_effect=empty) as detect:
            result, attempts = g.retry_positions(Path('.'), rows, samples, data, strict, positioned, lanes)
        self.assertIn(ids[2], result['issues'])
        self.assertEqual(detect.call_count, 2)
        self.assertEqual([{t['scale'] for t in a['tasks']} for a in attempts], [{.75}, {1.25}])
        self.assertTrue(all(t['recognize'] for a in attempts for t in a['tasks']))

    def test_recognition_retry_success_skips_second_scale(self):
        data, ids, samples, rows, strict = self.fixture()
        strict['rects'] = {}
        positioned, lanes = g.apply_geometry(rows, samples, data, strict)
        def detect(root, source, tasks):
            return {(t['id'], t['frame']): [dict(frame=t['frame'], text=t['text'], confidence=.99,
                bbox=dict(x=800, y=900, width=320, height=80))] for t in tasks}
        with patch.object(g, 'detect_crops', side_effect=detect) as run:
            result, _ = g.retry_positions(Path('.'), rows, samples, data, strict, positioned, lanes)
        self.assertNotIn(ids[2], result['issues'])
        self.assertEqual(run.call_count, 1)

    def test_mapping_scale_three(self):
        task = {'frame': 1, 'crop': [700, 800, 500, 250]}
        row = g.polygons_to_rows([[[300, 240], [540, 240], [540, 480], [300, 480]]], task, 3)[0]
        self.assertEqual(row['bbox'], dict(x=800, y=880, width=80, height=80))


if __name__ == '__main__':
    unittest.main()
