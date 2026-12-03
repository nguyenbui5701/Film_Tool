import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import filmdub as f
import film_ai_review as ai
from film_ai_review_selection import select
from film_ai_review_bundles import reuse_pages, write_bundles
from test_film_ai_review import item, exchange


class SelectionTests(unittest.TestCase):
    def context(self):
        items = [item('ocr_001', 0, 29, '\u4f60\u597d'),
                 item('ocr_002', 30, 59, '\u4f60\u597d'),
                 item('ocr_003', 200, 229, '\u8c22\u8c22'),
                 item('ocr_004', 260, 289, '\u540d\u5b57')]
        items[-1]['classification'] = 'review'
        source = exchange()[0]['video']
        raw = {'type': 'chinese-ocr-localization-timeline-v1', 'video': {
            'width': 320, 'height': 180, 'total_frames': 300, 'frame_rate': 30}, 'segments': [
            {'id': r['id'], 'text': r['source_text'], 'text_bbox': r['bbox'],
             'first_visible_frame': r['first_frame'], 'last_visible_frame': r['last_frame']} for r in items]}
        ctx = {'parent': {'source': source, 'lines': []}, 'raw': raw,
            'report': {'signature': 'sig', 'items': [{'id': r['id'], 'status': r['classification']} for r in items]},
            'decisions': {}, 'manifest': {'roi': [0, 0, 320, 180]}, 'config': {}, 'protected': []}
        return ctx, items

    def test_selective_preserves_canonical_unselected_caption_and_full_coverage(self):
        ctx, items = self.context()
        selected, rows, stats = select(ctx, items, ai.nearby_groups(items, 30))
        self.assertEqual(selected, {'ocr_004'})
        self.assertEqual(stats['inherited_ids'], 3)
        self.assertTrue(any(set(r['ocr_segment_ids']) == {'ocr_001', 'ocr_002'} for r in rows))
        manifest, req, res = exchange([items[-1]])
        manifest.update(items=items, inherited_rows=rows)
        compiled, _ = ai.compile_review(manifest, [req], {req['batch_id']: res})
        self.assertEqual(sorted(i for r in compiled for i in r['ocr_segment_ids']), [r['id'] for r in items])
        inherited = [r for r in compiled if r.get('ai_review_passthrough')]
        self.assertEqual(len(inherited), 2)
        self.assertTrue(all('ai_review' not in r for r in inherited))

    def test_related_rows_are_selected_but_far_safe_captions_are_not(self):
        ctx, items = self.context()
        items[0]['classification'] = 'review'
        ctx['report']['items'][0]['status'] = 'review'
        items[0]['source_text'] = ctx['raw']['segments'][0]['text'] = '\u4f60'
        selected, rows, stats = select(ctx, items, ai.nearby_groups(items, 30))
        self.assertEqual(selected, {'ocr_001', 'ocr_002', 'ocr_004'})
        self.assertEqual(stats['related_ids'], 1)
        self.assertEqual([r['ocr_segment_ids'] for r in rows], [['ocr_003']])

    def test_missing_asr_is_not_a_silence_warning(self):
        ctx, items = self.context()
        _, _, stats = select(ctx, items, ai.nearby_groups(items, 30))
        self.assertFalse(stats['speech_reference']['available'])
        self.assertNotIn('ocr_without_speech_reference', str(stats['reasons']))
        ctx['parent'].update(asr_provenance={'complete': True, 'source_sha256': ctx['parent']['source']['sha256']})
        selected, _, stats = select(ctx, items, ai.nearby_groups(items, 30))
        self.assertEqual(len(selected), 4)
        self.assertTrue(stats['speech_reference']['available'])

    def test_response_cannot_edit_inherited_ids(self):
        _, req, res = exchange([item()])
        req['context_only'] = [item('ocr_002')]
        res['groups'][0]['ids'].append('ocr_002')
        with self.assertRaisesRegex(ValueError, 'Unknown'):
            ai.validate_response(req, res)

    def test_no_warnings_needs_no_model_response(self):
        ctx, items = self.context()
        items = items[:3]
        ctx['raw']['segments'] = ctx['raw']['segments'][:3]
        ctx['report']['items'] = ctx['report']['items'][:3]
        selected, inherited, _ = select(ctx, items, ai.nearby_groups(items, 30))
        self.assertFalse(selected)
        manifest = {'video': ctx['parent']['source'], 'items': items, 'inherited_rows': inherited}
        rows, history = ai.compile_review(manifest, [], {})
        self.assertEqual(len(rows), 2)
        self.assertEqual(history, [])


