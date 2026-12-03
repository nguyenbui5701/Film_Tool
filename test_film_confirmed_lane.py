import argparse
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import filmdub as f
import film_confirmed_lane as lane
import film_subtitle_style as style
from film_ocr import convert_timeline


def evidence():
    return {'lane': {'id': 'lane_001', 'center_y': 932.5, 'median_text_height': 78,
                     'roi': [0, 870, 1920, 126]},
            'neighbors': [{'id': 'lane_002', 'center_y': 1027.5, 'median_text_height': 63,
                           'roi': [0, 980, 1920, 96]}]}


def item(sid, text, x, y, w, h, start=1260, end=1340, visual='white-outline'):
    box = dict(x=x, y=y, width=w, height=h)
    seg = {'id': sid, 'text': text, 'text_bbox': box, 'cover_bbox': copy.deepcopy(box),
           'first_visible_frame': start, 'last_visible_frame': end,
           'start_time': start/30, 'end_time': (end+1)/30, 'ocr_confidence': 'high'}
    return {'id': sid, 'text': text, 'segment': seg, 'cx': x+w/2, 'cy': y+870+h/2,
            'height': h, 'visual': visual, 'confidence': 'high', 'seconds': (end-start+1)/30,
            'samples': [{'kind': visual}, {'kind': visual}]}


def parts():
    return [item('ocr_039', '\u5927\u5bb6\u597d', 389, 14, 252, 94),
            item('ocr_040', '\u8bf7\u591a\u5173\u7167', 1205, 18, 324, 82),
            item('ocr_041', '\u6211\u53eb\u8bb8\u6696\u6696', 716, 20, 406, 78)]


