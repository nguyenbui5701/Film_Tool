import argparse
import copy
import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import filmdub as f
import build_film_capcut_project as b

try:
    import PIL
except ImportError:
    PIL = None


@unittest.skipUnless(PIL and b.DEFAULT_HELPERS.is_dir(), 'Run with the FilmDub capcut environment and read-only helpers')
class FilmProjectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base, cls.local = b.helpers(b.DEFAULT_HELPERS)
        sys.path.insert(0, str(b.DEFAULT_HELPERS))
        try:
            cls.fixtures = importlib.import_module('test_build_capcut_project')
        finally:
            sys.path.remove(str(b.DEFAULT_HELPERS))

    def test_full_project_preview_isolated_and_tracks_preserved(self):
        self.check_project('source-cover')

    def test_template_style_portrait_and_no_cover_even_with_legacy_cover_input(self):
        self.check_project('template')

    def test_ocr_position_maps_aspect_fit_without_changing_template_style(self):
        self.check_project('template', 'ocr')

    def test_native_blur_look_project_mirrors_and_registry(self):
        self.check_project('template', 'ocr', with_look=True)

    def test_simultaneous_screen_text_has_own_track_and_position_not_speech_blur(self):
        self.check_project('template', with_look=True, screen_text=True)

    def test_video_dialogue_only_without_text_donor_or_background(self):
        self.check_project('template', voice_only=True)

    def test_video_dialogue_subtitles_with_mask_without_background(self):
        self.check_project('template', with_look=True, voice_subtitles=True)

    def test_karaoke_spans_with_whole_caption_blur_and_registry(self):
        self.check_project('template', with_look=True, voice_subtitles=True, karaoke=True)

    def test_karaoke_review_static_white_fallback(self):
        self.check_project('template', with_look=True, voice_subtitles=True, karaoke=True, karaoke_review=True)

    def test_portrait_karaoke_layout_from_landscape_template(self):
        self.check_project('template', with_look=True, voice_subtitles=True, karaoke=True, portrait=True)

    def test_manual_region_karaoke_keeps_canvas_and_timing(self):
        self.check_project('template', with_look=True, voice_subtitles=True, karaoke=True, region=True)

    def test_vietsub_preserves_original_audio_no_wavs_and_static_yellow(self):
        self.check_project('template', with_look=True, vietsub=True)

    def test_vietsub_portrait_layout(self):
        self.check_project('template', with_look=True, vietsub=True, portrait=True)

    def test_vietsub_manual_region_layout(self):
        self.check_project('template', with_look=True, vietsub=True, region=True)

    def test_vietsub_independent_caption_masks_and_centers(self):
        self.check_project('template', with_look=True, vietsub=True, region=True, per_caption=True)

    def test_region_fit_preserves_words_and_proportional_font_sizes(self):
        from film_capcut_look import fit_region_text
        material = {'text_size': 60, 'font_size': 18, 'subtitle_template_original_fontsize': 18,
                    'content': json.dumps({'text': 'A longer subtitle without wrapping', 'styles': [
                        {'size': 18, 'font': {'path': 'C:/Windows/Fonts/arial.ttf'}, 'range': [0, 34]}]})}
        segment = {'clip': {'scale': {'x': 1, 'y': 1}, 'transform': {'x': 0, 'y': -.3}}}
        before = copy.deepcopy(segment)
        factor = fit_region_text(material, segment, {'fit_canvas_size': [400, 60]}, self.local)
        self.assertLess(factor, 1)
        self.assertEqual(json.loads(material['content'])['text'], 'A longer subtitle without wrapping')
        self.assertAlmostEqual(material['font_size'], 18*factor)
        self.assertAlmostEqual(material['text_size'], 60*factor)
        self.assertEqual(segment, before)
        with self.assertRaisesRegex(ValueError, 'cannot fit'):
            fit_region_text(material, segment, {'fit_canvas_size': [10, 10]}, self.local)

    def check_project(self, mode, placement='template', with_look=False, screen_text=False, voice_only=False,
                      voice_subtitles=False, karaoke=False, karaoke_review=False, portrait=False, region=False, vietsub=False,
                      per_caption=False):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'input.mp4'
            width, height = (180, 320) if portrait else (320, 240)
            f.ffmpeg('-f', 'lavfi', '-i', f'testsrc2=size={width}x{height}:rate=30',
                     '-f', 'lavfi', '-i', 'sine=frequency=400:sample_rate=48000',
                     '-t', '3', '-c:v', 'libx264', '-c:a', 'aac', source)
            wav = root/'audio.wav'
            f.ffmpeg('-i', source, '-vn', '-ar', '48000', '-c:a', 'pcm_s24le', wav)
            payload = {'type': 'filmdub-capcut-input-v1', 'video': {
                'sha256': f.file_hash(source), 'width': width, 'height': height, 'frames': 90,
                'fps': '30/1', 'duration': 3.0, 'video_start': 0, 'path': str(source)},
                'subtitles': [{'id': 'line_001', 'text': 'Xin chao.', 'start_ms': 200, 'end_ms': 1200,
                               'rect': [20, 180, 280, 50], 'position_source': 'ocr'}],
                'covers': [{'rect': [20, 180, 280, 50], 'start': 0, 'end': 1.5, 'color': '#141414'}],
                'style': {'font_size_pixels': 18, 'font_path': 'C:/Windows/Fonts/arial.ttf'},
                'audio': {name: {'sha256': f.file_hash(wav), 'path': str(wav), 'gain_db': gain}
                          for name, gain in [('background', -6), ('dialogue', 0)]}}
            template = root/'template'
            if portrait:
                payload['subtitles'][0]['rect'] = [10, 240, 160, 30]
                payload['covers'] = []
            if screen_text:
                payload['subtitles'].append({'id': 'screen_001', 'text': 'Dia danh', 'kind': 'screen-text',
                    'start_ms': 500, 'end_ms': 1800, 'rect': [200, 20, 100, 40], 'position_source': 'ocr'})
            template.mkdir()
            draft = self.fixtures.make_draft()
            if mode == 'template':
                draft['canvas_config'].update(width=1080, height=1920, ratio='original')
                for material in draft['materials']['texts']:
                    material.update(font_size=8, text_size=30, text_color='#FFFFFF',
                                    background_color='#ffffff', background_alpha=1,
                                    background_width=0, background_height=0)
                    rich = json.loads(material['content'])
                    for style in rich['styles']:
                        style.update(size=8, fill={'content': {'render_type': 'solid', 'solid': {'color': [0, 0, 0]}}})
                        if region:
                            style['font'] = {'path': 'C:/Windows/Fonts/arial.ttf', 'id': ''}
                    material['content'] = json.dumps(rich)
                for track in draft['tracks']:
                    if track['type'] == 'text':
                        for segment in track['segments']:
                            segment['clip'].update(scale={'x': 1.2, 'y': 1.2}, transform={'x': 0, 'y': -.23})
            donor = self.local.select_style_donor(draft, style_draft=None, material_id=None)
            if voice_only:
                draft['materials']['texts'] = []
                draft['tracks'] = [t for t in draft['tracks'] if t['type'] != 'text']
            if portrait:
                draft['canvas_config'].update(width=1920, height=1080, ratio='16:9')
            f.atomic_json(template/'draft_content.json', draft)
            f.atomic_json(template/'draft_meta_info.json', self.fixtures.make_meta())
            self.fixtures.add_timeline_skeleton(template, draft)
            before = {p.relative_to(template): f.file_hash(p) for p in template.rglob('*') if p.is_file()}
            request = root/'input.json'
            f.atomic_json(request, payload)
            args = argparse.Namespace(meme_tools=b.DEFAULT_HELPERS, install=False, subtitles_json=request,
                video=str(source), background=str(wav), dialogue=str(wav), template_project=template,
                project_name='film', project_root=root, original_audio='keep', style_material_id=None,
                layout_mode=mode, subtitle_placement=placement)
            if portrait:
                args.subtitle_format = '9:16'
                args.subtitle_rect = [10, 240, 160, 30]
            if region:
                args.subtitle_format = 'region'
                args.subtitle_rect = [80, 180, 160, 40]
            if voice_only:
                payload.update(type='filmdub-voice-project-v1', original_gain_db=-6)
                payload.pop('subtitles'); payload.pop('covers'); payload.pop('style')
                payload['audio'].pop('background')
                payload['audio']['dialogue']['gain_db'] = 3
                f.atomic_json(request, payload)
                args.content_mode = 'video-dialogue'
                args.background = None
                args.subtitle_look_project = 'intentionally-missing-and-unused'
            if voice_subtitles:
                payload.update(type='filmdub-voice-subtitles-v1', original_gain_db=-6)
                payload['audio'].pop('background')
                payload['audio']['dialogue']['gain_db'] = 3
                f.atomic_json(request, payload)
                args.content_mode = 'video-dialogue-subtitles'
                args.background = None
            if vietsub:
                payload.update(type='filmdub-vietsub-project-v1', original_gain_db=0, audio={}, covers=[])
                payload['subtitles'].append({**copy.deepcopy(payload['subtitles'][0]), 'id': 'line_002',
                                             'start_ms': 1800, 'end_ms': 2400})
                f.atomic_json(request, payload)
                args.content_mode = 'vietsub'
                args.dialogue = args.background = None
                wav.unlink()
            if per_caption:
                args.subtitle_rect = None
                payload['caption_regions'] = {'line_001': [100, 180, 120, 30], 'line_002': [180, 100, 80, 30]}
                for cue in payload['subtitles']:
                    cue['rect'] = payload['caption_regions'][cue['id']]
                    cue['position_source'] = 'ocr'
                f.atomic_json(request, payload)
            if karaoke:
                payload['karaoke'] = {'items': [{'id': 'line_001', 'text': 'Xin chao.', 'start': .2, 'end': 1.1,
                    'words': [{'word': 'Xin', 'start': .3, 'end': .6, 'probability': .9},
                              {'word': 'chao.', 'start': .7, 'end': 1.05, 'probability': .9}]}]}
                if karaoke_review:
                    payload['karaoke'].update(review_mode=True, report='fixture-alignment.json', signature='fixture')
                    payload['karaoke']['items'][0].update(words=[], mode='static', review_issue='Invalid word timing')
                f.atomic_json(request, payload)
            if with_look:
                from test_film_capcut_look import SubtitleLookTests
                look_root = root/'look'
                look_root.mkdir()
                look_draft = SubtitleLookTests().fixture(look_root)
                look_draft['materials']['texts'] = [copy.deepcopy(donor.material)]
                look_draft['tracks'][0]['segments'][0] = copy.deepcopy(donor.segment)
                look_draft['tracks'][0]['segments'][0]['target_timerange']['start'] = 0
                f.atomic_json(look_root/'draft_content.json', look_draft)
                args.subtitle_look_project = look_root
            with patch.object(f, 'ROOT', root):
                out = b.build(args)
                with self.assertRaisesRegex(ValueError, 'exists'):
                    b.build(args)
            result = f.read_json(out/'draft_content.json')
            self.assertEqual(result['platform'], draft['platform'])
            if voice_only:
                self.assertEqual([t['type'] for t in result['tracks']], ['video', 'audio'])
                self.assertAlmostEqual(result['tracks'][0]['segments'][0]['volume'], 10**(-6/20))
                self.assertAlmostEqual(result['tracks'][1]['segments'][0]['volume'], 10**(3/20))
                self.assertEqual(result['canvas_config'], draft['canvas_config'])
                self.assertEqual([p.name for p in (out/'film_assets').iterdir()], ['dialogue.wav'])
                b.verify_voice_payload(result, draft, payload)
                self.assertEqual(before, {p.relative_to(template): f.file_hash(p) for p in template.rglob('*') if p.is_file()})
                meta = f.read_json(out/'draft_meta_info.json')
                registry = next(g['value'] for g in meta['draft_materials'] if g['type'] == 0)
                self.assertEqual(len(registry), 2)
                self.assertEqual({r['metetype'] for r in registry}, {'video', 'audio'})
                return
            self.assertEqual(result['tracks'][0]['segments'][0]['volume'], 10**(-6/20) if voice_subtitles else 1)
            audio = [t for t in result['tracks'] if t['type'] == 'audio']
            self.assertEqual(len(audio), 0 if vietsub else 1 if voice_subtitles else 2)
            if not vietsub:
                self.assertAlmostEqual(audio[0]['segments'][0]['volume'], 10**((3 if voice_subtitles else -6)/20))
            if voice_subtitles:
                self.assertFalse((out/'film_assets/background.wav').exists())
                self.assertEqual(f.read_json(out/'filmdub_build.json')['content_mode'], 'video-dialogue-subtitles')
            texts = [s for t in result['tracks'] if t['type'] == 'text' for s in t['segments']]
            if mode == 'template':
                text_materials = {m['id']: m for m in result['materials']['texts']}
                for segment in texts:
                    material = text_materials[segment['material_id']]
                    if segment.get('raw_segment_id', '').startswith('line_001'):
                        self.assertEqual(material['type'], 'text')
                        self.assertEqual(material['line_max_width'], 1.0)
                        self.assertEqual(material['fixed_width'], -1.0)
            if region and not per_caption:
                self.assertEqual(result['canvas_config']['width'], 1080)
                self.assertEqual(result['canvas_config']['height'], 1920)
                for seg in texts:
                    self.assertAlmostEqual(seg['clip']['transform']['y'], -2*(200-120)*(1080/320)/1920)
                mask = result['materials']['common_mask'][0]['config']
                self.assertAlmostEqual(mask['centerY'], 1-2*200/240)
                self.assertAlmostEqual(mask['width'], .5)
                self.assertEqual(before, {p.relative_to(template): f.file_hash(p) for p in template.rglob('*') if p.is_file()})
            if per_caption:
                scale = 1080/320
                self.assertEqual(result['canvas_config']['height'], 1920)
                for seg, mask in zip(texts, result['materials']['common_mask']):
                    x, y, w, h = payload['caption_regions'][seg['raw_segment_id']]
                    self.assertAlmostEqual(seg['clip']['transform']['x'], 2*(x+w/2-160)*scale/1080)
                    self.assertAlmostEqual(seg['clip']['transform']['y'], -2*(y+h/2-120)*scale/1920)
                    self.assertAlmostEqual(mask['config']['width'], w/320)
                    self.assertAlmostEqual(mask['config']['height'], h/240)
                    self.assertAlmostEqual(mask['config']['centerX'], 2*(x+w/2)/320-1)
                    self.assertAlmostEqual(mask['config']['centerY'], 1-2*(y+h/2)/240)
                for material in result['materials']['texts']:
                    self.assertEqual(material['font_size'], donor.material['font_size'])
                    self.assertEqual(material['text_size'], donor.material['text_size'])
            if portrait:
                self.assertEqual(result['canvas_config']['ratio'], '9:16')
                self.assertEqual(result['canvas_config']['width'], 1080)
                self.assertEqual(result['canvas_config']['height'], 1920)
                for seg in texts:
                    self.assertAlmostEqual(seg['clip']['transform']['y'], 1-2*255/320)
                for mask in result['materials']['common_mask']:
                    self.assertAlmostEqual(mask['config']['centerY'], 1-2*255/320)
                    self.assertAlmostEqual(mask['config']['height'], 30/320)
                self.assertEqual(before, {p.relative_to(template): f.file_hash(p) for p in template.rglob('*') if p.is_file()})
                self.assertEqual(f.read_json(out/'filmdub_build.json')['subtitle_format'], '9:16')
            if vietsub:
                self.assertEqual(len(texts), 2)
                self.assertEqual(texts[0]['raw_segment_id'], 'line_001')
                self.assertEqual(texts[0]['target_timerange'], {'start': 200000, 'duration': 1000000})
                self.assertEqual(texts[0]['common_keyframes'], [])
                for material in result['materials']['texts']:
                    self.assertEqual(material['text_color'], '#f0ff00')
                    rich = json.loads(material['content'])
                    self.assertEqual(rich['text'], 'Xin chao.')
                    for style in rich['styles']:
                        self.assertEqual(style['fill']['content']['solid']['color'], [240/255, 1, 0])
                        self.assertEqual(style['strokes'][0]['width'], .06)
                from film_capcut_look import verify_caption_blur
                verify_caption_blur(result, texts)
                blur = next(t for t in result['tracks'] if t.get('name') == 'Subtitle Blur 50%')
                self.assertEqual([s['target_timerange'] for s in blur['segments']],
                                 [{'start': 200000, 'duration': 1000000}, {'start': 1800000, 'duration': 600000}])
                self.assertEqual(result['tracks'][0]['segments'][0]['volume'], 1)
                for track in result['tracks'][1:]:
                    if track['type'] == 'video':
                        self.assertTrue(all(s['volume'] == 0 for s in track['segments']))
                self.assertEqual(list((out/'film_assets').glob('*.wav')), [])
                meta = f.read_json(out/'draft_meta_info.json')
                registry = next(g['value'] for g in meta['draft_materials'] if g['type'] == 0)
                self.assertFalse(any(r['metetype'] == 'audio' for r in registry))
                self.assertEqual(f.read_json(out/'filmdub_build.json')['content_mode'], 'vietsub')
                self.assertEqual((out/'draft_content.json').read_bytes(),
                                 (out/'Timelines'/result['id']/'draft_content.json').read_bytes())
                self.assertEqual(before, {p.relative_to(template): f.file_hash(p) for p in template.rglob('*') if p.is_file()})
                return
            if karaoke:
                if karaoke_review:
                    self.assertEqual(len(texts), 1)
                    self.assertEqual(texts[0]['target_timerange'], {'start': 200000, 'duration': 1000000})
                    self.assertEqual(result['materials']['texts'][0]['text_color'], '#ffffff')
                    review_report = f.read_json(out/'karaoke-review.json')
                    self.assertTrue(review_report['needs_listening_review'])
                    self.assertEqual(review_report['lines'][0]['mode'], 'static')
                    from film_capcut_look import verify_caption_blur
                    verify_caption_blur(result, texts)
                    return
                self.assertEqual(len(texts), 3)
                self.assertEqual(texts[0]['target_timerange'], {'start': 200000, 'duration': 100000})
                self.assertEqual(texts[1]['target_timerange'], {'start': 300000, 'duration': 400000})
                self.assertEqual(texts[2]['target_timerange'], {'start': 700000, 'duration': 500000})
                self.assertEqual(len({s['id'] for s in texts}), 3)
                self.assertEqual(len({s['material_id'] for s in texts}), 3)
                self.assertTrue(all(s['clip'] == texts[0]['clip'] for s in texts))
                for name in ('Subtitle Blur 50%', 'Subtitle Rectangle - sharp outside'):
                    track = next(t for t in result['tracks'] if t.get('name') == name)
                    self.assertEqual(len(track['segments']), 1)
                    self.assertEqual(track['segments'][0]['target_timerange'], {'start': 200000, 'duration': 1000000})
                by_id = {m['id']: m for m in result['materials']['texts']}
                for seg in texts:
                    mat = by_id[seg['material_id']]
                    self.assertEqual(json.loads(mat['content'])['text'], 'Xin chao.')
                    self.assertTrue(mat['has_shadow'])
                self.assertEqual(by_id[texts[0]['material_id']]['text_color'], '#ffffff')
                self.assertEqual(by_id[texts[-1]['material_id']]['text_color'], '#f0ff00')
                self.assertEqual((out/'draft_content.json').read_bytes(),
                    (out/'Timelines'/result['id']/'draft_content.json').read_bytes())
                self.assertEqual(before, {p.relative_to(template): f.file_hash(p) for p in template.rglob('*') if p.is_file()})
                return
            self.assertEqual(texts[0]['target_timerange'], {'start': 200000, 'duration': 1000000})
            self.assertEqual(texts[0]['common_keyframes'], [])
            self.assertEqual(result['canvas_config']['width'], 1080 if mode == 'template' else 320)
            material = result['materials']['texts'][0]
            self.assertEqual(material['text_color'], '#008eff' if with_look else '#FFFFFF')
            self.assertEqual(material['background_alpha'], 1 if mode == 'template' and not with_look else 0)
            self.assertEqual((out/'film_assets/cover_000.png').exists(), mode == 'source-cover')
            if mode == 'template':
                self.assertEqual(result['canvas_config']['ratio'], '9:16')
                self.assertEqual(result['canvas_config']['height'], 1920)
                self.assertEqual(len(result['materials']['videos']), 2 if with_look else 1)
                for key in ('font_size', 'text_size', 'text_color', 'background_color',
                            'background_alpha', 'background_width', 'background_height'):
                    if not with_look or key not in ('text_color', 'background_alpha'):
                        self.assertEqual(material[key], donor.material[key])
                actual_style = json.loads(material['content'])['styles'][0]
                original_style = json.loads(donor.material['content'])['styles'][0]
                for key in ('size', 'fill'):
                    if not with_look or key != 'fill':
                        self.assertEqual(actual_style[key], original_style[key])
                expected_clip = copy.deepcopy(donor.segment['clip'])
                if placement == 'ocr':
                    expected_clip['transform'] = {'x': 0.0, 'y': -2*(205-120)*(1080/320)/1920}
                self.assertEqual(texts[0]['clip'], expected_clip)
            if with_look:
                from film_capcut_look import verify_caption_blur
                verify_caption_blur(result, texts[:1] if screen_text else texts)
                refs = {m['id'] for values in result['materials'].values()
                        if isinstance(values, list) for m in values if isinstance(m, dict) and 'id' in m}
                for track in result['tracks']:
                    for segment in track['segments']:
                        self.assertTrue(set(segment.get('extra_material_refs', [])) <= refs)
            if screen_text:
                self.assertEqual(len([t for t in result['tracks'] if t['type'] == 'text']), 2)
                self.assertEqual(texts[1]['raw_segment_id'], 'screen_001')
                self.assertAlmostEqual(texts[1]['clip']['transform']['x'], 2*(250-160)/320)
                self.assertAlmostEqual(texts[1]['clip']['transform']['y'], -2*(40-120)*(1080/320)/1920)
            self.assertEqual(f.file_hash(out/'film_assets/dialogue.wav'), f.file_hash(wav))
            self.assertEqual(before, {p.relative_to(template): f.file_hash(p)
                                     for p in template.rglob('*') if p.is_file()})
            self.assertEqual((out/'draft_content.json').read_bytes(),
                (out/'Timelines'/result['id']/'draft_content.json').read_bytes())
            with patch.object(self.base, 'capcut_is_running', return_value=True):
                args.install = True
                with self.assertRaisesRegex(ValueError, 'Close CapCut'):
                    b.build(args)


if __name__ == '__main__':
    unittest.main()
