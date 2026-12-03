import argparse
import copy
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import filmdub as f
import film_ai_review as ai
import film_ai_review_gate as gate
import film_translation as translation
from film_ui_edits import edit_dialogue
from test_film_ui import config
from test_filmdub import fixture


def item(sid='ocr_001', first=0, last=29, text='source', x=20):
    return {'id': sid, 'source_text': text, 'first_frame': first, 'last_frame': last,
            'bbox': {'x': x, 'y': 60, 'width': 80, 'height': 20}, 'classification': 'subtitle'}


def exchange(items=None):
    items = items or [item(), item('ocr_002', 30, 59)]
    evidence = [{'id': 'ev_00001', 'ocr_ids': [r['id'] for r in items]}]
    req = {'request_id': 'signature', 'batch_id': 'batch_001', 'items': items, 'evidence': evidence}
    source = {'path': 'video.mp4', 'sha256': 'video-hash', 'duration': 10, 'frames': 300,
              'width': 320, 'height': 180, 'fps': '30/1'}
    manifest = {'video': source, 'items': items, 'protected': []}
    proposal = {'ids': [r['id'] for r in items], 'source_texts': {r['id']: r['source_text'] for r in items},
        'classification': 'subtitle', 'text': 'full source', 'confidence': 'high', 'continuous': True,
        'first_frame': min(r['first_frame'] for r in items), 'last_frame': max(r['last_frame'] for r in items),
        'evidence_ids': ['ev_00001'], 'reason': 'Visible continuous caption in source images.'}
    response = {'type': 'filmdub-ai-review-response-v1', 'request_id': 'signature',
                'batch_id': 'batch_001', 'groups': [proposal]}
    return manifest, req, response


def draft(manifest, req, response):
    rows, groups = ai.compile_review(manifest, [req], {'batch_001': response})
    data = {'type': 'filmdub-dialogue-v1', 'source': manifest['video'], 'language': 'zh',
            'lines': rows, 'cast': {}, 'ai_review': {'groups': groups, 'final_approval': None}}
    f.use_single_narrator(data)
    return data


