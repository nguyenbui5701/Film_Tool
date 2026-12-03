import copy
import unittest

import film_confirmed_lane as lane
from test_film_confirmed_lane import item


def caption(sid, first, last, visual='unknown', height=60):
    row = item(sid, '\u4f60\u597d\u5417', 810, 72-height/2, 300, height,
               start=first, end=last, visual=visual)
    row['segment']['observation_source_counts'] = {'ocr': 6, 'reuse': 2}
    row['samples'] = [{'kind': visual, 'light_ratio': .5}, {'kind': visual, 'light_ratio': .5}]
    return row


class CaptionStyleContinuityTests(unittest.TestCase):
    def classify(self, rows):
        evidence = {'lane': {'id': 'lane_001', 'center_y': 942, 'median_text_height': 53},
                    'neighbors': [{'center_y': 1005, 'median_text_height': 40}]}
        return lane.classify(rows, 1920, 30, evidence)[1]

    def test_two_pixel_upper_height_slack_not_general_size_relaxation(self):
        rows = [caption('rounding', 0, 29, 'white-outline', 72),
                caption('too_tall', 40, 69, 'white-outline', 75),
                caption('too_small', 80, 109, 'white-outline', 32)]
        result = self.classify(rows)
        self.assertEqual([r['status'] for r in result], ['subtitle', 'review', 'review'])
        for sample in rows[0]['samples']:
            sample['other_lane_continuation'] = True
        self.assertEqual(self.classify(rows)[0]['status'], 'other-subtitle')

    def test_adjacent_exact_caption_recovers_without_changing_text_timing_or_metrics(self):
        for direction in (1, -1):
            target = caption('target', 80, 99)
            donor = caption('donor', 100, 120, 'white-outline') if direction == 1 else caption('donor', 50, 79, 'white-outline')
            before = copy.deepcopy(target)
            result = self.classify([target, donor])[0]
            self.assertEqual(result['status'], 'subtitle')
            self.assertEqual(result['style_witness_ids'], ['donor'])
            self.assertEqual(result['visual'], 'unknown')
            self.assertEqual(result['samples'], before['samples'])
            self.assertEqual(result['segment'], before['segment'])
            self.assertEqual(target, before)

    def test_no_cascade_and_reanalysis_is_idempotent(self):
        rows = [caption('a', 60, 79), caption('b', 80, 99), caption('c', 100, 120, 'white-outline')]
        result = self.classify(rows)
        self.assertEqual([r['status'] for r in result], ['review', 'subtitle', 'subtitle'])
        self.assertEqual(self.classify(result), result)
        reverse = {r['id']: r['status'] for r in self.classify(list(reversed(rows)))}
        self.assertEqual(reverse, {r['id']: r['status'] for r in result})

    def test_conservative_rejections(self):
        for case in ('text', 'gap', 'overlap', 'other_lane', 'width', 'position', 'confidence',
                     'single_char', 'dark', 'error', 'reuse_only', 'donor_reuse', 'donor_short', 'colored'):
            target, donor = caption('target', 80, 99), caption('donor', 100, 120, 'white-outline')
            if case == 'text': donor['text'] += '\u554a'
            elif case == 'gap': donor['segment']['first_visible_frame'] = 103
            elif case == 'overlap': donor['segment']['first_visible_frame'] = 99
            elif case == 'other_lane': target['samples'][0]['other_lane_continuation'] = True
            elif case == 'width': target['segment']['text_bbox']['width'] = 200
            elif case == 'position': target['cx'] += 40
            elif case == 'confidence': target['confidence'] = 'medium'
            elif case == 'single_char': target['text'] = donor['text'] = '\u53e3'
            elif case == 'dark':
                for s in target['samples']: s['light_ratio'] = 0
            elif case == 'error': target['samples'][0]['error'] = 'decode failed'
            elif case == 'reuse_only': target['segment']['observation_source_counts']['ocr'] = 0
            elif case == 'donor_reuse': donor['segment']['observation_source_counts']['ocr'] = 0
            elif case == 'donor_short': donor['seconds'] = .06
            elif case == 'colored': target['visual'] = 'colored'
            with self.subTest(case=case):
                result = self.classify([target, donor])[0]
                self.assertEqual(result['status'], 'review')
                self.assertNotIn('style_witness_ids', result)

    def test_other_row_and_y_shift_not_recovered(self):
        target = caption('target', 80, 99)
        target['cy'] += 25
        result = self.classify([target, caption('donor', 100, 120, 'white-outline')])[0]
        self.assertEqual(result['status'], 'review')

    def test_dark_on_light_requires_bright_samples_and_direct_adjacent_witness(self):
        target = caption('target', 98, 99, 'dark-on-light')
        for s in target['samples']:
            s['light_ratio'] = .83
        donor = caption('donor', 100, 120, 'white-outline')
        result = self.classify([target, donor])[0]
        self.assertEqual(result['status'], 'subtitle')
        self.assertEqual(result['style_witness_ids'], ['donor'])
        self.assertEqual(result['visual'], 'dark-on-light')
        self.assertEqual(result['segment'], target['segment'])
        self.assertEqual(self.classify([target])[0]['status'], 'review')
        for mutation in ('text', 'position', 'gap', 'medium', 'dim', 'error'):
            a, b = copy.deepcopy(target), copy.deepcopy(donor)
            if mutation == 'text': b['text'] += '\u554a'
            elif mutation == 'position': a['cx'] += 60
            elif mutation == 'gap': b['segment']['first_visible_frame'] = 103
            elif mutation == 'medium': a['confidence'] = 'medium'
            elif mutation == 'dim': a['samples'][0]['light_ratio'] = .5
            else: a['samples'][0]['error'] = 'decode failed'
            with self.subTest(mutation=mutation):
                self.assertEqual(self.classify([a, b])[0]['status'], 'review')

    def test_dark_recovery_does_not_cascade(self):
        rows = [caption('a', 60, 79, 'dark-on-light'), caption('b', 80, 99, 'dark-on-light'),
                caption('donor', 100, 120, 'white-outline')]
        for row in rows[:2]:
            for s in row['samples']: s['light_ratio'] = .83
        result = self.classify(rows)
        self.assertEqual([r['status'] for r in result], ['review', 'subtitle', 'subtitle'])
        self.assertEqual(self.classify(result), result)

    def test_subtitle_geometry_does_not_approve_weak_or_foreign_recognition(self):
        for text, confidence, code in [
            ('\uff08PY\u5c45\uff09', 'medium', 'brief_mixed_script'),
            ('\u4f60\u597d', 'medium', 'weak_ocr_recognition'),
            ('\u4f60\u597d', 'low', 'weak_ocr_recognition'),
            ('\uad8c\uc2dc\ud604', 'high', 'non_chinese_script'),
        ]:
            row = caption('suspect', 115, 117, 'white-outline')
            row.update(text=text, confidence=confidence)
            with self.subTest(text=text, confidence=confidence):
                result = self.classify([row])[0]
                self.assertEqual(result['status'], 'review')
                self.assertIn(code, result['recognition_review_flags'])

    def test_legitimate_latin_name_and_brief_chinese_not_blanket_rejected(self):
        row = caption('valid', 80, 109, 'white-outline')
        row['text'] = 'VIP\u5ba2\u6237'
        self.assertEqual(self.classify([row])[0]['status'], 'subtitle')
        short = caption('brief', 80, 82, 'white-outline')
        short['text'] = '\u4f60\u597d'
        self.assertEqual(self.classify([short])[0]['status'], 'subtitle')

    def test_spatial_caption_group_cannot_bypass_recognition_review(self):
        from test_film_confirmed_lane import parts, evidence
        rows = parts()
        rows[1]['confidence'] = 'medium'
        _, result, groups, _ = lane.classify(rows, 1920, 30, evidence())
        self.assertEqual(result[1]['status'], 'review')
        self.assertFalse(any(rows[1]['id'] in g['ids'] for g in groups))


if __name__ == '__main__':
    unittest.main()
