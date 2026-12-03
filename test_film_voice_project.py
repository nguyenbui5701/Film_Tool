import copy
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

import filmdub as f
import build_film_capcut_project as b
import build_film_voice_project as v


class VoiceProjectTests(unittest.TestCase):
    def test_partial_manual_template_positions_are_completed_not_mixed(self):
        import film_caption_regions
        from test_filmdub import fixture
        data = fixture()
        data['source'].update(width=1440, height=1080, duration=10, frames=300, fps='30/1', path='source.mp4')
        data['lines'][0]['caption_bbox'] = dict(x=610, y=940, width=330, height=96)
        second = copy.deepcopy(data['lines'][0])
        second.update(id='line_002', start=3, end=4)
        second.pop('caption_bbox')
        data['lines'].append(second)
        first = data['lines'][0]['id']
        rects = {first: [610, 940, 330, 96], 'line_002': [600, 965, 150, 34]}
        before = copy.deepcopy(data)
        argv = ['build_film_voice_project.py', '--job', 'example', '--template-project', 'template',
                '--project-name', 'new-project', '--vietsub', '--subtitle-format', 'template']
        with patch.object(sys, 'argv', argv), patch.object(f, 'load_job', return_value=(Path('unused'), data)), \
                patch.object(film_caption_regions, 'resolve', return_value=(rects, {'signature': 'test'})) as resolve, \
                patch.object(b, 'build') as build:
            v.main()
        resolve.assert_called_once_with('example', [first, 'line_002'])
        self.assertEqual(build.call_args.args[0].subtitle_format, 'region')
        payload = build.call_args.kwargs['payload']
        self.assertEqual(payload['caption_regions'], rects)
        self.assertTrue(all(c['position_source'] == 'ocr' for c in payload['subtitles']))
        self.assertEqual(data, before)

    def test_auto_per_caption_resolves_screen_text_before_build(self):
        import film_caption_regions
        from test_filmdub import fixture
        data = fixture()
        data['source'].update(width=1920, height=1080, path='source.mp4')
        data['lines'][0].update(kind='screen-text', dub=False)
        argv = ['build_film_voice_project.py', '--job', 'example', '--template-project', 'template',
                '--project-name', 'new-project', '--vietsub', '--subtitle-rect', 'auto-per-caption']
        key = data['lines'][0]['id']
        rects = {key: [200, 300, 400, 70]}
        before = copy.deepcopy(data)
        with patch.object(sys, 'argv', argv), patch.object(f, 'load_job', return_value=(Path('unused'), data)), \
                patch.object(film_caption_regions, 'resolve', return_value=(rects, {'signature': 'test'})) as resolve, \
                patch.object(b, 'build') as build:
            v.main()
        resolve.assert_called_once_with('example', [key])
        payload = build.call_args.kwargs['payload']
        self.assertEqual(payload['caption_regions'], {})
        self.assertEqual(payload['screen_text_regions'], rects)
        self.assertEqual(payload['subtitles'][0]['rect'], rects[key])
        self.assertEqual(payload['subtitles'][0]['position_source'], 'ocr')
        self.assertEqual(data, before)

    def test_vietsub_payload_exposes_partial_manual_regions(self):
        from test_filmdub import fixture
        data = fixture()
        data['source'].update(width=1440, height=1080, duration=10.0, frames=300, fps='30/1')
        data['lines'][0]['caption_bbox'] = {'x': 610, 'y': 940, 'width': 330, 'height': 96}
        with patch.object(f, 'load_job', return_value=(Path('unused'), data)):
            payload = v.vietsub_payload('job')
        key = data['lines'][0]['id']
        self.assertEqual(payload['manual_caption_regions'][key], [610, 940, 330, 96])
        self.assertEqual(payload['subtitles'][0]['position_source'], 'ocr')

    def test_screen_rect_look_has_text_layout_but_no_speech_blur_mask(self):
        from film_capcut_look import caption_region_look
        look = {'text_segment': {'clip': {}}, 'mask': {'config': {}}, 'canvas': {}}
        result = caption_region_look(look, {'width': 1920, 'height': 1080},
            {'width': 1080, 'height': 1920}, {'line_001': [500, 900, 800, 80]},
            {'line_002': [400, 100, 600, 100]})
        self.assertEqual(set(result['caption_masks']), {'line_001'})
        self.assertEqual(set(result['caption_text_layouts']), {'line_001', 'line_002'})

    def test_vietsub_uses_caption_text_timing_without_audio_or_cast(self):
        from test_filmdub import fixture
        data = fixture()
        data['source'].update(width=1920, height=1080, path='source.mp4')
        data['cast'] = {}
        data['lines'][0].update(dub=False, speaker='unassigned', subtitle_vi='Sub Viet.', caption_start=.1, caption_end=1.8)
        before = copy.deepcopy(data)
        with patch.object(f, 'load_job', return_value=(Path('no-render-folder'), data)), \
                patch.object(f, 'checked_take', side_effect=AssertionError('No takes required')):
            payload = v.vietsub_payload('job')
        self.assertEqual(payload['audio'], {})
        self.assertEqual(payload['original_gain_db'], 0)
        self.assertNotIn('karaoke', payload)
        cue = payload['subtitles'][0]
        self.assertEqual((cue['text'], cue['start_ms'], cue['end_ms']), ('Sub Viet.', 100, 1800))
        self.assertEqual(data, before)

    def test_vietsub_cli_no_render_required_and_conflicts_rejected(self):
        data = {'video': {'path': 'source.mp4'}, 'audio': {}}
        argv = ['build_film_voice_project.py', '--job', 'example', '--template-project', 'template',
                '--project-name', 'new-project', '--vietsub']
        with patch.object(sys, 'argv', argv), patch.object(v, 'vietsub_payload', return_value=data), \
                patch.object(v, 'render_payload', side_effect=AssertionError('Must not load render')), \
                patch.object(b, 'build') as build:
            v.main()
            args = build.call_args.args[0]
            self.assertEqual(args.content_mode, 'vietsub')
            self.assertEqual(args.original_audio, 'keep')
            self.assertIsNone(args.dialogue)
        for flags in (['--karaoke'], ['--karaoke-review'], ['--original-gain-db', '-6']):
            with patch.object(sys, 'argv', argv+flags), patch.object(b, 'build') as build:
                with self.assertRaises(SystemExit):
                    v.main()
                build.assert_not_called()

    def test_vietsub_rejects_missing_text_and_invalid_caption_timing(self):
        from test_filmdub import fixture
        for update in ({'subtitle_vi': ''}, {'caption_start': 2, 'caption_end': 1},
                       {'caption_end': float('nan')}, {'caption_end': 5}, {'kind': 'screen-text'}):
            data = fixture()
            data['source'].update(width=1920, height=1080)
            data['lines'][0].update(update)
            with patch.object(f, 'load_job', return_value=(Path('unused'), data)):
                with self.assertRaises(ValueError):
                    v.vietsub_payload('job')

    def test_render_input_no_background_or_subtitles_required(self):
        from test_filmdub import fixture
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); folder = root/'renders/review'
            folder.mkdir(parents=True)
            (folder/'dialogue.vi.wav').write_bytes(b'fixture')
            data = fixture(); data['lines'][0]['chosen_take'] = 'take'
            manifest = {'source': data['source'], 'script': f.script_signature(data),
                        'fits': [{'id': 'line_001', 'take': 'take'}]}
            f.atomic_json(folder/'render.json', manifest)
            with patch.object(f, 'load_job', return_value=(root, data)):
                payload = v.render_payload('job', 'review')
                self.assertEqual(set(payload['audio']), {'dialogue'})
                self.assertEqual(payload['audio']['dialogue']['gain_db'], 3)
                self.assertEqual(payload['original_gain_db'], -6)
                self.assertNotIn('subtitles', payload)
                data['source'].update(width=1920, height=1080)
                manifest['source'] = data['source']
                manifest['fits'][0].update(start=data['lines'][0]['start'], end=data['lines'][0]['end'])
                data['lines'][0]['subtitle_vi'] = 'Phu de Viet.'
                manifest['script'] = f.script_signature(data)
                f.atomic_json(folder/'render.json', manifest)
                subtitled = v.render_payload('job', 'review', with_subtitles=True)
                self.assertEqual(subtitled['type'], 'filmdub-voice-subtitles-v1')
                self.assertEqual(subtitled['subtitles'][0]['text'], 'Phu de Viet.')
                self.assertEqual(set(subtitled['audio']), {'dialogue'})
                self.assertEqual(subtitled['covers'], [])
                karaoke = v.render_payload('job', 'review', with_subtitles=True, karaoke=True)
                self.assertEqual(karaoke['subtitles'][0]['text'], data['lines'][0]['spoken_vi'])
                self.assertEqual(data['lines'][0]['subtitle_vi'], 'Phu de Viet.')
                with self.assertRaisesRegex(ValueError, 'requires'):
                    v.render_payload('job', 'review', karaoke=True)
                data['lines'][0]['chosen_take'] = 'new-take'
                with self.assertRaisesRegex(ValueError, 'take changed'):
                    v.render_payload('job', 'review')
                data['lines'][0]['spoken_vi'] = 'changed'
                with self.assertRaisesRegex(ValueError, 'current script'):
                    v.render_payload('job', 'review')

    def test_gain_validation_and_original_audio_required(self):
        with tempfile.TemporaryDirectory() as temp:
            video, wav = Path(temp)/'a.mp4', Path(temp)/'a.wav'
            video.write_bytes(b'v'); wav.write_bytes(b'a')
            payload = {'type': 'filmdub-voice-project-v1',
                'video': {'sha256': f.file_hash(video), 'frames': 90, 'fps': '30/1',
                          'width': 320, 'height': 180, 'video_start': 0, 'duration': 3},
                'original_gain_db': -6, 'audio': {'dialogue': {'sha256': f.file_hash(wav), 'gain_db': 3}}}
            streams = [{'codec_type': 'video', 'nb_frames': '90', 'avg_frame_rate': '30/1',
                        'width': 320, 'height': 180}, {'codec_type': 'audio'}]
            with patch.object(f, 'probe', return_value={'streams': streams}), patch.object(f, 'duration', return_value=3):
                b.validate_input(payload, video, None, wav, voice_only=True)
                for gain in (float('nan'), 100, -100, True):
                    bad = copy.deepcopy(payload); bad['original_gain_db'] = gain
                    with self.assertRaisesRegex(ValueError, 'gains'):
                        b.validate_input(bad, video, None, wav, voice_only=True)
                streams.pop()
                with self.assertRaisesRegex(ValueError, 'audio stream'):
                    b.validate_input(payload, video, None, wav, voice_only=True)

    def test_vietsub_validates_source_audio_and_subtitle_overlaps_without_wav(self):
        with tempfile.TemporaryDirectory() as temp:
            video = Path(temp)/'source.mp4'
            video.write_bytes(b'video')
            source = {'sha256': f.file_hash(video), 'frames': 90, 'fps': '30/1',
                      'width': 320, 'height': 180, 'video_start': 0, 'duration': 3}
            cue = {'id': 'line_001', 'text': 'Vietsub.', 'start_ms': 200, 'end_ms': 1200,
                   'rect': [50, 140, 220, 30], 'kind': 'subtitle'}
            payload = {'type': 'filmdub-vietsub-project-v1', 'video': source,
                       'audio': {}, 'original_gain_db': 0, 'subtitles': [cue]}
            streams = [{'codec_type': 'video', 'nb_frames': '90', 'avg_frame_rate': '30/1',
                        'width': 320, 'height': 180}, {'codec_type': 'audio'}]
            with patch.object(f, 'probe', return_value={'streams': streams}), \
                    patch.object(f, 'duration', side_effect=AssertionError('No WAV check')):
                b.validate_input(payload, video, None, None, vietsub=True)
                for changes in ({'original_gain_db': -6}, {'karaoke': {'items': []}},
                                {'audio': {'dialogue': {}}}):
                    with self.assertRaisesRegex(ValueError, '100%'):
                        b.validate_input({**payload, **changes}, video, None, None, vietsub=True)
                with self.assertRaisesRegex(ValueError, 'Overlapping'):
                    b.validate_input({**payload, 'subtitles': [cue, {**cue, 'id': 'line_002'}]},
                                     video, None, None, vietsub=True)
                streams.pop()
                with self.assertRaisesRegex(ValueError, 'audio stream'):
                    b.validate_input(payload, video, None, None, vietsub=True)


if __name__ == '__main__':
    unittest.main()