class ExchangeTests(unittest.TestCase):
    def test_batching_keeps_connected_groups_and_all_ids(self):
        items = [item('ocr_'+str(i), i*100, i*100+10) for i in range(61)]
        groups = ai.nearby_groups(items, 30)
        parts = ai.batches(groups)
        self.assertEqual([sum(map(len, b)) for b in parts], [20, 20, 20, 1])
        big = items[:25]
        self.assertEqual(ai.batches([big, items[25:]])[0], [big])
        self.assertEqual(len(ai.nearby_groups([item(), item('b', 30, 59)], 30)), 1)

    def test_validation_rejects_wrong_revision_source_missing_duplicate_unknown(self):
        _, req, response = exchange()
        variants = []
        r = copy.deepcopy(response); r['request_id'] = 'old'; variants.append(r)
        r = copy.deepcopy(response); r['groups'][0]['source_texts']['ocr_001'] = 'wrong'; variants.append(r)
        r = copy.deepcopy(response); r['groups'] *= 2; variants.append(r)
        r = copy.deepcopy(response); r['groups'][0]['ids'].append('context_only'); variants.append(r)
        r = copy.deepcopy(response); r['groups'][0]['last_frame'] = 500; variants.append(r)
        r = copy.deepcopy(response); r['groups'][0]['evidence_ids'] = ['unknown']; variants.append(r)
        r = copy.deepcopy(response); r['groups'] = []; variants.append(r)
        for value in variants:
            with self.subTest(value=value), self.assertRaises(ValueError):
                ai.validate_response(req, value)
        for malformed in ([], None, {'groups': [None], **{k: v for k, v in response.items() if k != 'groups'}}):
            with self.assertRaises(ValueError): ai.validate_response(req, malformed)

    def test_manual_classification_is_not_overridden(self):
        m, req, res = exchange([item()])
        m['items'][0].update(manual_classification='screen-text', classification='screen-text')
        data = draft(m, req, res)
        self.assertFalse(data['lines'][0]['dub'])
        self.assertEqual(gate.pending(data), ['line_001'])

    def test_safe_merge_keeps_all_evidence_and_raw_unchanged(self):
        m, req, res = exchange()
        before = copy.deepcopy(m)
        data = draft(m, req, res)
        self.assertEqual(m, before)
        row = data['lines'][0]
        self.assertEqual(len(data['lines']), 1)
        self.assertEqual(row['ocr_segment_ids'], ['ocr_001', 'ocr_002'])
        self.assertEqual(row['end'], 2)
        self.assertEqual(gate.pending(data), [])
        self.assertIsNone(data['ai_review']['final_approval'])
        self.assertEqual(row['source_review']['status'], 'ai_proposed')

    def test_unsafe_merge_preserves_original_rows_and_defers(self):
        for mutation in ('confidence', 'gap', 'lane', 'evidence', 'trim', 'continuous'):
            m, req, res = exchange()
            p = res['groups'][0]
            if mutation == 'confidence': p['confidence'] = 'medium'
            elif mutation == 'gap': m['items'][1]['first_frame'] = 40
            elif mutation == 'lane': m['items'][1]['bbox']['y'] = 130
            elif mutation == 'evidence': p['evidence_ids'] = []
            elif mutation == 'trim': p['first_frame'] = 1
            else: p['continuous'] = False
            data = draft(m, req, res)
            self.assertEqual(len(data['lines']), 2, mutation)
            self.assertEqual(len(gate.pending(data)), 2, mutation)

    def test_manual_edits_win_over_ai(self):
        m, req, res = exchange()
        protected = {**ai.raw_row(m['items'][0], m['video']), 'id': 'line_090', 'original': 'manually fixed',
                     'spoken_vi': 'Xin chao', 'source_review': {'status': 'manually_reviewed'}}
        m['protected'] = [protected]
        data = draft(m, req, res)
        self.assertEqual(f.line(data, 'line_090')['original'], 'manually fixed')
        self.assertEqual(len(data['lines']), 2)
        self.assertTrue(data['ai_review']['groups'][0]['protected'])

    def test_excluded_rows_stay_restorable_but_not_spoken_or_translated(self):
        m, req, res = exchange([item()])
        res['groups'][0]['classification'] = 'other-subtitle'
        data = draft(m, req, res)
        self.assertFalse(data['lines'][0]['dub'])
        self.assertEqual(data['lines'][0]['kind'], 'other-subtitle')
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); f.atomic_json(root/'dialogue.json', data)
            gate.restore_group(root, data, data['ai_review']['groups'][0]['id'])
            restored = f.read_json(root/'dialogue.json')
            self.assertTrue(restored['lines'][0]['dub'])
            self.assertEqual(gate.pending(restored), ['line_001'])

    def test_screen_text_translation_never_enters_tts(self):
        m, req, res = exchange([item()])
        res['groups'][0]['classification'] = 'screen-text'
        data = draft(m, req, res)
        request = translation.request_payload(data)
        self.assertFalse(request['lines'][0]['dub'])
        payload = {'type': 'filmdub-translations-v1', 'request_id': request['request_id'], 'video': request['video'],
            'translations': [{'id': 'line_001', 'sourceText': 'full source', 'spoken_vi': '',
                'subtitle_vi': 'Ten nhan vat', 'direction': '', 'confidence': 'high', 'needs_review': False}]}
        translated = translation.imported_dialogue(data, payload)
        self.assertEqual(f.spoken_rows(translated), [])
        self.assertEqual(translated['lines'][0]['subtitle_vi'], 'Ten nhan vat')
        payload['translations'][0]['spoken_vi'] = 'Read this'
        with self.assertRaises(ValueError): translation.imported_dialogue(data, payload)

    def test_source_edit_invalidates_translation_request(self):
        m, req, res = exchange()
        data = draft(m, req, res)
        request = translation.request_payload(data)
        after, _ = edit_dialogue(data, {'kind': 'edit', 'ids': ['line_001'],
            'values': {'original': 'fixed'}, 'reason': 'reviewed'})
        self.assertNotEqual(translation.request_payload(after)['request_id'], request['request_id'])
        self.assertEqual(gate.pending(after), ['line_001'])


