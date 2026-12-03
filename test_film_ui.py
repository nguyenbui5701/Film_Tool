import copy
import argparse
import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import filmdub as f
import film_ui as ui
import film_ui_edits as edits
from film_ui_tasks import TaskRunner
from test_filmdub import fixture


def config(root):
    return {'video': str(root/'source.mp4'), 'source_job': 'source', 'ocr_job': 'ocr',
        'chinese_roi': [0, 0, 1920, 100], 'lane_samples': 80, 'subtitle_lane': None,
        'subtitle_filter': 'off', 'asr_reference': False, 'asr_assist': 'off', 'asr_language': 'auto',
        'probe_seconds': 45, 'request_file': 'request.json', 'translations_file': 'translations.json',
        'render_name': 'review_v1', 'max_tempo': 1.6, 'background_gain_db': -6,
        'package_file': 'package.v1.json', 'template_project': str(root/'template'),
        'project_root': str(root/'projects'), 'project_name': 'film', 'subtitle_placement': 'template'}


class EditTests(unittest.TestCase):
    def test_updated_server_code_requires_restart_instead_of_stale_signature(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            code = root/'film_confirmed_lane.py'
            code.write_text('VERSION = 1\n', encoding='utf-8')
            app = ui.Application(root)
            self.assertFalse(app.restart_required())
            code.write_text('VERSION = 2\n', encoding='utf-8')
            state = app.state()
            self.assertTrue(state['restart_required'])
            self.assertIn('do not rerun OCR', state['warning'])
            with self.assertRaisesRegex(ValueError, 'Server code changed'):
                app.require_idle()
            # Cancellation must remain available even after a code update.
            with patch.object(app.tasks, 'stop') as stop:
                app.api('stop', {})
                stop.assert_called_once()

    def test_new_video_confirmation_does_not_require_missing_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            app = ui.Application(root)
            c = config(root)
            c.update(subtitle_language_filter='confirmed-lane',
                     subtitle_lane_confirmation=str(root/'missing-confirmation.json'))
            with self.assertRaisesRegex(ValueError, 'Run Prepare'):
                app.confirmed_lane(c)
            f.atomic_json(root/'jobs/source/dialogue.json', fixture())
            with self.assertRaisesRegex(ValueError, 'Wait for Prepare'):
                app.confirmed_lane(c)
            f.atomic_json(root/'jobs/source/subtitle-lanes.json', {})
            with self.assertRaisesRegex(ValueError, 'generated automatically'):
                app.confirmed_lane(c)
            with patch.object(app.tasks, 'start') as start, patch.object(app, 'revision', return_value='test'):
                app.start_action(c, {'action': 'prepare'})
                start.assert_called_once()
                self.assertIn('prepare', start.call_args.args[1][0])

    def test_unpublished_job_blocks_downstream_before_starting_task(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            app = ui.Application(root)
            with patch.object(app, 'snapshot') as snapshot, patch.object(app.tasks, 'start') as start:
                for action in ('export', 'import-translation', 'audio', 'render', 'package',
                               'capcut', 'review-background', 'timing', 'rebuild', 'recheck'):
                    with self.subTest(action=action), self.assertRaisesRegex(ValueError, 'Import audit'):
                        app.start_action(config(root), {'action': action, 'confirmed': True})
                snapshot.assert_not_called()
                start.assert_not_called()

    def test_import_candidate_patch_before_publication(self):
        import film_ocr
        from test_film_ocr import inputs
        data, roi, raw = inputs()
        raw['segments'][0]['text'] = '\u4f60\u597d\u4e16\u754c'
        raw['segments'].append({**copy.deepcopy(raw['segments'][0]), 'id': 'ocr_002',
            'text': '\u4f60\u597d\u4e16\u95f4', 'first_visible_frame': 20, 'last_visible_frame': 50})
        rows, report = film_ocr.convert_timeline(raw, data, roi, 300)
        self.assertTrue(report['overlapping_lines'])
        patch_data = {'type': 'filmdub-caption-edits-v1',
            'revision': edits.audit_patch_identity(raw, data['source'], roi, rows),
            'operations': [{'kind': 'merge', 'ids': ['line_001', 'line_002'],
                'values': {'original': raw['segments'][0]['text']}, 'reason': 'Reviewed source video'}]}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            audit = root/'source/ocr-run-fixture'
            f.atomic_json(audit/'paddle.timeline.json', raw)
            f.atomic_json(audit/'manifest.json', {'source': data['source'], 'roi': roi,
                'probe_only': False, 'expected_frames': 300})
            f.atomic_json(audit/'patch.json', patch_data)
            before = (audit/'paddle.timeline.json').read_bytes()
            args = argparse.Namespace(command='import', job='source', new_job='new', audit_dir=str(audit),
                roi=roi, asr_assist='off', asr_fallback=False, caption_layout='legacy', subtitle_filter='off',
                caption_edits=str(audit/'patch.json'))
            with patch.object(f, 'JOBS', root), patch.object(f, 'load_job', return_value=(audit.parent, data)), \
                    patch.object(film_ocr, 'publish_job') as publish:
                film_ocr.process(args)
            self.assertEqual(len(publish.call_args.args[3]), 1)
            self.assertEqual(publish.call_args.args[4]['overlapping_lines'], [])
            self.assertEqual((audit/'paddle.timeline.json').read_bytes(), before)

    def data(self):
        d = fixture()
        d['lines'][0].update(original='same', ocr_segment_ids=['ocr_a'], ocr_raw_texts=['raw a'])
        d['lines'].append({**copy.deepcopy(d['lines'][0]), 'id': 'line_002', 'start': 1.2, 'end': 2,
                           'ocr_segment_ids': ['ocr_b'], 'ocr_raw_texts': ['raw b']})
        d['approved_script'] = 'approved'
        return d

    def test_edit_invalidates_approval_and_preserves_original_evidence(self):
        d = self.data()
        after, _ = edits.edit_dialogue(d, {'kind': 'edit', 'ids': ['line_001'], 'values': {'original': 'corrected', 'end': 1.1}, 'reason': 'watched source'})
        self.assertEqual(d['lines'][0]['original'], 'same')
        self.assertEqual(after['lines'][0]['ocr_raw_texts'], ['raw a'])
        self.assertIsNone(after['approved_script'])
        self.assertEqual(after['lines'][0]['caption_end'], 1.1)

    def test_merge_differing_source_requires_reviewed_wording(self):
        d = self.data()
        d['lines'][1]['original'] = 'variant'
        operation = {'kind': 'merge', 'ids': ['line_001', 'line_002'], 'values': {}, 'reason': 'source reviewed'}
        with self.assertRaisesRegex(ValueError, 'original'):
            edits.edit_dialogue(d, operation)
        operation['values']['original'] = 'corrected'
        after, summary = edits.edit_dialogue(d, operation)
        self.assertEqual(len(after['lines']), 1)
        self.assertEqual(summary['kept_id'], 'line_001')
        self.assertEqual(after['lines'][0]['ocr_segment_ids'], ['ocr_a', 'ocr_b'])
        self.assertEqual(after['lines'][0]['ocr_raw_texts'], ['raw a', 'raw b'])

    def test_overlap_bounds_nonconsecutive_and_unknown_fields_rejected(self):
        for values in ({'end': 1.5}, {'end': 4}, {'start': float('nan')}, {'start': True}, {'chosen_take': 'evil'}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                edits.edit_dialogue(self.data(), {'kind': 'edit', 'ids': ['line_001'], 'values': values, 'reason': 'review'})
        d = self.data()
        d['lines'].append({**d['lines'][1], 'id': 'line_003', 'start': 2, 'end': 2.5})
        with self.assertRaisesRegex(ValueError, 'consecutive'):
            edits.edit_dialogue(d, {'kind': 'merge', 'ids': ['line_001', 'line_003'], 'values': {}, 'reason': 'review'})

    def test_audit_patch_revision_and_no_raw_mutation(self):
        d = self.data()
        d['lines'][1]['start'] = 1
        raw = {'segments': [1, 2]}
        patch_data = {'type': 'filmdub-caption-edits-v1',
            'revision': edits.audit_patch_identity(raw, d['source'], [0, 0, 10, 10], d['lines']),
            'operations': [{'kind': 'merge', 'ids': ['line_001', 'line_002'], 'values': {}, 'reason': 'review'}]}
        rows = edits.apply_audit_patch(d['lines'], d['source'], [0, 0, 10, 10], raw, patch_data)
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(d['lines']), 2)
        self.assertEqual(raw, {'segments': [1, 2]})
        with self.assertRaisesRegex(ValueError, 'revision'):
            edits.apply_audit_patch(d['lines'], d['source'], [2, 0, 10, 10], raw, patch_data)

    def test_unrelated_ids_not_renumbered_and_disable_speech(self):
        d = self.data()
        d['lines'][1]['id'] = 'line_099'
        after, _ = edits.edit_dialogue(d, {'kind': 'edit', 'ids': ['line_001'], 'values': {'dub': False}, 'reason': 'label'})
        self.assertEqual(after['lines'][1]['id'], 'line_099')
        self.assertFalse(after['lines'][0]['dub'])


class AppTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.addCleanup(patch.stopall)
        patch.object(f, 'ROOT', self.root).start()
        patch.object(f, 'JOBS', self.root/'jobs').start()
        (self.root/'source.mp4').write_bytes(b'video fixture')
        self.c = config(self.root)
        self.data = EditTests().data()
        self.data['source'].update(path=str(self.root/'source.mp4'), sha256=f.file_hash(self.root/'source.mp4'),
                                   width=1920, height=1080, fps='30/1', frames=90)
        f.atomic_json(self.root/'film_workflow.json', self.c)
        f.atomic_json(self.root/'jobs/ocr/dialogue.json', self.data)
        f.atomic_json(self.root/'jobs/source/dialogue.json', {**self.data, 'lines': []})
        self.app = ui.Application(self.root)
        self.app.api('open', {'path': 'film_workflow.json'})
        self.addCleanup(self.app.tasks.close)

    def body(self, **kwargs):
        return {'revision': self.app.revision(self.c), **kwargs}

    def test_state_and_stale_config_write(self):
        state = self.app.state()
        self.assertEqual(len(state['lines']), 2)
        f.atomic_json(self.app.config_path, {**self.c, 'max_tempo': 2})
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.app.api('config', {'revision': state['revision'], 'config': self.c})

    def test_preview_apply_backup_and_old_preview_rejected(self):
        operation = {'kind': 'edit', 'ids': ['line_001'], 'values': {'spoken_vi': 'Updated'}, 'reason': 'reviewed'}
        result = self.app.api('preview-edit', self.body(operation=operation))
        self.assertEqual(f.read_json(self.root/'jobs/ocr/dialogue.json'), self.data)
        body = self.body(preview_id=result['preview_id'], confirmed=True)
        self.app.api('apply-edit', body)
        after = f.read_json(self.root/'jobs/ocr/dialogue.json')
        self.assertEqual(after['lines'][0]['spoken_vi'], 'Updated')
        self.assertIsNone(after['lines'][0]['chosen_take'])
        self.assertEqual(len(list((self.root/'jobs/ocr').glob('ocr-repair-backup-*'))), 1)
        with self.assertRaises(ValueError):
            self.app.api('apply-edit', body)

    def test_direct_save_without_note_or_preview_preserves_backup(self):
        operation = {'kind': 'edit', 'ids': ['line_001'], 'values': {'spoken_vi': 'Updated'}}
        body = self.body(operation=operation)
        self.app.api('save-edit', body)
        after = f.read_json(self.root/'jobs/ocr/dialogue.json')
        self.assertEqual(after['lines'][0]['spoken_vi'], 'Updated')
        self.assertIsNone(after['lines'][0]['chosen_take'])
        self.assertEqual(len(list((self.root/'jobs/ocr').glob('ocr-repair-backup-*'))), 1)
        self.assertFalse(self.app.previews)
        self.assertNotIn('reason', operation)
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.app.api('save-edit', body)

    def test_direct_save_still_rejects_bad_timing_and_busy_task(self):
        for values in ({'end': 100}, {'end': 2.5}):
            with self.assertRaises(ValueError):
                self.app.api('save-edit', self.body(operation={
                    'kind': 'edit', 'ids': ['line_001'], 'values': values}))
            self.assertEqual(f.read_json(self.root/'jobs/ocr/dialogue.json'), self.data)
        self.app.tasks.current = {'status': 'running'}
        with self.assertRaisesRegex(ValueError, 'running'):
            self.app.api('save-edit', self.body(operation={
                'kind': 'edit', 'ids': ['line_001'], 'values': {'spoken_vi': 'Updated'}}))
        self.app.tasks.current = None

    def test_direct_merge_keeps_first_id_and_source_evidence(self):
        self.app.api('save-edit', self.body(operation={
            'kind': 'merge', 'ids': ['line_001', 'line_002'],
            'values': {'original': 'Merged source', 'spoken_vi': 'Merged speech',
                       'subtitle_vi': 'Merged subtitle'}}))
        after = f.read_json(self.root/'jobs/ocr/dialogue.json')
        self.assertEqual(len(after['lines']), 1)
        self.assertEqual(after['lines'][0]['id'], 'line_001')
        self.assertEqual(after['lines'][0]['source_review']['previous_ids'],
                         ['line_001', 'line_002'])
        self.assertEqual(after['lines'][0].get('ocr_segment_ids', []), list(dict.fromkeys(
            oid for row in self.data['lines'] for oid in row.get('ocr_segment_ids', []))))

    def test_confirmation_and_busy_lock(self):
        with self.assertRaisesRegex(ValueError, 'confirmation'):
            self.app.api('action', self.body(action='audio'))
        self.app.tasks.current = {'status': 'running'}
        with self.assertRaisesRegex(ValueError, 'running'):
            self.app.api('config', self.body(config=self.c))
        self.app.tasks.current = None

    def test_rebuild_reuses_background_and_snapshots_config(self):
        with patch.object(self.app.tasks, 'start', return_value={}) as start:
            self.app.api('action', self.body(action='rebuild', confirmed=True))
            commands = start.call_args.args[1]
        self.assertEqual(len(commands), 3)
        self.assertIn('generate', commands[1])
        self.assertNotIn('separate', str(commands))
        self.assertIn('render', commands[2])

    def test_new_names_never_overwrite_outputs(self):
        (self.root/'jobs/ocr/renders/review_v1').mkdir(parents=True)
        f.atomic_json(self.root/'jobs/ocr/package.v1.json', {})
        (self.root/'projects/film').mkdir(parents=True)
        names = self.app.next_names(self.c)
        self.assertEqual(names['render_name'], 'review_v2')
        self.assertNotEqual(names['package_file'], self.c['package_file'])
        self.assertEqual(names['project_name'], 'film_v2')

    def test_translation_wrong_revision_does_not_write_file(self):
        with self.assertRaises(ValueError):
            self.app.api('action', self.body(action='import-translation', translation={'type': 'wrong'}))
        self.assertFalse((self.root/'jobs/ocr/translations.json').exists())

    def test_decisions_all_ids_and_signature(self):
        audit = self.root/'jobs/source/ocr-run-test'
        report_path = audit/'subtitle-style-test/report.json'
        report = {'signature': 'sig', 'items': [{'id': 'ocr_a', 'status': 'review'},
                                                {'id': 'ocr_b', 'status': 'subtitle'}]}
        f.atomic_json(audit/'paddle.timeline.json', {'segments': [{'id': 'ocr_a'}, {'id': 'ocr_b'}]})
        f.atomic_json(report_path, report)
        with patch.object(self.app, 'audit', return_value=audit), patch.object(self.app, 'style', return_value=(report_path, report)):
            self.app.api('decisions', self.body(signature='sig', decisions={'ocr_a': 'subtitle', 'ocr_b': 'screen-text'}))
            saved = f.read_json(report_path.parent/'decisions.reviewed.json')
            self.assertEqual(saved['decisions']['ocr_b'], 'screen-text')
            with self.assertRaisesRegex(ValueError, 'signature'):
                self.app.api('decisions', self.body(signature='old', decisions={}))


class HttpTests(unittest.TestCase):
    setUp = AppTests.setUp

    def test_security_range_and_unknown_assets(self):
        server = ui.ThreadingHTTPServer(('127.0.0.1', 0), ui.Handler)
        server.app, server.token = self.app, 'test-secret'
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            connection = http.client.HTTPConnection('127.0.0.1', server.server_port)
            cookie = {'Cookie': 'film_session=test-secret'}
            connection.request('GET', '/api/state')
            self.assertEqual(connection.getresponse().status, 403)
            connection.close()
            connection.request('POST', '/api/stop', '{}', {**cookie, 'Content-Type': 'application/json', 'X-Film-Token': 'test-secret', 'Origin': 'https://example.com'})
            self.assertEqual(connection.getresponse().status, 403)
            connection.close()
            url = self.app.asset(self.root/'source.mp4')
            connection.request('GET', url, headers={**cookie, 'Range': 'bytes=0-4'})
            response = connection.getresponse()
            self.assertEqual(response.status, 206)
            self.assertEqual(response.read(), b'video')
            connection.request('GET', '/media/unregistered', headers=cookie)
            self.assertEqual(connection.getresponse().status, 403)
            connection.close()
            connection.request('POST', '/api/stop', '{}', {**cookie, 'Content-Type': 'application/json'})
            self.assertEqual(connection.getresponse().status, 403)
            connection.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


class TaskTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'Windows byte-range locking')
    def test_second_launcher_reuses_locked_server_without_reading_lock(self):
        import msvcrt
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            f.atomic_json(root/'.film-ui/server.json', {'url': 'http://127.0.0.1:8790/'})
            with (root/'.film-ui.lock').open('w+b') as owner:
                owner.write(b'0')
                owner.flush()
                owner.seek(0)
                msvcrt.locking(owner.fileno(), msvcrt.LK_NBLCK, 1)
                try:
                    with patch.object(f, 'ROOT', root), patch.object(sys, 'argv', ['film_ui.py', '--no-browser']), \
                            patch.object(ui, 'Application') as app:
                        ui.main()
                    app.assert_not_called()
                finally:
                    owner.seek(0)
                    msvcrt.locking(owner.fileno(), msvcrt.LK_UNLCK, 1)

    def test_logs_cancellation_and_interrupted_recovery(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            f.atomic_json(path/'old.json', {'id': 'old', 'status': 'running'})
            runner = TaskRunner(path)
            self.assertEqual(f.read_json(path/'old.json')['status'], 'interrupted')
            try:
                runner.start('test', [[sys.executable, '-u', '-c', "import time;print('ready',flush=True);time.sleep(30)"]], {})
                with self.assertRaises(ValueError):
                    runner.start('duplicate', [], {})
                until = time.time()+10
                while time.time()<until and 'ready' not in runner.status().get('log', ''):
                    time.sleep(.05)
                self.assertIn('ready', runner.status().get('log', ''))
                runner.stop()
                runner.close()
                self.assertEqual(runner.status()['status'], 'cancelled')
            finally:
                runner.close()


if __name__ == '__main__':
    unittest.main()
