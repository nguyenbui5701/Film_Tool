"""Conservative cleanup for strongly centered film subtitles, with exclusions audited."""
import copy
import statistics


def center(box):
    return box['x']+box['width']/2, box['y']+box['height']/2


def clean_centered_captions(candidates, fps, width):
    # Import at call time: the ordinary ROI converter can still run unchanged.
    from film_ocr import caption_key, same_lane, union_bbox, merge_caption_rows
    rows = copy.deepcopy(candidates)
    excluded, repairs = [], []
    anchors = [r for r in rows if len(caption_key(r['original'])) >= 4
               and r['end']-r['start'] >= .3 and r['ocr_confidence'] == 'high'
               and abs(center(r['caption_bbox'])[0]-width/2) <= .06*width]
    if len(anchors) < 20:
        return rows, excluded, repairs, None
    cx = statistics.median(center(r['caption_bbox'])[0] for r in anchors)
    h = statistics.median(r['caption_bbox']['height'] for r in anchors)
    spread = statistics.median(abs(center(r['caption_bbox'])[0]-cx) for r in anchors)
    if spread > .012*width:
        return rows, excluded, repairs, None
    model = {'center_x': cx, 'median_height': h, 'anchor_count': len(anchors),
             'center_median_deviation': spread, 'human_review_required': True}

    def audit(row, reason):
        excluded.append({**copy.deepcopy(row), 'reason': reason, 'dub': False})

    def overlap(a, b):
        return max(0, min(a['end'], b['end'])-max(a['start'], b['start']))

    def aligned(a, b):
        aa, bb = a['caption_bbox'], b['caption_bbox']
        return (same_lane(aa, bb) and abs(center(aa)[1]-center(bb)[1]) <= .24*min(aa['height'], bb['height'])
                and max(aa['height'], bb['height'])/min(aa['height'], bb['height']) <= 1.35)

    def joinable(a, b):
        left, right = sorted((a, b), key=lambda r: r['caption_bbox']['x'])
        aa, bb = left['caption_bbox'], right['caption_bbox']
        gap = bb['x']-aa['x']-aa['width']
        merged = union_bbox(aa, bb)
        return (aligned(a, b) and -.8*min(aa['height'], bb['height']) <= gap <= .8*h
                and abs(center(merged)[0]-cx) <= .025*width
                and abs(center(aa)[0]-cx) > .025*width
                and abs(center(bb)[0]-cx) > .025*width)

    def different_turn_in_gap(previous, row):
        return any(s['start'] >= previous['end']-2/fps-1e-6
                   and s['start'] < row['start'] and s['end'] > previous['end']+1e-6
                   and caption_key(s['original']) != caption_key(row['original'])
                   and abs(center(s['caption_bbox'])[0]-center(row['caption_bbox'])[0]) < .3*h
                   and aligned(s, row) for s in rows)

    # Same caption fragments may be interleaved with another OCR row. A gap
    # above two frames is bridged only when a companion spans that gap.
    merged = []
    for row in sorted(rows, key=lambda r: (r['start'], r['end'])):
        match = next((p for p in reversed(merged)
            if caption_key(p['original']) == caption_key(row['original'])
            and aligned(p, row) and abs(center(p['caption_bbox'])[0]-center(row['caption_bbox'])[0]) < .5*h
            and row['start']-p['end'] <= max(2/fps, .2)+1e-6
            and not different_turn_in_gap(p, row)
            and (row['start']-p['end'] <= 2/fps+1e-6 or any(
                s['start'] <= p['end'] and s['end'] >= row['start'] and joinable(s, row) for s in rows))), None)
        if match is None:
            merged.append(row)
        else:
            repairs.append({'reason': 'interleaved_same_caption',
                            'ocr_segment_ids': match['ocr_segment_ids']+row['ocr_segment_ids']})
            match['original'] = max((match['original'], row['original']), key=len)
            merge_caption_rows(match, row)
    rows = merged

    # Reject only contained redundant glyph detections, not two whole utterances.
    kept = []
    for row in rows:
        b = row['caption_bbox']
        duplicate = None
        for parent in rows:
            pb = parent['caption_bbox']
            if parent is row or len(caption_key(parent['original'])) < 4:
                continue
            contained = (b['x'] >= pb['x']-.1*h and b['x']+b['width'] <= pb['x']+pb['width']+.1*h)
            if (contained and b['width'] < .45*pb['width'] and aligned(row, parent)
                    and len(caption_key(row['original'])) <= 3
                    and row['start'] >= parent['start']-1e-6
                    and row['end'] <= parent['end']+1e-6
                    and overlap(row, parent) >= .8*(row['end']-row['start'])):
                duplicate = parent
                break
        if duplicate:
            audit(row, 'contained_glyph_duplicate_review')
        else:
            kept.append(row)
    rows = kept

    # Pair only when both intervals describe the same exposure. Similar Y
    # alone is insufficient: a centered subtitle beside a shop sign is not joined.
    changed = True
    while changed:
        changed = False
        for i, a in enumerate(rows):
            matches = [(j, b) for j, b in enumerate(rows) if j != i
                       and abs(a['start']-b['start']) <= .2 and abs(a['end']-b['end']) <= .2
                       and overlap(a, b) >= .70*max(a['end']-a['start'], b['end']-b['start'])
                       and joinable(a, b)]
            if len(matches) != 1:
                continue
            j, b = matches[0]
            left, right = sorted((a, b), key=lambda r: r['caption_bbox']['x'])
            row = copy.deepcopy(left)
            merge_caption_rows(row, right)
            row['original'] = left['original']+' '+right['original']
            # A split detector can read the boundary glyph twice. Only use an
            # observed full caption, never guess a replacement from similarity.
            lk, rk = caption_key(left['original']), caption_key(right['original'])
            boundary_overlap = (right['caption_bbox']['x'] <
                                left['caption_bbox']['x']+left['caption_bbox']['width'])
            variants = {lk+rk}
            if boundary_overlap and len(lk) > 2 and len(rk) > 2:
                variants.update((lk+rk[1:], lk[:-1]+rk))
            witnesses = [w for w in anchors
                if caption_key(w['original']) in variants
                and max(w['start'], row['start']) <= min(w['end'], row['end'])+2/fps+1e-6
                and aligned(w, row)
                and abs(w['caption_bbox']['x']-row['caption_bbox']['x']) <= .35*h
                and abs(w['caption_bbox']['width']-row['caption_bbox']['width']) <= .5*h]
            if witnesses and len({caption_key(w['original']) for w in witnesses}) == 1:
                witness = max(witnesses, key=lambda w: w['end']-w['start'])
                row['original'] = witness['original']
            repairs.append({'reason': 'synchronized_centered_caption_parts',
                            'ocr_segment_ids': list(row['ocr_segment_ids'])})
            rows = [r for k, r in enumerate(rows) if k not in (i, j)]+[row]
            changed = True
            break

    kept = []
    for row in rows:
        box = row['caption_bbox']
        # Compare Y/size against nearby reliable full subtitles to accommodate
        # a changed subtitle baseline later in a long film.
        nearby = sorted(anchors, key=lambda a: abs(a['start']-row['start']))[:9]
        near_h = statistics.median(a['caption_bbox']['height'] for a in nearby)
        near_y = statistics.median(center(a['caption_bbox'])[1] for a in nearby)
        offcenter = abs(center(box)[0]-cx) > .09*width
        wrong_size = box['height'] < .65*near_h
        wrong_y = abs(center(box)[1]-near_y) > .6*near_h
        if offcenter or wrong_size or wrong_y:
            audit(row, 'outside_centered_caption_geometry_review')
        else:
            kept.append(row)
    rows = sorted(kept, key=lambda r: (r['start'], r['end']))
    # A brief contradictory read fully inside a stable exposure is not a new
    # spoken turn. Preserve the disagreement for human wording review.
    absorbed = set()
    for i, row in enumerate(rows):
        if row['end']-row['start'] > 2/fps+1e-6:
            continue
        parents = [(j, p) for j, p in enumerate(rows) if j != i
            and p['start'] <= row['start'] and p['end'] >= row['end']
            and p['end']-p['start'] >= 10*(row['end']-row['start'])
            and aligned(p, row)
            and abs(p['caption_bbox']['x']-row['caption_bbox']['x']) <= .15*h
            and abs(p['caption_bbox']['width']-row['caption_bbox']['width']) <= .15*h]
        if len(parents) == 1:
            _, parent = parents[0]
            parent['source_review'] = {'status': 'needs_review',
                'reason': 'Conflicting OCR reads inside one exposure; verify source image.',
                'alternatives': list(dict.fromkeys(parent['ocr_raw_texts']+row['ocr_raw_texts']))}
            repairs.append({'reason': 'contained_conflicting_read_review',
                            'ocr_segment_ids': parent['ocr_segment_ids']+row['ocr_segment_ids']})
            merge_caption_rows(parent, row)
            absorbed.add(i)
    rows = [r for i, r in enumerate(rows) if i not in absorbed]
    for prev, row in zip(rows, rows[1:]):
        seconds = prev['end']-row['start']
        if (0 < seconds <= 2/fps+1e-6 and prev['start'] < row['start'] < prev['end'] < row['end']
                and abs(center(prev['caption_bbox'])[0]-center(row['caption_bbox'])[0]) < .025*width):
            repairs.append({'reason': 'two_frame_caption_transition', 'old_end': prev['end'],
                            'new_end': row['start'], 'ocr_segment_ids': prev['ocr_segment_ids']+row['ocr_segment_ids']})
            prev['end'] = prev['caption_end'] = row['start']
    return rows, excluded, repairs, model
