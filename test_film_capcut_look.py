import copy
import json
from pathlib import Path
import tempfile
import unittest

import filmdub as f
from film_capcut_look import load_look, add_caption_blur, verify_caption_blur, portrait_look, caption_blur_span, region_look


class SubtitleLookTests(unittest.TestCase):
    def test_single_line_expands_frame_without_changing_glyph_style(self):
        from film_capcut_look import single_line_text_frame
        material = {'type': 'subtitle', 'line_max_width': .82, 'fixed_width': 300,
                    'fixed_height': 100, 'oneline_cutoff': True, 'font_size': 11, 'text_size': 30,
                    'content': json.dumps({'text': 'A long sentence.', 'styles': [{'size': 11}]}),
                    'text_color': '#f0ff00', 'border_width': .06}
        before = copy.deepcopy(material)
        self.assertTrue(single_line_text_frame(material, {'text': 'A long sentence.', 'source_line_count': 1}))
        self.assertEqual(material['type'], 'text')
        self.assertEqual(material['line_max_width'], 1.0)
        self.assertEqual(material['fixed_width'], -1.0)
        self.assertFalse(material['oneline_cutoff'])
        for key in ('content', 'font_size', 'text_size', 'text_color', 'border_width'):
            self.assertEqual(material[key], before[key])

    def test_multiline_and_screen_text_keep_explicit_layout(self):
        from film_capcut_look import single_line_text_frame
        for cue in ({'text': 'First\nSecond'}, {'text': 'One translation', 'source_line_count': 2},
                    {'text': 'Name', 'kind': 'screen-text'}):
            material = {'type': 'subtitle', 'line_max_width': .82, 'fixed_width': 300}
            before = copy.deepcopy(material)
            self.assertFalse(single_line_text_frame(material, cue))
            self.assertEqual(material, before)
    def test_manual_region_4_by_3_maps_source_mask_and_canvas_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.fixture(root)
            look = load_look(root)
            before = copy.deepcopy(look)
            result = region_look(look, {'width': 1440, 'height': 1080},
                                 {'width': 1080, 'height': 1920}, [448, 954, 464, 60])
            text = result['text_segment']['clip']['transform']
            mask = result['mask']['config']
            fit_scale = min(1080/1440, 1920/1080)
            self.assertAlmostEqual(text['x'], (680-720)*fit_scale/540)
            self.assertAlmostEqual(text['y'], -2*(984-540)*fit_scale/1920)
            self.assertAlmostEqual(mask['centerX'], 2*680/1440-1)
            self.assertAlmostEqual(mask['centerY'], 1-2*984/1080)
            self.assertAlmostEqual(mask['width'], 464/1440)
            self.assertAlmostEqual(mask['height'], 60/1080)
            self.assertEqual(result['layout']['fit_canvas_size'], [464*fit_scale, 60*fit_scale])
            self.assertEqual(look, before)
            for rect in (None, [-1, 0, 100, 100], [0, 1000, 100, 100], [0, 0, float('nan'), 10]):
                with self.assertRaises(ValueError):
                    region_look(look, {'width': 1440, 'height': 1080}, result['canvas'], rect)

    def test_source_mask_and_text_project_to_same_canvas_pixels_for_all_ratios(self):
        from film_capcut_look import source_fit_scale
        look = {'text_segment': {'clip': {}}, 'mask': {'config': {}}, 'canvas': {}}
        for sw, sh in ((1080, 1920), (720, 1280), (1440, 1080), (1920, 1080), (1080, 1080)):
            for cw, ch in ((1080, 1920), (1920, 1080)):
                with self.subTest(source=(sw, sh), canvas=(cw, ch)):
                    source, canvas = dict(width=sw, height=sh), dict(width=cw, height=ch)
                    rect = [.25*sw, .85*sh, .4*sw, .06*sh]
                    result = region_look(look, source, canvas, rect)
                    text, mask = result['text_segment']['clip']['transform'], result['mask']['config']
                    scale = source_fit_scale(source, canvas)
                    self.assertAlmostEqual(text['x']*cw/2, mask['centerX']*sw*scale/2)
                    self.assertAlmostEqual(text['y']*ch/2, mask['centerY']*sh*scale/2)
                    self.assertAlmostEqual(mask['width']*sw*scale, rect[2]*scale)
                    self.assertAlmostEqual(mask['height']*sh*scale, rect[3]*scale)

    def test_food8_manual_box_uses_fit_not_cover(self):
        look = {'text_segment': {'clip': {}}, 'mask': {'config': {}}, 'canvas': {}}
        result = region_look(look, dict(width=1440, height=1080),
                             dict(width=1080, height=1920), [610, 940, 330, 96])
        self.assertAlmostEqual(result['text_segment']['clip']['transform']['y'], -.35)
        self.assertAlmostEqual(result['mask']['config']['width'], 330/1440)
        self.assertAlmostEqual(result['mask']['config']['height'], 96/1080)

    def test_blur_rounding_at_video_boundaries_preserves_caption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.fixture(root)
            main = {'material_id': 'video', 'source_timerange': {'start': 2000000, 'duration': 33966667},
                    'target_timerange': {'start': 333, 'duration': 33966667}, 'volume': 1}
            cues = [{'raw_segment_id': 'line_001', 'target_timerange': {'start': 0, 'duration': 1000000}},
                    {'raw_segment_id': 'line_022', 'target_timerange': {'start': 33067000, 'duration': 900333}}]
            before = copy.deepcopy(cues)
            draft = {'tracks': [{'type': 'video', 'segments': [main]}],
                     'materials': {'videos': [{'id': 'video'}]}}
            add_caption_blur(draft, cues, load_look(root))
            verify_caption_blur(draft, cues)
            self.assertEqual([c['target_timerange'] for c in cues], [c['target_timerange'] for c in before])
            overlay = draft['tracks'][2]['segments']
            self.assertEqual(overlay[0]['target_timerange']['start'], 333)
            self.assertEqual(overlay[0]['source_timerange']['start'], 2000000)
            end = overlay[1]['source_timerange']['start']+overlay[1]['source_timerange']['duration']
            self.assertEqual(end, 2000000+33966667)

    def test_partial_caption_masks_do_not_replace_template_mask_for_other_cues(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.fixture(root)
            look = load_look(root)
            look['caption_masks'] = {'line_002': copy.deepcopy(look['mask']['config'])}
            main = {'material_id': 'video', 'source_timerange': {'start': 0, 'duration': 2000000},
                    'target_timerange': {'start': 0, 'duration': 2000000}, 'volume': 1}
            cues = [{'raw_segment_id': 'line_001', 'target_timerange': {'start': 0, 'duration': 1000000}},
                    {'raw_segment_id': 'line_002', 'target_timerange': {'start': 1000000, 'duration': 1000000}}]
            draft = {'tracks': [{'type': 'video', 'segments': [main]}], 'materials': {'videos': [{'id': 'video'}]}}
            add_caption_blur(draft, cues, look)
            overlay_masks = draft['materials']['common_mask']
            self.assertEqual(len(overlay_masks), 2)
            verify_caption_blur(draft, cues)

    def test_food1_tail_rounding_and_real_overruns(self):
        main = {'source_timerange': {'start': 0, 'duration': 33966667},
                'target_timerange': {'start': 0, 'duration': 33966667}}
        cue = {'raw_segment_id': 'line_022', 'target_timerange': {'start': 33067000, 'duration': 900000}}
        self.assertEqual(caption_blur_span(main, cue), {'start': 33067000, 'duration': 899667})
        for start, duration in [(33067000, 901000), (-1001, 1000000), (33966667, 333), (0, 0)]:
            cue['target_timerange'] = {'start': start, 'duration': duration}
            with self.assertRaisesRegex(ValueError, 'outside the source video frames'):
                caption_blur_span(main, cue)

    def test_portrait_region_aligns_text_and_mask_without_mutating_look(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.fixture(root)
            look = load_look(root)
            before = copy.deepcopy(look)
            for width, height in [(1080, 1920), (720, 1280)]:
                for rect in (None, [width*.1, height*.8, width*.8, height*.06]):
                    adjusted = portrait_look(look, {'width': width, 'height': height}, rect)
                    mask = adjusted['mask']['config']
                    transform = adjusted['text_segment']['clip']['transform']
                    self.assertAlmostEqual(transform['x'], mask['centerX'])
                    self.assertAlmostEqual(transform['y'], mask['centerY'])
                    self.assertAlmostEqual(mask['height'], .08 if rect is None else .06)
                    self.assertEqual(adjusted['layout']['position_source'], 'preset' if rect is None else 'manual')
                    self.assertEqual(adjusted['text_material'], look['text_material'])
                    self.assertEqual(adjusted['effect'], look['effect'])
            self.assertEqual(look, before)

    def test_portrait_rejects_wrong_source_or_invalid_rectangle(self):
        with self.assertRaisesRegex(ValueError, '9:16 source'):
            portrait_look({}, {'width': 1920, 'height': 1080})
        for rect in ([0, 0, 1081, 100], [0, -1, 100, 100], [0, 0, 0, 50],
                     [0, 0, float('nan'), 100], [0, 0, 100, float('inf')]):
            with self.assertRaisesRegex(ValueError, 'subtitle-rect'):
                portrait_look({}, {'width': 1080, 'height': 1920}, rect)

    def fixture(self, root):
        resource = root/'resource'
        resource.mkdir()
        font = root/'font.ttf'
        font.write_bytes(b'font fixture')
        material = {'id': 'text', 'font_path': '##_draftpath_placeholder_ABC_##/font.ttf',
                    'content': json.dumps({'text': 'Donor', 'styles': [{'size': 11,
                        'font': {'path': str(font)}, 'strokes': [{'width': .06}]}]})}
        draft = {'canvas_config': {'width': 1080, 'height': 1920}, 'materials': {
            'texts': [material], 'videos': [{'id': 'video'}],
            'video_effects': [{'id': 'effect', 'path': str(resource), 'apply_target_type': 2,
                'adjust_params': [{'name': 'effects_adjust_blur', 'value': .8}]}],
            'common_mask': [{'id': 'mask', 'path': str(resource), 'resource_type': 'rectangle',
                'config': {'invert': True, 'width': .93, 'height': .19, 'centerY': -.8}}]},
            'tracks': []}
        for kind, mid in [('text', 'text'), ('effect', 'effect'), ('video', 'video')]:
            draft['tracks'].append({'type': kind, 'segments': [{'id': kind+'-segment',
                'material_id': mid, 'target_timerange': {'start': 0, 'duration': 60000000},
                'extra_material_refs': ['mask'] if kind == 'video' else []}]})
        f.atomic_json(root/'draft_content.json', draft)
        return draft

    def test_read_native_look_and_fonts_without_modifying_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.fixture(root)
            before = (root/'draft_content.json').read_bytes()
            look = load_look(root)
            self.assertEqual((root/'draft_content.json').read_bytes(), before)
            self.assertEqual(look['text_material']['text_color'], '#008eff')
            self.assertEqual(look['text_material']['background_alpha'], 0)
            self.assertEqual(look['text_material']['font_path'], (root/'font.ttf').as_posix())
            style = json.loads(look['text_material']['content'])['styles'][0]
            self.assertEqual(style['strokes'][0]['width'], .06)
            self.assertEqual(style['strokes'][0]['content']['solid']['color'], [1, 1, 1])
            self.assertEqual(look['effect']['adjust_params'][0]['value'], .5)

    def test_blur_and_muted_overlay_follow_cues_without_filling_gaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.fixture(root)
            look = load_look(root)
            before = copy.deepcopy(look)
            main = {'id': 'main-segment', 'material_id': 'main-video', 'volume': 1,
                    'source_timerange': {'start': 0, 'duration': 10000000},
                    'target_timerange': {'start': 100000, 'duration': 10000000},
                    'clip': {'transform': {'x': 0, 'y': 0}}, 'extra_material_refs': []}
            draft = {'tracks': [{'type': 'video', 'segments': [main]}],
                     'materials': {'videos': [{'id': 'main-video', 'path': 'new.mp4'}]}}
            cues = [{'raw_segment_id': 'line_001', 'target_timerange': {'start': 1000000, 'duration': 1000000}},
                    {'raw_segment_id': 'line_002', 'target_timerange': {'start': 4000000, 'duration': 500000}}]
            add_caption_blur(draft, cues, look)
            verify_caption_blur(draft, cues)
            overlay = draft['tracks'][2]['segments']
            self.assertEqual([s['source_timerange']['start'] for s in overlay], [900000, 3900000])
            self.assertEqual([s['volume'] for s in overlay], [0, 0])
            self.assertEqual(main['volume'], 1)
            self.assertEqual(draft['materials']['videos'][1]['path'], 'new.mp4')
            self.assertEqual(look, before)
            ids = [m['id'] for values in draft['materials'].values() for m in values]
            self.assertEqual(len(ids), len(set(ids)))
            draft['tracks'][1]['segments'][0]['target_timerange']['duration'] += 1
            with self.assertRaisesRegex(ValueError, 'timing'):
                verify_caption_blur(draft, cues)

    def test_missing_or_ambiguous_effect_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            draft = self.fixture(root)
            draft['tracks'].append(copy.deepcopy(draft['tracks'][1]))
            f.atomic_json(root/'draft_content.json', draft)
            with self.assertRaisesRegex(ValueError, 'one Blur'):
                load_look(root)


if __name__ == '__main__':
    unittest.main()
