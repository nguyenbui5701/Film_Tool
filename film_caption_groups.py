"""Spatial merge suggestions for human review; never rewrite OCR or timing."""
import copy
from fractions import Fraction

import filmdub as f


def proposals(data):
    from film_ocr import caption_key, union_bbox
    fps = float(Fraction(data['source'].get('fps', '30/1')))
    rows = [r for r in f.spoken_rows(data) if r.get('caption_bbox')
            and r.get('kind', 'speech') in ('speech', 'narration')]

    def same_position(a, b):
        aa, bb = a['caption_bbox'], b['caption_bbox']
        h = min(aa['height'], bb['height'])
        return (abs(aa['x']-bb['x']) <= .35*h
                and abs(aa['width']-bb['width']) <= .4*h
                and abs(aa['y']+aa['height']/2-bb['y']-bb['height']/2) <= .3*h)

    def neighbors(a, b):
        if a['speaker'] != b['speaker'] or a.get('kind') != b.get('kind'):
            return False
        aa, bb = a['caption_bbox'], b['caption_bbox']
        h = min(aa['height'], bb['height'])
        if h <= 0 or max(aa['height'], bb['height']) > 1.4*h:
            return False
        if abs(aa['y']+aa['height']/2-bb['y']-bb['height']/2) > .3*h:
            return False
        gap = max(a['start'], b['start'])-min(a['end'], b['end'])
        if caption_key(a['original']) == caption_key(b['original']) and same_position(a, b):
            return gap <= 8/fps+1e-6
        left, right = sorted((aa, bb), key=lambda q: q['x'])
        distance = right['x']-left['x']-left['width']
        return gap < -1/fps+1e-6 and -.2*h <= distance <= 2*h

    todo = {r['id']:r for r in rows}
    result = []
    while todo:
        _, first = todo.popitem()
        group, queue = [first], [first]
        while queue:
            a = queue.pop()
            for key, b in list(todo.items()):
                if neighbors(a, b):
                    group.append(b)
                    queue.append(b)
                    del todo[key]
        if len(group) < 2:
            continue
        columns = []
        for r in sorted(group, key=lambda r: r['caption_bbox']['x']):
            column = next((c for c in columns if caption_key(c[0]['original']) == caption_key(r['original'])
                           and all(same_position(x, r) for x in c)), None)
            if column is None:
                columns.append([r])
            else:
                column.append(r)
        if len(columns) < 2:
            continue
        boxes = []
        for column in columns:
            box = copy.deepcopy(column[0]['caption_bbox'])
            for r in column[1:]:
                box = union_bbox(box, r['caption_bbox'])
            boxes.append(box)
        # Conflicting reads at the same X are not a left-to-right sentence.
        if any(b['x'] < a['x']+a['width']-.2*min(a['height'], b['height'])
               for a, b in zip(boxes, boxes[1:])):
            continue
        ordered = sorted(group, key=lambda r:(r['start'], r['end'], r['id']))
        result.append({'ids':[r['id'] for r in ordered],
                       'original':' '.join(max(c, key=lambda r:len(r['original']))['original'] for c in columns),
                       'start':min(r['start'] for r in group), 'end':max(r['end'] for r in group),
                       'reading_order':[[r['id'] for r in c] for c in columns],
                       'reason':'Same-row caption parts; repeated reads collapsed left to right. Verify source and gaps.'})
    return sorted(result, key=lambda r:r['start'])