class GateTests(unittest.TestCase):
    def test_ai_can_generate_isolated_samples_but_render_gate_runs_first(self):
        data = fixture(); data['ai_review'] = {'groups': [], 'final_approval': None}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(f, 'load_job', return_value=(root, data)), patch.object(f, 'synthesize') as synth, \
                    patch.object(f, 'select_first_takes'), patch.object(f, 'timing_report'), \
                    patch.object(f, 'audition_approved') as approve:
                f.generate(argparse.Namespace(job='demo', for_review=True, max_tempo=1.4))
                synth.assert_called_once(); approve.assert_not_called()
            with patch.object(f, 'load_job', return_value=(root, data)), patch.object(f, 'ffmpeg') as run:
                with self.assertRaisesRegex(ValueError, 'final listening'):
                    f.render(argparse.Namespace(job='demo'))
                run.assert_not_called()

    def test_recheck_selected_source_does_not_require_render(self):
        from film_ocr_recheck import make_plan
        m, req, res = exchange([item()]); data = draft(m, req, res)
        data['ocr_provenance'] = {'roi': [0, 40, 320, 60]}
        plan = make_plan(data, None, line_ids=['line_001'])
        self.assertEqual(plan['requested_line_ids'], ['line_001'])
        with self.assertRaises(ValueError): make_plan(data, None)

    def test_final_gate_invalidation_and_legacy_noop(self):
        data = fixture()
        gate.require_final(data)
        data['ai_review'] = {'groups': [], 'final_approval': None}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root/'bg.wav').write_bytes(b'wave')
            data['background'] = {'path': 'bg.wav', 'sha256': f.file_hash(root/'bg.wav'),
                                  'no_source_speech': True, 'effects_ok': True}
            data['lines'][0]['chosen_take'] = 'take'
            f.atomic_json(root/'dialogue.json', data)
            with self.assertRaises(ValueError): gate.require_final(data, root)
            with patch.object(f, 'checked_take'):
                gate.approve_final(root, data)
            approved = f.read_json(root/'dialogue.json')
            gate.require_final(approved, root)
            self.assertEqual(approved['approved_audition'], f.script_signature(approved))
            for kind in ('text', 'time', 'take', 'background'):
                changed = copy.deepcopy(approved)
                if kind == 'text': changed['lines'][0]['subtitle_vi'] = 'edited'
                elif kind == 'time': changed['lines'][0]['end'] += .1
                elif kind == 'take': changed['lines'][0]['chosen_take'] = 'other'
                else: changed['background']['sha256'] = 'other'
                with self.subTest(kind=kind), self.assertRaises(ValueError): gate.require_final(changed, root)

    def test_resolve_is_revision_bound_and_backup_written(self):
        m, req, res = exchange([item()]); res['groups'][0]['confidence'] = 'low'
        data = draft(m, req, res)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); f.atomic_json(root/'dialogue.json', data)
            gate.resolve_rows(root, data, ['line_001'])
            after = f.read_json(root/'dialogue.json')
            self.assertEqual(gate.pending(after), [])
            after['lines'][0]['chosen_take'] = 'new_take'
            self.assertEqual(gate.pending(after), ['line_001'])
            self.assertEqual(len(list(root.glob('ai-review-backup-*.json'))), 1)
            with self.assertRaises(ValueError): gate.resolve_rows(root, after, ['line_001'])

    def test_ai_audio_and_rebuild_do_not_forge_review(self):
        from film_workflow import Workflow, parser
        import film_ui
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); cfg = config(root)
            data = fixture(); data['ai_review'] = {'groups': []}
            flow = Workflow(cfg, parser().parse_args(['audio']))
            with patch.object(flow, 'load', return_value=(root, data)), patch.object(flow, 'run') as run:
                flow.execute('audio')
                self.assertEqual([c.args[1] for c in run.call_args_list], ['generate', 'separate'])
            f.atomic_json(root/'jobs/ocr/dialogue.json', data)
            app = film_ui.Application(root)
            with patch.object(app.tasks, 'start') as start, patch.object(app, 'revision', return_value='test'):
                app.start_action(cfg, {'action': 'rebuild'})
                commands = start.call_args.args[1]
                self.assertEqual(len(commands), 1)
                self.assertIn('generate', commands[0])


class ExportIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.addCleanup(patch.stopall)
        self.original_root = f.ROOT
        patch.object(f, 'ROOT', self.root).start(); patch.object(f, 'JOBS', self.root/'jobs').start()
        shutil.copy2(self.original_root/'Prompt_film_ocr_review_v1.txt', self.root/'Prompt_film_ocr_review_v1.txt')
        self.video = self.root/'source.mp4'; self.video.write_bytes(b'source')
        self.cfg = config(self.root); self.cfg['chinese_roi'] = [0, 0, 320, 180]
        self.cfgpath = self.root/'config.json'; f.atomic_json(self.cfgpath, self.cfg)
        self.source = {'path': str(self.video), 'sha256': f.file_hash(self.video), 'duration': 10,
                       'fps': '30/1', 'frames': 300, 'width': 320, 'height': 180}
        self.parent = {'type': 'filmdub-dialogue-v1', 'source': self.source, 'lines': [], 'cast': {}, 'language': None}
        self.audit = self.root/'jobs/source/ocr-run-test'
        self.raw = {'type': 'chinese-ocr-localization-timeline-v1', 'video': {'width': 320, 'height': 180,
            'total_frames': 300, 'frame_rate': 30}, 'segments': [
                {'id': 'ocr_001', 'text': 'source', 'first_visible_frame': 0, 'last_visible_frame': 29,
                 'text_bbox': item()['bbox'], 'start_time': 0, 'end_time': 1}]}
        f.atomic_json(self.audit.parent/'dialogue.json', self.parent)
        (self.audit.parent/'original.wav').write_bytes(b'original audio')
        f.atomic_json(self.audit/'manifest.json', {'source': self.source, 'roi': self.cfg['chinese_roi'],
                                                 'expected_frames': 300, 'probe_only': False})
        f.atomic_json(self.audit/'paddle.timeline.json', self.raw)
        from film_subtitle_style import report_signature
        sig = report_signature(self.raw, self.source, self.cfg['chinese_roi'])
        f.atomic_json(self.audit/('subtitle-style-'+sig[:16])/'report.json', {'signature': sig,
            'items': [{'id': 'ocr_001', 'status': 'review', 'reason': 'test', 'samples': []}]})

    def export(self):
        def pages(source, groups, directory, ctx):
            path = directory/'evidence.png'; path.write_bytes(b'image')
            return [{'id': 'ev_00001', 'ocr_ids': ['ocr_001'], 'file': path.name, 'sha256': f.file_hash(path)}]
        with patch('film_ai_review_images.evidence_pages', side_effect=pages):
            return ai.export_review(self.cfgpath, self.audit)

    def response(self, directory):
        manifest, requests = ai.read_export(directory)
        req = requests[0]
        _, _, response = exchange(req['items'])
        response.update(request_id=req['request_id'], batch_id=req['batch_id'])
        return response

    def test_export_import_publish_idempotent_without_mutating_raw_or_old_job(self):
        original = (self.audit/'paddle.timeline.json').read_bytes()
        directory = self.export()
        self.assertTrue((directory/'review-package.zip').exists())
        with self.assertRaisesRegex(ValueError, 'Missing review'): ai.publish_review(directory, 'new')
        response = self.response(directory)
        ai.store_response(directory, response); ai.store_response(directory, response)
        path = ai.publish_review(directory, 'new')
        self.assertEqual(ai.publish_review(directory, 'new'), path)
        self.assertEqual(f.read_json(path)['ocr_job'], 'new')
        new = f.read_json(f.JOBS/'new/dialogue.json')
        self.assertIsNone(new['ai_review']['final_approval'])
        self.assertEqual((self.audit/'paddle.timeline.json').read_bytes(), original)
        self.assertFalse((f.JOBS/'ocr').exists())
        self.assertEqual(f.read_json(self.cfgpath), self.cfg)

    def test_reject_stale_source_config_image_and_existing_target(self):
        directory = self.export(); response = self.response(directory); ai.store_response(directory, response)
        (f.JOBS/'new').mkdir()
        with self.assertRaisesRegex(ValueError, 'exists'): ai.publish_review(directory, 'new')
        f.atomic_json(self.cfgpath, {**self.cfg, 'max_tempo': 1.2})
        with self.assertRaisesRegex(ValueError, 'stale'): ai.store_response(directory, response)
        f.atomic_json(self.cfgpath, self.cfg)
        (directory/'batch_001/evidence.png').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Evidence'): ai.read_export(directory)

    def test_response_cannot_overwrite_previous_batch(self):
        directory = self.export(); response = self.response(directory); ai.store_response(directory, response)
        response['groups'][0]['text'] = 'different'
        with self.assertRaisesRegex(ValueError, 'another response'): ai.store_response(directory, response)

    def test_publication_recovers_receipt_after_interruption(self):
        directory = self.export(); ai.store_response(directory, self.response(directory))
        real_write = f.atomic_json
        def interrupted(path, value):
            if Path(path).name == 'published.json':
                raise OSError('simulated interruption')
            return real_write(path, value)
        with patch.object(f, 'atomic_json', side_effect=interrupted), self.assertRaises(OSError):
            ai.publish_review(directory, 'new')
        self.assertTrue((f.JOBS/'new/dialogue.json').is_file())
        path = ai.publish_review(directory, 'new')
        self.assertTrue(path.is_file()); self.assertTrue((directory/'published.json').is_file())


if __name__ == '__main__':
    unittest.main()
