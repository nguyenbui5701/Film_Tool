import copy
import unittest
from unittest.mock import patch

import film_subtitle_lanes as lanes
import film_screen_text as screen
import film_workflow as workflow


SOURCE = {'width': 1920, 'height': 1080, 'frames': 301, 'fps': '30/1', 'sha256': 'source'}
FRAMES = [0, 30, 60, 90, 120, 150, 180, 210, 240, 270, 300]


def detections(y=880, prefix='\u4f60\u597d'):
    return [{'frame': frame, 'text': prefix+str(i), 'confidence': .95,
             'bbox': {'x': 500, 'y': y, 'width': 800, 'height': 50}}
            for i, frame in enumerate(FRAMES)]


class LaneTests(unittest.TestCase):
    def test_fixed_lane_changes_text_and_preserves_source(self):
        rows = detections()
        before = copy.deepcopy(rows)
        result = lanes.lane_candidates(rows, SOURCE, FRAMES)
        self.assertEqual(len(result['candidates']), 1)
        self.assertEqual(result['recommended_id'], 'lane_001')
        self.assertEqual(result['candidates'][0]['roi'], [0, 870, 1920, 70])
        self.assertEqual(rows, before)

    def test_persistent_name_and_vertical_labels_not_selected_as_subtitles(self):
        names = detections(y=350)
        for d in names:
            d['text'] = '\u6797\u51ac\u68a8'
        vertical = detections(y=200)
        for d in vertical:
            d['bbox'].update(width=40, height=110)
        result = lanes.lane_candidates(detections()+names+vertical, SOURCE, FRAMES)
        self.assertEqual(len(result['candidates']), 1)
        self.assertEqual(len(result['ignored_for_lane_proposal']), len(vertical))

    def test_kana_row_excluded_but_two_han_lanes_are_ambiguous(self):
        japanese = detections(y=970, prefix='\u3042\u308a\u304c\u3068\u3046')
        result = lanes.lane_candidates(detections()+japanese, SOURCE, FRAMES)
        self.assertEqual(len(result['candidates']), 1)
        result = lanes.lane_candidates(detections()+detections(y=970), SOURCE, FRAMES)
        self.assertTrue(result['ambiguous'])
        self.assertIsNone(result['recommended_id'])
        report = {'type': 'filmdub-subtitle-lanes-v1', 'source': SOURCE, **result}
        with self.assertRaisesRegex(ValueError, 'unambiguous'):
            lanes.selected_roi(report, SOURCE)
        self.assertEqual(lanes.selected_roi(report, SOURCE, 'lane_002')[1], 960)

    def test_report_for_other_source_rejected(self):
        report = {'type': 'filmdub-subtitle-lanes-v1', 'source': SOURCE,
                  **lanes.lane_candidates(detections(), SOURCE, FRAMES)}
        with self.assertRaisesRegex(ValueError, 'different source'):
            lanes.selected_roi(report, {**SOURCE, 'sha256': 'different'})

    def test_alternating_nearby_baselines_share_a_safe_union_roi(self):
        rows = detections(y=940)[:5]+detections(y=910)[5:]
        result = lanes.lane_candidates(rows, SOURCE, FRAMES)
        self.assertEqual(len(result['candidates']), 1)
        self.assertEqual(result['candidates'][0]['roi'], [0, 900, 1920, 100])
        self.assertEqual(result['candidates'][0]['observed_frames'], FRAMES)

    def test_simultaneous_nearby_lanes_are_never_united(self):
        result = lanes.lane_candidates(detections(y=940)+detections(y=910), SOURCE, FRAMES)
        self.assertEqual(len(result['candidates']), 2)
        self.assertTrue(result['ambiguous'])

    def test_distant_alternating_lanes_remain_separate(self):
        result = lanes.lane_candidates(detections(y=940)[:5]+detections(y=800)[5:], SOURCE, FRAMES)
        self.assertEqual(len(result['candidates']), 2)

    def test_sparse_or_short_lived_text_has_no_default_recommendation(self):
        result = lanes.lane_candidates(detections()[:3], SOURCE, FRAMES)
        self.assertIsNone(result['recommended_id'])
        self.assertTrue(result['human_review_required'])

    def test_samples_span_entire_video_are_unique_and_bounded(self):
        frames = lanes.sample_frames(7290, 48)
        self.assertEqual(len(frames), 48)
        self.assertEqual((frames[0], frames[-1]), (0, 7289))
        self.assertEqual(lanes.sample_frames(3, 48), [0, 1, 2])
        with self.assertRaises(ValueError):
            lanes.sample_frames(100, 1)

    def test_screen_motion_geometry_is_kept_and_never_becomes_dialogue(self):
        def seg(sid, y):
            return {'id': sid, 'text': '\u59d3\u540d', 'text_bbox': {'x': 100, 'y': y, 'width': 50, 'height': 100},
                    'bbox_keyframes': []}
        outside, inside, crossing = seg('a', 200), seg('b', 880), seg('c', 100)
        crossing['bbox_keyframes'] = [{'frame': 30, 'text_bbox': inside['text_bbox']}]
        raw = {'type': 'chinese-ocr-localization-timeline-v1',
               'video': {'width': 1920, 'height': 1080, 'frame_rate': 30, 'total_frames': 301},
               'analysis': {}, 'segments': [outside, inside, crossing]}
        before = copy.deepcopy(raw)
        result = screen.partition_timeline(raw, SOURCE, [0, 870, 1920, 90])
        self.assertEqual(result['segments'], [outside])
        self.assertEqual(result['film_review']['crosses_dialogue_lane_ids'], ['c'])
        self.assertFalse(result['film_review']['dub'])
        self.assertEqual(raw, before)

    def test_auto_prepare_uses_discovery_without_overwriting_manual_config(self):
        config = workflow.f.read_json(workflow.f.ROOT/'film_workflow.example.json')
        config['chinese_roi'] = 'auto'
        args = workflow.parser().parse_args(['prepare', '--dry-run'])
        flow = workflow.Workflow(config, args)
        with patch.object(flow, 'load', return_value=(None, {'lines': []})), patch.object(flow, 'run') as run:
            flow.execute('prepare')
            self.assertEqual(run.call_args.args[0:2], ('film_subtitle_lanes.py', 'discover'))
            self.assertNotIn('--roi', run.call_args.args)


if __name__ == '__main__':
    unittest.main()
