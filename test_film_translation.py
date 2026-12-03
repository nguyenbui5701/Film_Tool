import copy
import unittest

import filmdub as f
import film_translation as t
from test_filmdub import fixture


class TranslationTests(unittest.TestCase):
    def setUp(self):
        self.data = fixture()
        self.data['source'].update(path='input.mp4', frames=90, sha256='abc')
        self.data['approved_script'] = f.script_signature(self.data)
        self.data['approved_audition'] = self.data['approved_script']
        self.data['lines'][0].update(chosen_take='old', take_approval='old')
        req = t.request_payload(self.data)
        self.result = {'type': 'filmdub-translations-v1', 'request_id': req['request_id'],
                       'video': req['video'], 'translations': [{
                           'id': 'line_001', 'sourceText': 'source', 'spoken_vi': 'chao ban.',
                           'subtitle_vi': 'chao ban.', 'direction': 'calm', 'confidence': 'high',
                           'needs_review': False, 'review_note': ''}]}

    def test_import_never_changes_timing_source_or_cast_and_invalidates_changed_take(self):
        before = copy.deepcopy(self.data)
        out = t.imported_dialogue(self.data, self.result)
        for key in ('source', 'cast', 'language'):
            self.assertEqual(out[key], before[key])
        for key in ('original', 'start', 'end', 'speaker', 'kind', 'dub'):
            self.assertEqual(out['lines'][0][key], before['lines'][0][key])
        self.assertEqual(self.data, before)
        self.assertEqual(out['lines'][0]['spoken_vi'], 'Chao ban.')
        self.assertIsNone(out['approved_audition'])
        self.assertIsNone(out['approved_script'])
        self.assertIsNone(out['lines'][0]['chosen_take'])

    def test_reject_wrong_video_revision_ids_and_source(self):
        for change in ('video', 'hash', 'missing', 'duplicate', 'source', 'censor'):
            result = copy.deepcopy(self.result)
            if change == 'video': result['video']['filename'] = 'other.mp4'
            elif change == 'hash': result['request_id'] = 'old'
            elif change == 'missing': result['translations'] = []
            elif change == 'duplicate': result['translations'] *= 2
            elif change == 'source': result['translations'][0]['sourceText'] = 'wrong'
            else: result['translations'][0]['spoken_vi'] = 'c.h.e.t'
            with self.subTest(change=change), self.assertRaises(ValueError):
                t.imported_dialogue(self.data, result)

    def test_subtitle_only_change_does_not_invalidate_audio(self):
        item = self.result['translations'][0]
        item.update(spoken_vi=self.data['lines'][0]['spoken_vi'], subtitle_vi='Xin\nchao.')
        out = t.imported_dialogue(self.data, self.result)
        self.assertEqual(out['approved_script'], self.data['approved_script'])
        self.assertEqual(out['lines'][0]['chosen_take'], 'old')
        self.assertEqual(out['lines'][0]['subtitle_vi'], 'Xin\nChao.')

    def test_low_confidence_is_review_not_approval(self):
        self.result['translations'][0]['confidence'] = 'low'
        out = t.imported_dialogue(self.data, self.result)
        self.assertEqual(out['translation_import']['review_ids'], ['line_001'])
        self.assertTrue(out['translation_import']['human_review_required'])

    def test_context_and_timing_changes_reject_previous_export(self):
        self.data['lines'][0]['end'] = 1.3
        with self.assertRaises(ValueError):
            t.imported_dialogue(self.data, self.result)

    def test_visual_review_is_exported_and_cannot_be_cleared_by_model(self):
        self.data['lines'][0]['source_review'] = {'status': 'needs_review', 'reason': 'source typo'}
        req = t.request_payload(self.data)
        self.assertEqual(req['lines'][0]['sourceReview']['reason'], 'source typo')
        with self.assertRaises(ValueError):
            t.imported_dialogue(self.data, self.result)
        self.result['request_id'] = req['request_id']
        out = t.imported_dialogue(self.data, self.result)
        self.assertTrue(out['lines'][0]['translation_review']['needs_review'])
        self.assertEqual(out['translation_import']['review_ids'], ['line_001'])

    def test_excluded_labels_are_not_in_translation_request(self):
        self.data['lines'].append({**self.data['lines'][0], 'id': 'line_002',
                                   'kind': 'label', 'dub': False})
        req = t.request_payload(self.data)
        self.assertEqual([row['id'] for row in req['lines']], ['line_001'])


if __name__ == '__main__':
    unittest.main()