class BundleTests(unittest.TestCase):
    def test_whole_bundle_validated_before_any_write_and_partial_resume(self):
        _, first, r1 = exchange([item()])
        _, second, r2 = exchange([item('ocr_002')])
        second.update(batch_id='batch_002', request_id='second')
        r2.update(batch_id='batch_002', request_id='second')
        manifest = {'uploads': [{'bundle_id': 'bundle', 'batch_ids': ['batch_001', 'batch_002']}]}
        payload = {'type': 'filmdub-ai-review-bundle-response-v1', 'bundle_id': 'bundle', 'responses': [r1, r2]}
        with tempfile.TemporaryDirectory() as temp, patch.object(ai, 'read_export', return_value=(manifest, [first, second])):
            bad = copy.deepcopy(payload); bad['responses'][1]['request_id'] = 'wrong'
            with self.assertRaises(ValueError): ai.store_response(temp, bad)
            self.assertFalse((Path(temp)/'responses').exists())
            ai.store_response(temp, {**payload, 'responses': [r1]})
            self.assertFalse((Path(temp)/'responses/batch_002.json').exists())
            ai.store_response(temp, payload)
            ai.store_response(temp, payload)
            self.assertEqual(f.read_json(Path(temp)/'responses/batch_002.json'), r2)
            for response in ({**payload, 'bundle_id': 'old'}, {**payload, 'responses': [r1, r1]},
                             {**payload, 'responses': []}, {**payload, 'responses': [None]}):
                with self.assertRaises(ValueError): ai.store_response(temp, response)

    def test_upload_archives_contain_all_requests_images_and_no_foreign_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'Prompt_film_ocr_review_v1.txt').write_text('prompt')
            manifest = {'identity': 'sig', 'batches': []}
            for i in range(5):
                bid = 'batch_'+str(i)
                (root/bid).mkdir()
                (root/bid/'image.png').write_bytes(b'png'*100)
                f.atomic_json(root/bid/'request.json', {'test': i})
                manifest['batches'].append({'id': bid, 'request_id': str(i),
                    'request': bid+'/request.json', 'files': [bid+'/image.png']})
            write_bundles(root, manifest, 2)
            self.assertEqual(len(manifest['uploads']), 2)
            seen = []
            for upload in manifest['uploads']:
                with zipfile.ZipFile(root/upload['file']) as archive:
                    self.assertIn('upload-request.json', archive.namelist())
                    self.assertIn('SEND_TO_CHATGPT.txt', archive.namelist())
                    for bid in upload['batch_ids']:
                        self.assertIn(bid+'/image.png', archive.namelist())
                        self.assertIn(bid+'/request.json', archive.namelist())
                        seen.append(bid)
            self.assertEqual(seen, [b['id'] for b in manifest['batches']])

    def test_reuse_is_lossless_and_namespace_preserves_evidence_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root/'old').mkdir(); (root/'new').mkdir()
            (root/'old/a.png').write_bytes(b'original PNG')
            evidence = {'id': 'ev_1', 'file': 'a.png', 'ocr_ids': ['ocr_001'], 'sha256': f.file_hash(root/'old/a.png')}
            req = {'batch_id': 'old', 'items': [item()], 'evidence': [evidence]}
            result = reuse_pages([(root, [req])], [[item()]], root/'new')
            self.assertEqual(result[0]['id'], 'old_ev_1')
            self.assertEqual(f.file_hash(root/'new'/result[0]['file']), evidence['sha256'])
            self.assertEqual(evidence['file'], 'a.png')


if __name__ == '__main__':
    unittest.main()
