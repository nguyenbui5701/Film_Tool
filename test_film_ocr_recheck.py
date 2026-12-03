import copy
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import filmdub as f
import film_ocr_recheck as r


def row(key, start, end, text='\u540c\u4e00\u53e5', x=800, width=320):
    return {'id': key, 'start': start, 'end': end, 'original': text, 'spoken_vi': 'A sentence',
            'caption_bbox': dict(x=x, y=940, width=width, height=60), 'dub': True}


def inputs(rows=None):
    data = {'language': 'zh', 'source': {'path': 'source.mp4', 'sha256': 'abc', 'width': 1920,
                'height': 1080, 'frames': 6000, 'fps': '60/1', 'duration': 100, 'video_start': 0},
            'ocr_provenance': {'roi': [0, 938, 1920, 122]},
            'lines': rows or [row('a', 10, 10.1), row('b', 10.1, 10.4), row('c', 10.4, 11)]}
    report = {'type': 'filmdub-render-timing-issues-v1', 'script': f.script_signature(data),
              'issues': [{'id': data['lines'][0]['id']}]}
    return data, report


def detection(text='\u540c\u4e00\u53e5', x=800, width=320, y=936, height=68):
    return {'text': text, 'confidence': .99, 'bbox': dict(x=x, y=y, width=width, height=height)}


