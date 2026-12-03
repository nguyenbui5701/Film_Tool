import argparse
import copy
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import types
import unittest
from unittest.mock import patch

import filmdub as f
import worker


def fixture():
    return {'type': 'filmdub-dialogue-v1', 'source': {'duration': 3}, 'language': 'zh',
            'lines': [{'id': 'line_001', 'start': .2, 'end': 1.2, 'speaker': 'a',
                       'original': 'source', 'spoken_vi': 'Xin chao.', 'direction': 'calm',
                       'kind': 'speech', 'dub': True}],
            'cast': {'a': {'engine': 'vieneu', 'voice': 'preset_a', 'rights_reviewed': True}}}


class RulesTests(unittest.TestCase):
    def test_background_listening_does_not_approve_publication(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'background.wav').write_bytes(b'test waveform')
            data = fixture()
            data['background'] = {'path': 'background.wav', 'rights_reviewed': False}
            args = argparse.Namespace(job='test', no_source_speech=False, effects_ok=True)
            with patch.object(f, 'load_job', return_value=(root, data)), \
                    patch.object(f, 'duration', return_value=3):
                with self.assertRaises(ValueError):
                    f.review_background(args)
                args.no_source_speech = True
                f.review_background(args)
            result = f.read_json(root/'dialogue.json')['background']
            self.assertFalse(result['approved'])
            self.assertFalse(result['rights_reviewed'])
            self.assertEqual(result['listening_review']['sha256'], f.file_hash(root/'background.wav'))

    def test_asr_auto_and_specified_language(self):
        for requested in (None, 'zh', 'ko'):
            with self.subTest(language=requested), tempfile.TemporaryDirectory() as d:
                calls = []
                def transcribe(audio, **kwargs):
                    calls.append(kwargs)
                    return iter([]), types.SimpleNamespace(
                        language=requested or 'ko', language_probability=1 if requested else .96)
                model = types.SimpleNamespace(transcribe=transcribe)
                module = types.SimpleNamespace(WhisperModel=lambda *a, **kw: model)
                with patch.dict('sys.modules', {'faster_whisper': module}):
                    out = Path(d) / 'asr.json'
                    worker.transcribe({'audio': 'dummy.wav', 'language': requested}, out)
                result = f.read_json(out)
                self.assertEqual(calls[0]['language'], requested)
                self.assertEqual(result['language_probability'], None if requested else .96)
                self.assertEqual(result['language_mode'], 'specified' if requested else 'auto')
                self.assertTrue(result['complete'])
        self.assertEqual(f.parser().parse_args(['transcribe', '--job', 'demo']).language, 'auto')
        self.assertEqual(f.parser().parse_args(['transcribe', '--job', 'demo', '--language', 'zh']).language, 'zh')

    def test_paths_and_ids(self):
        with tempfile.TemporaryDirectory() as d:
            for value in ('../other', '.', str(Path(d).parent)):
                with self.assertRaises(ValueError):
                    f.inside(d, value)
            self.assertEqual(f.inside(d, 'takes/a.wav').parent.name, 'takes')
        for value in ('../foo', 'a b', 'x/y', ''):
            with self.assertRaises(ValueError):
                f.safe_id(value)

    def test_dialogue_bounds_duplicates(self):
        data = fixture()
        f.validate_dialogue(data)
        for key, value in [('start', -1), ('end', 4), ('end', float('nan'))]:
            bad = copy.deepcopy(data)
            bad['lines'][0][key] = value
            with self.assertRaises(ValueError):
                f.validate_dialogue(bad)
        data['lines'] *= 2
        with self.assertRaises(ValueError):
            f.validate_dialogue(data)

    def test_script_approval_invalidates_on_edit(self):
        data = fixture()
        data['approved_script'] = f.script_signature(data)
        f.approved(data)
        data['lines'][0]['chosen_take'] = 'anything'
        f.approved(data)
        data['lines'][0]['spoken_vi'] += '!'
        with self.assertRaises(ValueError):
            f.approved(data)

    def test_labels_and_censor(self):
        row = fixture()['lines'][0]
        for text in ('', '\u4f60\u597d', 'c.h.e.t', '[laugh] Xin chao'):
            with self.assertRaises(ValueError):
                f.validate_spoken({**row, 'spoken_vi': text})
        f.validate_spoken(row)
        with self.assertRaises(ValueError):
            f.validate_spoken({**row, 'speaker': 'unassigned'})

    def test_stretch_bounds(self):
        self.assertEqual(f.fit_ratio(.9, 1), 1)
        self.assertEqual(f.fit_ratio(1.12, 1.9), 1)
        self.assertEqual(f.fit_ratio(.9, 1, 'fill'), .9)
        self.assertEqual(f.fit_ratio(1.1, 1), 1.1)
        for seconds in (0, 1.41, float('nan')):
            with self.assertRaises(ValueError):
                f.fit_ratio(seconds, 1)
        with self.assertRaises(ValueError):
            f.fit_ratio(.89, 1, 'fill')
        for slot in (float('nan'), float('inf'), 0, -1):
            with self.assertRaises(ValueError):
                f.fit_ratio(1, slot)

    def test_atempo_rounding_cannot_break_speed_limit(self):
        with patch.object(f, 'duration', side_effect=[1.08, 1.02, 1.01]), patch.object(f, 'ffmpeg') as encode:
            with self.assertRaisesRegex(ValueError, 'overrun'):
                f.fit_audio('in.wav', 'out.wav', 1, 0, 'natural', max_tempo=1.1)
            self.assertEqual(encode.call_count, 2)
            self.assertIn('atempo=1.100000000', str(encode.call_args))
            self.assertNotIn('atrim', str(encode.call_args_list))

    def test_atempo_retry_measures_output_and_stays_below_ceiling(self):
        with patch.object(f, 'duration', side_effect=[1.2, 1.01, .999]), patch.object(f, 'ffmpeg') as encode:
            result = f.fit_audio('in.wav', 'out.wav', 1, 0, 'natural', max_tempo=1.4)
        self.assertEqual(encode.call_count, 2)
        self.assertAlmostEqual(result['requested_tempo'], 1.2)
        self.assertGreater(result['tempo'], 1.2)
        self.assertLessEqual(result['tempo'], 1.4)
        self.assertTrue(result['needs_listening_review'])
        self.assertLessEqual(result['duration'], 1)
        self.assertNotIn('atrim', str(encode.call_args_list))

    def test_frame_boundary_roundoff_does_not_trigger_speedup(self):
        self.assertEqual(f.fit_ratio(1.36, 7.02 - 5.66), 1.0)
        self.assertEqual(f.fit_ratio(1 + .5/48000, 1), 1.0)
        self.assertGreater(f.fit_ratio(1 + 2/48000, 1), 1.0)

    def test_environment_isolated(self):
        with patch.dict(os.environ, {'HF_HOME': 'old', 'PYTHONPATH': 'foreign'}):
            env = f.environment()
            self.assertNotEqual(env['HF_HOME'], 'old')
            self.assertNotIn('PYTHONPATH', env)
            self.assertEqual(env['CUDA_VISIBLE_DEVICES'], '-1')
            self.assertEqual(os.environ['HF_HOME'], 'old')

    def test_spec_changes_only_relevant_content(self):
        row = fixture()['lines'][0]
        a = f.synthesis_spec(row, 'vieneu', 'voice', 1)
        self.assertEqual(a, f.synthesis_spec({**row, 'start': .3}, 'vieneu', 'voice', 1))
        for edited in ({**row, 'spoken_vi': 'other'}, {**row, 'direction': 'angry'}):
            self.assertNotEqual(a, f.synthesis_spec(edited, 'vieneu', 'voice', 1))
        self.assertNotEqual(a, f.synthesis_spec(row, 'vieneu', 'voice', 2))

    def test_no_background_approval_no_render(self):
        data = fixture()
        data['approved_script'] = f.script_signature(data)
        with patch.object(f, 'load_job', return_value=(Path('.'), data)):
            with self.assertRaisesRegex(ValueError, 'Background'):
                f.render(argparse.Namespace(job='test'))

    def test_atomic_json_does_not_replace_valid_file_on_failure(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'data.json'
            f.atomic_json(p, {'valid': True})
            with self.assertRaises(ValueError):
                f.atomic_json(p, {'value': float('nan')})
            self.assertEqual(f.read_json(p), {'valid': True})
            self.assertEqual(len(list(Path(d).iterdir())), 1)

    def test_adapters_explicit_cpu_and_preset_only(self):
        calls = []
        fake = types.SimpleNamespace(Vieneu=lambda **kw: calls.append(kw))
        with patch.dict('sys.modules', {'vieneu': fake}):
            worker.load_tts('vieneu')
        self.assertEqual(calls[0]['device'], 'cpu')
        self.assertEqual(calls[0]['backend'], 'onnx')
        fake_zero = types.SimpleNamespace(ZeroTTS=types.SimpleNamespace(
            from_pretrained=lambda *a, **kw: calls.append(kw)))
        with patch.dict('sys.modules', {'zerotts': fake_zero}):
            worker.load_tts('zerotts')
        self.assertEqual(calls[1]['providers'], ['CPUExecutionProvider'])


class AuditionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data = fixture()
        self.data['lines'].append({**self.data['lines'][0], 'id': 'line_002', 'start': 1.4, 'end': 2.6})
        self.config = {'type': 'filmdub-audition-voices-v1', 'voices': [
            {'engine': 'vieneu', 'voice': 'Tr\u00fac Ly', 'region': 'north'},
            {'engine': 'vieneu', 'voice': 'south_preset', 'region': 'south'},
            {'engine': 'zerotts', 'voice': 'maichi', 'region': 'unknown'},
            {'engine': 'zerotts', 'voice': 'hamy', 'region': 'unknown'}]}
        self.path = self.root / 'voices.json'
        f.atomic_json(self.path, self.config)
        self.args = argparse.Namespace(job='test', ids=['line_001', 'line_002'], voice_set=str(self.path))

    def tearDown(self):
        self.temp.cleanup()

    def test_preview_approval_does_not_approve_render(self):
        with patch.object(f, 'load_job', return_value=(self.root, self.data)):
            f.approve_audition(self.args)
        data = f.read_json(self.root / 'dialogue.json')
        f.audition_approved(data)
        self.assertIsNone(data.get('approved_script'))
        with self.assertRaises(ValueError):
            f.approved(data)
        data['lines'][0]['spoken_vi'] = 'Another sentence'
        with self.assertRaises(ValueError):
            f.audition_approved(data)

    def test_full_approval_still_allows_audition(self):
        self.data['approved_script'] = f.script_signature(self.data)
        f.audition_approved(self.data)

    def test_generate_for_review_requires_audition_but_not_final_approval(self):
        args = argparse.Namespace(job='test', for_review=True)
        with patch.object(f, 'load_job', return_value=(self.root, self.data)), \
                patch.object(f, 'synthesize') as synth, patch.object(f, 'timing_report') as report, \
                patch.object(f, 'checked_take'), patch.object(f, 'review'):
            with self.assertRaises(ValueError):
                f.generate(args)
            synth.assert_not_called()
            self.data['approved_audition'] = f.script_signature(self.data)
            f.generate(args)
            requests = synth.call_args.args[1]
            self.assertEqual(len(requests), 2)
            self.assertEqual({r[1] for r in requests}, {'preset_a'})
            self.assertEqual({r[2] for r in requests}, {1})
            self.assertIsNone(self.data.get('approved_script'))
            self.assertTrue(all(r.get('chosen_take') for r in self.data['lines']))
            self.assertTrue(all('take_approval' not in r for r in self.data['lines']))
            report.assert_called_once()
            args.for_review = False
            with self.assertRaises(ValueError):
                f.generate(args)

    def test_generate_for_review_still_requires_cast(self):
        self.data['approved_audition'] = f.script_signature(self.data)
        self.data['cast'] = {}
        with patch.object(f, 'load_job', return_value=(self.root, self.data)):
            with self.assertRaisesRegex(ValueError, 'cast'):
                f.generate(argparse.Namespace(job='test', for_review=True))

    def test_failed_synthesis_does_not_select_incomplete_batch(self):
        self.data['approved_audition'] = f.script_signature(self.data)
        with patch.object(f, 'load_job', return_value=(self.root, self.data)), \
                patch.object(f, 'synthesize', side_effect=ValueError('worker failed')), \
                patch.object(f, 'select_first_takes') as select:
            with self.assertRaisesRegex(ValueError, 'worker failed'):
                f.generate(argparse.Namespace(job='test', for_review=True))
            select.assert_not_called()

    def test_auto_selection_checks_all_takes_before_changing_any_line(self):
        before = copy.deepcopy(self.data)
        with patch.object(f, 'checked_take', side_effect=[None, ValueError('missing')]):
            with self.assertRaisesRegex(ValueError, 'missing'):
                f.select_first_takes(self.root, self.data)
        self.assertEqual(self.data, before)

    def test_auto_selection_is_not_listening_or_final_approval(self):
        for row in self.data['lines']:
            row.update(take_approval='old', take_review_approval='old')
        with patch.object(f, 'checked_take'), patch.object(f, 'review'):
            f.select_first_takes(self.root, self.data)
        saved = f.read_json(self.root / 'dialogue.json')
        for row in saved['lines']:
            self.assertEqual(row['take_auto_selection'],
                             {'script': f.script_signature(saved), 'take': row['chosen_take']})
            self.assertNotIn('take_approval', row)
            self.assertNotIn('take_review_approval', row)

    def test_voice_set_preserves_unknown_regions_and_unicode(self):
        voices = f.audition_voices(self.args, self.root)
        self.assertEqual(voices[0]['voice'], 'Tr\u00fac Ly')
        self.assertEqual([v['region'] for v in voices], ['north', 'south', 'unknown', 'unknown'])

    def test_invalid_config_and_conflicting_flags(self):
        for field, value in [('region', 'assumed_south'), ('engine', 'other'), ('voice', '')]:
            bad = copy.deepcopy(self.config)
            bad['voices'][0][field] = value
            f.atomic_json(self.path, bad)
            with self.assertRaises(ValueError):
                f.audition_voices(self.args, self.root)
        bad = copy.deepcopy(self.config)
        bad['voices'][1] = bad['voices'][0]
        f.atomic_json(self.path, bad)
        with self.assertRaises(ValueError):
            f.audition_voices(self.args, self.root)
        f.atomic_json(self.path, self.config)
        self.args.vieneu_north = 'legacy'
        with self.assertRaises(ValueError):
            f.audition_voices(self.args, self.root)

    def test_catalog_mismatch_rejected(self):
        f.atomic_json(self.root / 'vieneu.voices.json', {'voices': [{'id': 'different'}]})
        with self.assertRaisesRegex(ValueError, 'absent'):
            f.audition_voices(self.args, self.root)

    def test_legacy_region_flags(self):
        args = f.parser().parse_args(['audition', '--job', 'test', '--ids', 'a', 'b',
                                     '--vieneu-north', 'vn', '--vieneu-south', 'vs',
                                     '--zerotts-north', 'zn', '--zerotts-south', 'zs'])
        self.assertEqual(len(f.audition_voices(args, self.root)), 4)

    def test_eight_samples_only_after_approval(self):
        with patch.object(f, 'load_job', return_value=(self.root, self.data)), \
                patch.object(f, 'synthesize') as synth:
            with self.assertRaises(ValueError):
                f.audition(self.args)
            synth.assert_not_called()
            self.data['approved_audition'] = f.script_signature(self.data)
            f.audition(self.args)
            root, requests = synth.call_args.args
            self.assertEqual(root, self.root)
            self.assertEqual(len(requests), 8)
            self.assertEqual(sum(r[4] == 'unknown' for r in requests), 4)
            self.assertIsNone(self.data.get('approved_script'))


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
class MediaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.patch_jobs = patch.object(f, 'JOBS', self.root / 'jobs')
        self.patch_jobs.start()

    def tearDown(self):
        self.patch_jobs.stop()
        self.temp.cleanup()

    def tone(self, target, seconds=1):
        f.ffmpeg('-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
                 '-t', str(seconds), '-ac', '2', '-c:a', 'pcm_s24le', target)

    def test_short_take_keeps_duration_without_stretch(self):
        source, target = self.root / 'short.wav', self.root / 'fit.wav'
        self.tone(source, .4)
        with patch.object(f, 'ffmpeg', wraps=f.ffmpeg) as encode:
            result = f.fit_audio(source, target, 1, 0, 'natural')
            self.assertNotIn('atempo', str(encode.call_args))
        self.assertEqual(result['tempo'], 1)
        self.assertAlmostEqual(result['duration'], .4, places=4)
        self.assertAlmostEqual(result['gap_after'], .6, places=4)

    def test_long_take_speeds_up_without_overrunning_slot(self):
        source, target = self.root / 'long.wav', self.root / 'fit.wav'
        self.tone(source, 1.04)
        result = f.fit_audio(source, target, 1, 0, 'natural')
        self.assertLessEqual(result['tempo'], 1.10)
        self.assertGreater(result['tempo'], 1)
        self.assertLessEqual(result['duration'], 1 + 1/48000)

    def test_excessive_duration_rejected_before_encoding(self):
        source, target = self.root / 'long.wav', self.root / 'fit.wav'
        self.tone(source, 1.2)
        with patch.object(f, 'ffmpeg') as encode:
            with self.assertRaisesRegex(ValueError, 'outside'):
                f.fit_audio(source, target, 1, 0, 'natural', max_tempo=1.1)
            encode.assert_not_called()
        self.assertFalse(target.exists())

    def test_adaptive_speedup_over_10_percent_encodes_without_truncation(self):
        source, target = self.root / 'adaptive.wav', self.root / 'fit.wav'
        self.tone(source, 1.3)
        before = f.file_hash(source)
        result = f.fit_audio(source, target, 1, 0, 'natural', max_tempo=1.4)
        self.assertAlmostEqual(result['requested_tempo'], 1.3)
        self.assertGreaterEqual(result['tempo'], 1.3)
        self.assertLessEqual(result['tempo'], 1.4)
        self.assertLessEqual(result['duration'], 1 + 1/48000)
        self.assertEqual(f.file_hash(source), before)

    def test_report_and_cast_sheet_do_not_select_takes(self):
        data = fixture()
        row = data['lines'][0]
        row['end'] = 2.1
        source = self.root / 'short.wav'
        self.tone(source, 1.12)
        selected = {'line_id': row['id'], 'spec': f.synthesis_spec(row, 'vieneu', 'preset_a', 1),
                    'path': source.name, 'sha256': f.file_hash(source), 'duration': 1.12}
        wrong = {**selected, 'spec': f.synthesis_spec(row, 'zerotts', 'other_voice', 1)}
        stale = {**selected, 'spec': {**selected['spec'], 'text': 'Outdated words', 'take': 2}}
        f.atomic_json(self.root / 'takes.json', {'good': selected, 'other': wrong, 'stale': stale})
        report = f.timing_report(self.root, data)
        takes = report['lines'][0]['takes']
        self.assertEqual([t['status'] for t in takes], ['fits_naturally', 'stale_or_missing'])
        self.assertAlmostEqual(takes[0]['estimated_gap'], .78, places=4)
        self.assertIsNone(row.get('chosen_take'))
        self.assertFalse(report['approved'])
        f.review(self.root, data)
        sheet = (self.root / 'listen.cast.html').read_text(encoding='utf8')
        self.assertIn('preset_a', sheet)
        self.assertNotIn('other_voice', sheet)
        self.assertIn('STALE', sheet)

    def test_partial_worker_resume_and_voice_staleness(self):
        root = self.root
        data = fixture()
        f.atomic_json(root / 'dialogue.json', data)
        row = data['lines'][0]
        calls = []

        def mock_worker(engine, action, req, res):
            pending = f.read_json(req)['items']
            calls.append(len(pending))
            first = pending[0]
            self.tone(first['output'])
            f.atomic_json(res, {'items': [{k: first[k] for k in ('key', 'line_id', 'spec', 'region')}]})
            if len(pending) > 1:
                raise ValueError('Simulated interruption after first WAV')

        requests = [(row, 'preset_a', n, 'vieneu', 'cast') for n in (1, 2)]
        with patch.object(f, 'worker', side_effect=mock_worker):
            with self.assertRaises(ValueError):
                f.synthesize(root, requests)
            self.assertEqual(len(f.records(root)), 1)
            f.synthesize(root, requests)
            f.synthesize(root, requests)
        self.assertEqual(calls, [2, 1])
        self.assertEqual(len(f.records(root)), 2)
        key = next(iter(f.records(root)))
        f.checked_take(root, data, row, key)
        data['cast']['a']['voice'] = 'other'
        with self.assertRaisesRegex(ValueError, 'stale'):
            f.checked_take(root, data, row, key)

    def test_complete_mux_unchanged_video_and_source(self):
        source = self.root / 'source.mp4'
        f.ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=320x240:rate=24',
                 '-f', 'lavfi', '-i', 'sine=frequency=200:sample_rate=48000',
                 '-t', '3', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', source)
        self.check_mux(source, 72)

    def test_review_mix_does_not_approve_final_render(self):
        source = self.root / 'source.mp4'
        f.ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=320x240:rate=24',
                 '-f', 'lavfi', '-i', 'sine=frequency=200:sample_rate=48000',
                 '-t', '3', '-c:v', 'libx264', '-c:a', 'aac', source)
        self.check_mux(source, 72, for_review=True)

    def test_auto_selected_take_can_render_trial_only(self):
        source = self.root / 'source.mp4'
        f.ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=320x240:rate=24',
                 '-f', 'lavfi', '-i', 'sine=frequency=200:sample_rate=48000',
                 '-t', '3', '-c:v', 'libx264', '-c:a', 'aac', source)
        self.check_mux(source, 72, for_review=True, auto_select=True)

    @unittest.skipUnless(os.environ.get('FILMDUB_TEST_SOURCE'), 'Optional real-video stream-copy smoke test')
    def test_real_video_mux_without_modifying_source(self):
        self.check_mux(Path(os.environ['FILMDUB_TEST_SOURCE']),
                       int(os.environ.get('FILMDUB_TEST_FRAMES', '472')))

    def check_mux(self, source, expected_frames, for_review=False, auto_select=False):
        before = f.file_hash(source)
        f.init_job(argparse.Namespace(video=str(source), job='pilot'))
        root, data = f.load_job('pilot')
        template = fixture()
        data.update({k: template[k] for k in ('lines', 'language', 'cast')})
        data['approved_script'] = f.script_signature(data)
        row = data['lines'][0]
        wav = root / 'take.wav'
        self.tone(wav)
        f.atomic_json(root / 'takes.json', {'chosen': {
            'line_id': row['id'], 'path': wav.name, 'sha256': f.file_hash(wav),
            'duration': 1, 'spec': f.synthesis_spec(row, 'vieneu', 'preset_a', 1)}})
        row.update(chosen_take='chosen', take_approval=f.script_signature(data))
        bg = root / 'background.wav'
        f.ffmpeg('-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo',
                 '-t', str(data['source']['duration']), '-c:a', 'pcm_s24le', bg)
        data['background'] = dict(path=bg.name, sha256=f.file_hash(bg), approved=True,
                                  no_source_speech=True, effects_ok=True, rights_reviewed=True)
        if for_review:
            data['approved_audition'] = data.pop('approved_script')
            data['cast']['a']['rights_reviewed'] = False
            data['background'].update(approved=False, rights_reviewed=False, effects_ok=False,
                listening_review={'status': 'user_feedback_received', 'sha256': f.file_hash(bg)})
        f.atomic_json(root / 'dialogue.json', data)
        if for_review:
            f.choose(argparse.Namespace(job='pilot', line=row['id'], take='chosen', for_review=True))
            data = f.read_json(root / 'dialogue.json')
            self.assertNotIn('take_approval', data['lines'][0])
            self.assertEqual(data['lines'][0]['take_review_approval'],
                             {'script': f.script_signature(data), 'take': 'chosen'})
            if auto_select:
                spec = f.synthesis_spec(data['lines'][0], 'vieneu', 'preset_a', 1)
                key = row['id'] + '-' + f.digest(spec)[:20]
                catalog = f.records(root)
                catalog[key] = catalog.pop('chosen')
                f.atomic_json(root / 'takes.json', catalog)
                f.choose_first(argparse.Namespace(job='pilot'))
                data = f.read_json(root / 'dialogue.json')
        args = argparse.Namespace(job='pilot', name='v1', background_gain_db=-6, for_review=for_review)
        if for_review:
            strict = argparse.Namespace(**{**vars(args), 'for_review': False})
            with self.assertRaises(ValueError):
                f.render(strict)
            for field in ('background', 'lines'):
                bad = copy.deepcopy(data)
                if field == 'background':
                    bad['background']['listening_review']['sha256'] = 'changed'
                else:
                    selection_field = 'take_auto_selection' if auto_select else 'take_review_approval'
                    bad['lines'][0][selection_field]['take'] = 'other'
                with patch.object(f, 'load_job', return_value=(root, bad)):
                    with self.assertRaises(ValueError):
                        f.render(args)
        before_dialogue = f.file_hash(root / 'dialogue.json')
        f.render(args)
        self.assertEqual(f.file_hash(root / 'dialogue.json'), before_dialogue)
        self.assertEqual(f.read_json(root / 'renders/v1/render.json')['review_only'], for_review)
        output = root / 'renders/v1/preview.vi.mp4'
        info = f.probe(output)
        video = next(s for s in info['streams'] if s['codec_type'] == 'video')
        audio = next(s for s in info['streams'] if s['codec_type'] == 'audio')
        self.assertEqual(int(video['nb_frames']), expected_frames)
        self.assertEqual(int(audio['sample_rate']), 48000)
        self.assertEqual(f.file_hash(source), before)
        def video_hash(path):
            return f.run(['ffmpeg', '-v', 'error', '-i', path, '-map', '0:v:0',
                          '-c', 'copy', '-f', 'hash', '-hash', 'sha256', '-'], capture=True)
        self.assertEqual(video_hash(output), video_hash(source))
        with self.assertRaisesRegex(ValueError, 'exists'):
            f.render(args)
        with self.assertRaisesRegex(ValueError, 'exists'):
            f.init_job(argparse.Namespace(video=str(source), job='pilot'))


if __name__ == '__main__':
    unittest.main()