class ConfirmedLaneTests(unittest.TestCase):
    def classify(self, rows):
        return lane.classify(rows, 1920, 30, evidence())

    def test_three_part_f04_caption_before_center_filter(self):
        _, rows, groups, _ = self.classify(parts())
        self.assertEqual([g['ids'] for g in groups], [['ocr_039', 'ocr_041', 'ocr_040']])
        self.assertTrue(all(r['status'] == 'subtitle' for r in rows))
        self.assertEqual(groups[0]['start'], 42)
        self.assertEqual(groups[0]['end'], 44.7)
        self.assertEqual(groups[0]['text'], '\u5927\u5bb6\u597d \u6211\u53eb\u8bb8\u6696\u6696 \u8bf7\u591a\u5173\u7167')

    def test_han_hallucination_needs_full_frame_evidence(self):
        r = item('bad', '\u4e0d', 1722, 87, 60, 39)
        self.assertEqual(self.classify([r])[1][0]['status'], 'review')
        for s in r['samples']:
            s['other_lane_continuation'] = True
        self.assertEqual(self.classify([r])[1][0]['status'], 'other-subtitle')

    def test_touching_boundary_alone_is_not_discarded(self):
        r = item('edge', '\u4f60\u597d', 850, 40, 200, 86)
        self.assertNotEqual(self.classify([r])[1][0]['status'], 'other-subtitle')

    def test_scene_text_is_separate_and_unknown_stays_review(self):
        book = item('book', '\u4f60\u597d', 1250, 45, 150, 37, visual='dark-on-light')
        self.assertEqual(self.classify([book])[1][0]['status'], 'screen-text')
        book['visual'] = 'unknown'
        self.assertEqual(self.classify([book])[1][0]['status'], 'review')

    def test_no_cross_lane_or_different_turn_merge(self):
        for change in ('y', 'timing', 'appearance', 'gap'):
            rows = parts()[:2]
            if change == 'y':
                rows[1]['cy'] += 90
            elif change == 'timing':
                rows[1]['segment']['first_visible_frame'] += 10
            elif change == 'appearance':
                rows[1]['visual'] = 'dark-on-light'
            else:
                rows[1]['segment']['text_bbox']['x'] += 400
            self.assertEqual(self.classify(rows)[2], [], change)

    def test_group_conversion_keeps_provenance_and_override_breaks_group(self):
        _, rows, groups, _ = self.classify(parts())
        raw = {'type': 'chinese-ocr-localization-timeline-v1', 'analysis': {},
               'video': dict(width=1920, height=126, total_frames=6473, frame_rate=30),
               'segments': [r['segment'] for r in rows]}
        before = copy.deepcopy(raw)
        report = dict(signature='s', confirmed_lane=evidence(), items=rows, caption_groups=groups)
        filtered, _, _ = style.apply_decisions(raw, report)
        data = {'source': dict(width=1920, height=1080, fps='30/1', frames=6473, duration=215.78,
                               sha256='source', video_start=0), 'lines': []}
        out, audit = convert_timeline(filtered, data, [0,870,1920,126], 6473)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]['ocr_segment_ids'], ['ocr_039', 'ocr_041', 'ocr_040'])
        self.assertEqual(len(out[0]['ocr_raw_texts']), 3)
        self.assertEqual(audit['overlapping_lines'], [])
        self.assertEqual(raw, before)
        filtered, excluded, _ = style.apply_decisions(raw, report, {'signature': 's', 'decisions': {'ocr_039':'other-subtitle'}})
        self.assertEqual(filtered['_confirmed_caption_groups'], [])
        self.assertEqual(excluded[0]['decision'], 'other-subtitle')
        with self.assertRaises(ValueError):
            style.apply_decisions(raw, report, {'signature': 'old', 'decisions': {}})

    def test_legacy_report_does_not_gain_groups_or_new_decisions(self):
        r = parts()[0]; r.update(status='review', reason='legacy')
        raw = {'segments':[r['segment']]}
        filtered, _, _ = style.apply_decisions(raw, {'signature':'s', 'items':[r]})
        self.assertNotIn('_confirmed_caption_groups', filtered)
        with self.assertRaises(ValueError):
            style.apply_decisions(raw, {'signature':'s', 'items':[r]},
                                  {'signature':'s', 'decisions':{r['id']:'other-subtitle'}})

    def test_confirmation_bound_to_source_and_report(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            report = {'source': {'sha256':'abc'}, 'candidates':[evidence()['lane'], *evidence()['neighbors']]}
            f.atomic_json(path/'subtitle-lanes.json', report)
            f.atomic_json(path/'confirmed.json', lane.confirmation(report, 'lane_001'))
            self.assertEqual(lane.context(path/'confirmed.json', report['source'])['lane']['id'], 'lane_001')
            with self.assertRaises(ValueError):
                lane.context(path/'confirmed.json', {'sha256':'def'})
            report['candidates'][0]['center_y'] += 1
            f.atomic_json(path/'subtitle-lanes.json', report)
            with self.assertRaises(ValueError):
                lane.context(path/'confirmed.json', report['source'])

    def test_safe_roi_trims_padding_and_refuses_overlapping_cores(self):
        report = {'candidates':[evidence()['lane'], *evidence()['neighbors']]}
        report['candidates'][1]['center_y'] = 1017
        roi = lane.safe_roi(report, 'lane_001')
        self.assertLess(roi[1]+roi[3], 996)
        self.assertGreaterEqual(roi[1]+roi[3], 971.5)
        report['candidates'][1]['center_y'] = 970
        with self.assertRaises(ValueError):
            lane.safe_roi(report, 'lane_001')

    def test_safe_roi_never_trims_observed_glyphs_to_fit_median(self):
        report = {'candidates':[evidence()['lane'], *evidence()['neighbors']]}
        report['candidates'][0]['glyph_bounds'] = [880, 999]
        with self.assertRaises(ValueError):
            lane.safe_roi(report, 'lane_001')

    def test_overlapping_alternatives_do_not_join_a_three_part_chain(self):
        rows = parts()
        duplicate = copy.deepcopy(rows[2])
        duplicate.update(id='duplicate', text='alternative')
        duplicate['segment']['id'] = 'duplicate'
        duplicate['segment']['text'] = 'alternative'
        _, _, groups, proposals = self.classify(rows+[duplicate])
        self.assertEqual(groups, [])
        self.assertEqual(len(proposals), 1)

    def test_near_synchronous_parts_are_proposed_not_extended(self):
        rows = [parts()[0], parts()[2]]
        rows[1]['segment']['first_visible_frame'] += 3
        _, _, groups, proposals = self.classify(rows)
        self.assertEqual(groups, [])
        self.assertEqual(len(proposals), 1)

    def test_ui_confirmation_requires_review_and_binds_revision(self):
        import film_ui
        from test_film_ui import config
        with tempfile.TemporaryDirectory() as name:
            root = Path(name); source = root/'jobs/source'
            c = config(root)
            s = {'path':c['video'], 'sha256':'x'}
            f.atomic_json(source/'dialogue.json', {'source':s})
            report = {'source':s, 'candidates':[evidence()['lane'], *evidence()['neighbors']]}
            f.atomic_json(source/'subtitle-lanes.json', report)
            f.atomic_json(root/'film_workflow.json', c)
            app = film_ui.Application(root)
            try:
                app.api('open', {'path':str(root/'film_workflow.json')})
                body = {'revision':app.revision(c), 'lane_id':'lane_001', 'lanes_revision':f.digest(report)}
                with self.assertRaises(ValueError):
                    app.api('confirm-lane', body)
                body['confirmed'] = True
                app.api('confirm-lane', body)
                new = app.config()
                self.assertEqual(new['subtitle_language_filter'], 'confirmed-lane')
                self.assertEqual(app.confirmed_lane(new)['lane']['id'], 'lane_001')
                self.assertEqual(f.read_json(source/'subtitle-lanes.json'), report)
                with self.assertRaises(ValueError):
                    app.api('confirm-lane', body)
                new['subtitle_lane'] = 'lane_002'
                with self.assertRaises(ValueError):
                    app.confirmed_lane(new)
            finally:
                app.tasks.close()

    def test_review_only_does_not_publish_or_modify_raw(self):
        import film_ocr
        from test_film_ocr import inputs
        data, roi, raw = inputs()
        with tempfile.TemporaryDirectory() as name:
            root = Path(name); audit = root/'source/ocr-run-test'
            f.atomic_json(audit/'paddle.timeline.json', raw)
            f.atomic_json(audit/'manifest.json', dict(source=data['source'], roi=roi, probe_only=False, expected_frames=300))
            before = (audit/'paddle.timeline.json').read_bytes()
            args = argparse.Namespace(command='import', job='source', new_job='new', audit_dir=str(audit),
                roi=roi, asr_assist='off', asr_fallback=False, subtitle_filter='off', review_only=True)
            with patch.object(f, 'JOBS', root), patch.object(f, 'load_job', return_value=(audit.parent, data)), \
                    patch.object(film_ocr, 'publish_job') as publish:
                film_ocr.process(args)
            publish.assert_not_called()
            self.assertEqual((audit/'paddle.timeline.json').read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
