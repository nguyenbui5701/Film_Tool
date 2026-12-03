import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import filmdub as f
import film_subtitle_style as s


def sample(i, **kwargs):
    return dict(id=f'ocr_{i:03}', text='long subtitle', visual='white-outline',
                confidence='high', seconds=1, cx=960, cy=950, height=60, **kwargs)


class StyleTests(unittest.TestCase):
    def test_anchors_short_dialogue_and_non_dialogue(self):
        rows = [sample(i) for i in range(3)]
        rows += [{**sample(3), 'text': 'Hi', 'seconds': .15},
                 {**sample(4), 'visual': 'colored', 'cx': 300, 'height': 30},
                 {**sample(5), 'visual': 'dark-on-light', 'height': 24},
                 {**sample(6), 'visual': 'unknown'},
                 {**sample(7), 'visual': 'colored'}]
        model, classified = s.classify(rows, 1920)
        self.assertEqual(model['anchors'], 3)
        self.assertEqual([r['status'] for r in classified],
                         ['subtitle']*4 + ['screen-text', 'screen-text', 'review', 'review'])

    def test_no_model_does_not_discard_text(self):
        model, rows = s.classify([sample(0), sample(1)], 1920)
        self.assertIsNone(model)
        self.assertTrue(all(r['status'] == 'review' for r in rows))

    def test_samples_inside_absolute_visibility(self):
        self.assertEqual(s.sample_frames({'first_visible_frame': 7, 'last_visible_frame': 7}), [7])
        self.assertEqual(s.sample_frames({'first_visible_frame': 100, 'last_visible_frame': 110}), [102, 105, 108])

    def test_decisions_are_explicit_and_preserve_raw(self):
        raw = {'segments': [{'id': 'a', 'text': 'A'}, {'id': 'b', 'text': 'B'}, {'id': 'c', 'text': 'C'}]}
        before = copy.deepcopy(raw)
        report = {'signature': 'sig', 'items': [{'id': 'a', 'status': 'subtitle'},
                  {'id': 'b', 'status': 'screen-text'}, {'id': 'c', 'status': 'review'}]}
        result, excluded, pending = s.apply_decisions(raw, report)
        self.assertEqual(pending, ['c'])
        self.assertEqual([x['id'] for x in excluded], ['b'])
        result, _, pending = s.apply_decisions(raw, report, {'signature': 'sig',
                                              'decisions': {'b': 'subtitle', 'c': 'screen-text'}})
        self.assertEqual([x['id'] for x in result['segments']], ['a', 'b'])
        self.assertFalse(pending)
        self.assertEqual(raw, before)
        for decision in ({'signature': 'old', 'decisions': {}},
                         {'signature': 'sig', 'decisions': {'absent': 'subtitle'}},
                         {'signature': 'sig', 'decisions': {'a': 'delete'}}):
            with self.assertRaises(ValueError):
                s.apply_decisions(raw, report, decision)

    def test_off_is_backward_compatible(self):
        from argparse import Namespace
        raw = {'segments': []}
        with patch.object(f, 'file_hash', side_effect=AssertionError('No video I/O when off')):
            self.assertEqual(s.filter_timeline(raw, {}, [], Path('.'), Namespace()), (raw, None))

    def test_workflow_forwards_opt_in_filter(self):
        from film_workflow import Workflow
        workflow = Workflow.__new__(Workflow)
        workflow.c = {'subtitle_filter': 'white-outline'}
        options = workflow.crop_options()
        self.assertEqual(options[options.index('--subtitle-filter')+1], 'white-outline')
        workflow.c = {}
        options = workflow.crop_options()
        self.assertEqual(options[options.index('--subtitle-filter')+1], 'off')

    def test_pending_blocks_publish_and_uses_cached_analysis(self):
        from argparse import Namespace
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'video.mp4'
            source.write_bytes(b'fixture')
            raw = {'segments': [{'id': 'a', 'text': 'a'}]}
            data = {'source': {'path': str(source), 'sha256': f.file_hash(source)}}
            args = Namespace(subtitle_filter='white-outline')

            def worker(command, _):
                manifest = f.read_json(command[command.index('--manifest')+1])
                output = Path(command[command.index('--output')+1])
                f.atomic_json(output/'report.json', {'signature': manifest['signature'],
                    'items': [{'id': 'a', 'status': 'review'}]})

            with patch('film_ocr.run_paddle', side_effect=worker) as call:
                for _ in range(2):
                    with self.assertRaisesRegex(ValueError, 'needs decisions'):
                        s.filter_timeline(raw, data, [0, 0, 10, 10], root, args)
                self.assertEqual(call.call_count, 1)


try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None


@unittest.skipUnless(cv2 is not None, 'Run in existing OCR Python for pixel tests')
class PixelTests(unittest.TestCase):
    def text_image(self, background, ink, outline=False):
        image = np.full((60, 240, 3), background, dtype=np.uint8)
        if outline:
            cv2.putText(image, 'SUB TEST', (2, 47), cv2.FONT_HERSHEY_SIMPLEX, 1.25, (0, 0, 0), 7)
        cv2.putText(image, 'SUB TEST', (2, 47), cv2.FONT_HERSHEY_SIMPLEX, 1.25, ink, 3)
        return image

    def test_white_outlined_text(self):
        image = self.text_image(115, (255, 255, 255), True)
        self.assertEqual(s.appearance(image)['kind'], 'white-outline')

    def test_black_on_paper_not_white_subtitle(self):
        self.assertNotEqual(s.appearance(self.text_image(220, (10, 10, 10)))['kind'], 'white-outline')

    def test_plain_white_background_not_subtitle(self):
        self.assertNotEqual(s.appearance(np.full((50, 200, 3), 255, np.uint8))['kind'], 'white-outline')

    def test_single_wide_glyph_in_tight_crop(self):
        image = np.full((100, 100, 3), 120, np.uint8)
        # Connected, outlined strokes wider than 60% of the crop.
        for color, thickness in (((0, 0, 0), 20), ((255, 255, 255), 10)):
            cv2.line(image, (12, 48), (87, 48), color, thickness)
            cv2.line(image, (50, 12), (50, 88), color, thickness)
        self.assertEqual(s.appearance(image)['kind'], 'white-outline')

    def test_paper_border_is_not_a_white_glyph(self):
        image = np.full((100, 100, 3), 230, np.uint8)
        cv2.line(image, (12, 48), (87, 48), (0, 0, 0), 10)
        cv2.line(image, (50, 12), (50, 88), (0, 0, 0), 10)
        self.assertNotEqual(s.appearance(image)['kind'], 'white-outline')


if __name__ == '__main__':
    unittest.main()
