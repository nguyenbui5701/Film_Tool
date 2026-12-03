import copy
import unittest

import film_caption_groups as groups
from film_ui_edits import edit_dialogue, overlaps, apply_audit_patch, audit_patch_identity
from film_translation import request_payload, imported_dialogue


def fixture():
    rows = []
    for i, (start, end, left) in enumerate([(56.033333,56.833333,False), (56.033333,57.6,True),
            (56.833333,57.9,False), (57.833333,58.1,True), (57.9,58.666667,False),
            (58.233333,58.333333,True), (58.6,59.066667,True), (58.666667,58.9,None),
            (58.666667,59.066667,False)], 15):
        text = '\u8bb8\u6696\u6696' if left else '\u4f60\u505a\u5d14\u65f6\u664f\u65c1\u8fb9\u7684\u7a7a\u4f4d'
        box = dict(x=412,y=885,width=262,height=95) if left else dict(x=666,y=871,width=847,height=121)
        if left is None:
            text, box = '\u4eba', dict(x=1680,y=952,width=128,height=40)
        rows.append(dict(id=f'line_{i:03}',original=text,start=start,end=end,caption_start=start,caption_end=end,
                         caption_bbox=box,ocr_segment_ids=[f'ocr_{i}'],ocr_raw_texts=[text],
                         kind='speech',dub=True,speaker='narrator',spoken_vi='',chosen_take=None))
    return dict(source=dict(duration=70,fps='30/1',frames=2100,path='test.mp4',sha256='source'),language='zh',lines=rows)


class GroupTests(unittest.TestCase):
    def test_asynchronous_f04_caption_reading_order_and_no_mutation(self):
        d = fixture(); before = copy.deepcopy(d)
        result = groups.proposals(d)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['ids'], [f'line_{i:03}' for i in range(15,24) if i != 22])
        self.assertEqual(result[0]['original'], '\u8bb8\u6696\u6696 \u4f60\u505a\u5d14\u65f6\u664f\u65c1\u8fb9\u7684\u7a7a\u4f4d')
        self.assertEqual(result[0]['start'],56.033333)
        self.assertEqual(result[0]['end'],59.066667)
        self.assertEqual(d, before)

    def test_classify_then_merge_skips_non_speech_without_losing_id(self):
        d = fixture()
        d, _ = edit_dialogue(d, dict(kind='edit', ids=['line_022'], values={'kind':'other-subtitle','dub':True},reason='source checked'), allow_remaining_overlaps=True)
        other = next(r for r in d['lines'] if r['id']=='line_022')
        self.assertFalse(other['dub'])
        p = groups.proposals(d)[0]
        result, summary = edit_dialogue(d, dict(kind='merge',ids=p['ids'],values={'original':p['original']},reason='watched source'), allow_remaining_overlaps=True)
        self.assertEqual(summary['kept_id'],'line_015')
        self.assertEqual(len(result['lines']),2)
        self.assertEqual(overlaps(result),[])
        speech=next(r for r in result['lines'] if r['dub'])
        self.assertEqual(len(speech['ocr_segment_ids']),8)
        self.assertEqual(next(r for r in result['lines'] if not r['dub']),other)
        self.assertEqual([r['id'] for r in request_payload(result)['lines']],['line_015'])

    def test_active_intervening_line_still_requires_review(self):
        d=fixture(); p=groups.proposals(d)[0]
        with self.assertRaisesRegex(ValueError,'consecutive'):
            edit_dialogue(d, dict(kind='merge',ids=p['ids'],values={'original':p['original']},reason='review'), allow_remaining_overlaps=True)

    def test_no_cross_y_cross_speaker_or_long_dropout(self):
        for changed in ('y','speaker','time'):
            d=fixture(); d['lines']=[d['lines'][0],d['lines'][1]]
            if changed=='y':d['lines'][1]['caption_bbox']['y']-=180
            elif changed=='speaker':d['lines'][1]['speaker']='other'
            else:d['lines'][1].update(start=61,end=62)
            self.assertEqual(groups.proposals(d),[],changed)

    def test_conflicting_text_at_same_position_not_concatenated(self):
        d=fixture();d['lines'][2]['original']='different wording'
        self.assertEqual(groups.proposals(d),[])

    def test_classification_patch_replays_without_raw_edits(self):
        d=fixture();raw={'segments':[1,2,3]};before=copy.deepcopy(raw);roi=[0,870,1920,126]
        patch={'type':'filmdub-caption-edits-v1','revision':audit_patch_identity(raw,d['source'],roi,d['lines']),
               'operations':[dict(kind='edit',ids=['line_022'],values={'kind':'screen-text'},reason='reviewed scene text')]}
        rows=apply_audit_patch(d['lines'],d['source'],roi,raw,patch)
        row=next(r for r in rows if r['id']=='line_022')
        self.assertEqual(row['kind'],'screen-text');self.assertFalse(row['dub'])
        self.assertEqual(raw,before)

    def test_classification_invalidates_request_and_take(self):
        d=fixture();d['approved_script']='approved';d['lines'][-2]['chosen_take']='old-take'
        old=request_payload(d)
        updated,_=edit_dialogue(d,dict(kind='edit',ids=['line_022'],values={'kind':'screen-text'},reason='checked'),allow_remaining_overlaps=True)
        self.assertNotEqual(request_payload(updated)['request_id'],old['request_id'])
        self.assertIsNone(updated['approved_script'])
        self.assertIsNone(next(r for r in updated['lines'] if r['id']=='line_022')['chosen_take'])
        with self.assertRaises(ValueError):
            imported_dialogue(updated,dict(type='filmdub-translations-v1',request_id=old['request_id'],video=old['video']))

    def test_unknown_classification_is_rejected(self):
        with self.assertRaises(ValueError):
            edit_dialogue(fixture(),dict(kind='edit',ids=['line_022'],values={'kind':'delete'},reason='review'),allow_remaining_overlaps=True)


if __name__=='__main__':
    unittest.main()