class RecheckTests(unittest.TestCase):
    def test_selects_whole_fragment_chain_without_modifying_job(self):
        data, report = inputs()
        before = copy.deepcopy(data)
        plan = r.make_plan(data, report)
        self.assertEqual(plan['selected_line_ids'], ['a', 'b', 'c'])
        self.assertEqual(len(plan['windows']), 1)
        self.assertEqual(plan['windows'][0]['first_frame'], 564)
        self.assertEqual(plan['windows'][0]['end_frame'], 696)
        self.assertLess(plan['roi'][1], 938)
        self.assertEqual(data, before)

    def test_stale_report_rejected(self):
        data, report = inputs()
        data['lines'][0]['original'] = 'changed'
        with self.assertRaisesRegex(ValueError, 'stale'):
            r.make_plan(data, report)

    def test_distant_repeat_and_other_position_not_selected(self):
        data, report = inputs([row('a', 10, 10.1), row('b', 11, 12), row('c', 12, 13, x=200)])
        plan = r.make_plan(data, report)
        self.assertEqual(plan['selected_line_ids'], ['a'])

    def test_adjacent_requests_share_one_window_and_edges_are_bounded(self):
        data, report = inputs([row('a', 0, 1), row('b', 1.1, 2), row('z', 99, 100)])
        report['issues'] = [{'id': x} for x in ('a', 'b', 'z')]
        plan = r.make_plan(data, report)
        self.assertEqual(len(plan['windows']), 2)
        self.assertEqual(plan['windows'][0]['first_frame'], 0)
        self.assertEqual(plan['windows'][-1]['end_frame'], 6000)
        r.validate_plan(plan)

    def test_invalid_ids_roi_and_windows_fail(self):
        data, report = inputs()
        with self.assertRaises(ValueError):
            r.make_plan(data, report, line_ids=['missing'])
        with self.assertRaises(ValueError):
            r.make_plan(data, report, roi=[0, 900, 1920, 400])
        plan = r.make_plan(data, report)
        plan['windows'][0]['id'] = '../outside'
        with self.assertRaises(ValueError):
            r.validate_plan(plan)

    def test_one_continuous_caption_proposes_merge_for_three_old_lines(self):
        data, report = inputs()
        plan = r.make_plan(data, report, padding=0)
        window = plan['windows'][0]
        frames = [{'frame': i, 'detections': [detection()]} for i in range(600, 660)]
        out = r.summarize_window(plan, window, frames)
        self.assertEqual(len(out['observed_runs']), 1)
        run = out['observed_runs'][0]
        self.assertEqual((run['start'], run['end']), (10, 11))
        self.assertEqual(run['overlapping_line_ids'], ['a', 'b', 'c'])
        self.assertEqual(run['proposal'], 'merge_candidate')
        self.assertFalse(run['approved'])
        self.assertTrue(run['touches_window_edge'])

    def test_blank_frames_or_changed_words_break_continuity(self):
        data, report = inputs()
        plan = r.make_plan(data, report)
        frames = [{'frame': i, 'detections': [] if i == 604 else [detection(
            '\u4f60\u597d' if i >= 607 else '\u540c\u4e00\u53e5')]} for i in range(600, 610)]
        out = r.summarize_window(plan, plan['windows'][0], frames)
        self.assertEqual(len(out['observed_runs']), 3)
        self.assertEqual(out['observed_runs'][0]['end_frame'], 604)

    def test_punctuation_variants_share_lexical_run(self):
        data, report = inputs()
        plan = r.make_plan(data, report)
        frames = [{'frame': 600, 'detections': [detection('\u54e5?')]},
                  {'frame': 601, 'detections': [detection('\u54e5??')]}]
        out = r.summarize_window(plan, plan['windows'][0], frames)
        self.assertEqual(len(out['observed_runs']), 1)

    def test_background_below_caption_not_joined(self):
        found = r.caption_at_frame([detection(), detection('\u5546\u54c1', y=1030, height=20)],
                                   [row('a', 0, 1)], 1920)
        self.assertEqual(found['text'], '\u540c\u4e00\u53e5')

    def test_incomplete_or_wrong_plan_cache_is_rejected(self):
        data, report = inputs()
        plan = r.make_plan(data, report)
        w = plan['windows'][0]
        result = {'plan_hash': f.digest(plan), 'window': w,
                  'frames': [{'frame': i, 'detections': []} for i in range(w['first_frame'], w['end_frame'])]}
        self.assertTrue(r.validate_result(result, plan, w))
        result['frames'].pop()
        self.assertFalse(r.validate_result(result, plan, w))
        result['plan_hash'] = 'old'
        self.assertFalse(r.validate_result(result, plan, w))

    def test_source_offset_is_applied_once(self):
        data, report = inputs()
        data['source']['video_start'] = .5
        plan = r.make_plan(data, report, padding=0)
        self.assertEqual(plan['windows'][0]['first_frame'], 570)
        out = r.summarize_window(plan, plan['windows'][0], [
            {'frame': 570, 'detections': [detection()]}])
        self.assertEqual(out['observed_runs'][0]['start'], 10)

    def test_worker_writes_complete_evidence_and_resumes_without_ocr(self):
        data, report = inputs([row('a', 10, 10.05)])
        plan = r.make_plan(data, report, padding=0)
        class Frame:
            shape = (1080, 1920, 3)

            def __getitem__(self, key):
                return self

        cap = Mock()
        cap.get.return_value = 600
        cap.read.return_value = (True, Frame())
        cv = SimpleNamespace(VideoCapture=Mock(return_value=cap), CAP_PROP_POS_FRAMES=1,
            IMWRITE_JPEG_QUALITY=2, resize=lambda *args: Frame(),
            imencode=lambda *args: (True, SimpleNamespace(tobytes=lambda: b'preview')))
        engine = Mock()
        # Points are in the resized ROI, not in the original source image.
        engine.ocr.return_value = [[[[[1200, 63], [1680, 63], [1680, 165], [1200, 165]],
                                      ['\u540c\u4e00\u53e5', .99]]]]
        paddle = SimpleNamespace(PaddleOCR=Mock(return_value=engine))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'plan.json'
            f.atomic_json(path, plan)
            with patch.dict('sys.modules', {'cv2': cv, 'paddleocr': paddle}), \
                    patch.object(f, 'file_hash', return_value='abc'):
                r.worker(path)
                self.assertEqual(engine.ocr.call_count, 3)
                out = f.read_json(path.parent/'review.json')
                self.assertFalse(out['applied'])
                self.assertEqual(out['windows'][0]['observed_runs'][0]['evidence_frames'], 3)
                r.worker(path)
                self.assertEqual(engine.ocr.call_count, 3)
                self.assertEqual(paddle.PaddleOCR.call_count, 1)
            self.assertEqual(f.read_json(path), plan)
            self.assertEqual(len(list(path.parent.glob('*.jpg'))), 3)


if __name__ == '__main__':
    unittest.main()
