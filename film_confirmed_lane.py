"""Reviewed subtitle lane evidence; no OCR, language guessing, or raw-file edits."""
import copy
import math
import re
import statistics
from pathlib import Path

import filmdub as f

VERSION = 5


def temporal_anchors(report, lane):
    """Use strong observations from the approved band, not OCR of other rows."""
    by_frame = {}
    height = lane['median_text_height']
    top, bottom = lane.get('glyph_bounds', [lane['center_y']-height/2, lane['center_y']+height/2])
    for row in report.get('detections', []):
        box, text = row['bbox'], row['text']
        cy = box['y']+box['height']/2
        han_count = len(re.findall(r'[\u3400-\u9fff]', text))
        if (row['frame'] not in lane.get('observed_frames', [])
                or row.get('confidence', 0) < .9
                or han_count < 2 or (han_count < 4 and row.get('confidence', 0) < .97)
                or re.search(r'[A-Za-z\u3040-\u30ff\uac00-\ud7af]', text)
                or not .7*height <= box['height'] <= 1.35*height
                or not top <= cy <= bottom
                or abs(box['x']+box['width']/2-report['source']['width']/2) > .12*report['source']['width']):
            continue
        by_frame.setdefault(row['frame'], []).append(row)
    anchors = []
    for frame, rows in sorted(by_frame.items()):
        centers = [r['bbox']['y']+r['bbox']['height']/2 for r in rows]
        heights = [r['bbox']['height'] for r in rows]
        if max(centers)-min(centers) > .25*min(heights):
            continue  # Multiple plausible rows at one time need human review.
        anchors.append({'frame': frame, 'center_y': statistics.median(centers),
                        'median_text_height': statistics.median(heights)})
    return anchors if len(anchors) >= 3 else []


def lane_at_frame(evidence, frame, fps):
    anchors = evidence.get('temporal_anchors', [])
    if not anchors:
        return evidence['lane']
    before = next((a for a in reversed(anchors) if a['frame'] <= frame), None)
    after = next((a for a in anchors if a['frame'] >= frame), None)
    if before and after:
        h = min(before['median_text_height'], after['median_text_height'])
        if (after['frame']-before['frame'] <= 180*fps
                and abs(before['center_y']-after['center_y']) <= .25*h
                and max(before['median_text_height'], after['median_text_height']) <= 1.35*h):
            return {**evidence['lane'], 'center_y': (before['center_y']+after['center_y'])/2}
    nearest = min(anchors, key=lambda a: abs(a['frame']-frame))
    # Never interpolate across a subtitle-position change or a long unknown gap.
    radius = 12 if before and after else 30
    if abs(nearest['frame']-frame) <= radius*fps:
        return {**evidence['lane'], 'center_y': nearest['center_y']}
    # Sparse samples cannot establish the transition: retain the approved
    # band's existing gate instead of extrapolating a new row into that gap.
    return evidence['lane']


def confirmation(report, lane_id):
    lane = next((c for c in report['candidates'] if c['id'] == lane_id), None)
    if lane is None:
        raise ValueError('Choose a lane from the current subtitle-lanes report.')
    return {'type': 'filmdub-confirmed-chinese-lane-v1', 'source': report['source'],
            'report_revision': f.digest(report), 'lane_id': lane_id}


def context(path, source):
    path = Path(path).resolve()
    value = f.read_json(path)
    report = f.read_json(path.parent/'subtitle-lanes.json')
    expected = confirmation(report, value.get('lane_id'))
    if value != expected or source != report['source']:
        raise ValueError('Chinese lane confirmation is stale or belongs to another video. Confirm again.')
    lane = next(c for c in report['candidates'] if c['id'] == value['lane_id'])
    from film_temporal_roi import plan
    return {'confirmation': value, 'lane': lane,
            'neighbors': [c for c in report['candidates'] if c['id'] != lane['id']],
            'temporal_anchors': temporal_anchors(report, lane),
            'temporal_roi': plan(report, lane['id']),
            'version': VERSION, 'code': f.file_hash(Path(__file__))}


def safe_roi(report, lane_id):
    """Trim padding only, never trim the observed Chinese glyph envelope."""
    lane = next(c for c in report['candidates'] if c['id'] == lane_id)
    if report.get('detections') and report.get('source'):
        from film_temporal_roi import plan
        temporal = plan(report, lane_id)
        if len(temporal['observations']) >= 2 and temporal['windows']:
            # Across-time envelopes can overlap even when simultaneous rows do
            # not. Keep coordinates fixed; process() masks witnessed padding.
            return list(lane['roi'])
    x, y, w, h = lane['roi']
    cy, height = lane['center_y'], lane['median_text_height']
    def bounds(c):
        if c.get('glyph_bounds'):
            return c['glyph_bounds']
        # Older lane reports retain the original full-frame detections.
        matches = [d['bbox'] for d in report.get('detections', [])
                   if d.get('frame') in c.get('observed_frames', []) and d.get('confidence', 0) >= .65
                   and abs(d['bbox']['y']+d['bbox']['height']/2-c['center_y']) <= .45*c['median_text_height']
                   and .65*c['median_text_height'] <= d['bbox']['height'] <= 1.35*c['median_text_height']]
        if matches:
            return [min(b['y'] for b in matches), max(b['y']+b['height'] for b in matches)]
        return [c['center_y']-c['median_text_height']/2, c['center_y']+c['median_text_height']/2]
    selected_top, selected_bottom = bounds(lane)
    for other in report['candidates']:
        if other['id'] == lane_id:
            continue
        oy, oh = other['center_y'], other['median_text_height']
        other_top, other_bottom = bounds(other)
        edge = other_top if oy > cy else other_bottom
        core = selected_bottom if oy > cy else selected_top
        if min(selected_bottom, other_bottom) > max(selected_top, other_top):
            raise ValueError('Subtitle rows overlap. Review a manual ROI; do not crop through Chinese glyphs.')
        if oy > cy and y+h > edge:
            bottom = math.floor(edge/2)*2
            if bottom < core:
                raise ValueError('No safe lower crop boundary for the confirmed Chinese lane.')
            h = bottom-y
        elif oy < cy and y < edge:
            top = math.ceil(edge/2)*2
            if top > core:
                raise ValueError('No safe upper crop boundary for the confirmed Chinese lane.')
            h, y = y+h-top, top
    return [x, y, w, h]


def glyph_continuation(image, box, roi, lane):
    """Verify a clipped detection against outlined components in the full frame."""
    import cv2
    import numpy as np
    h = lane['median_text_height']
    x = max(0, int(box['x'])-2)
    right = min(image.shape[1], math.ceil(box['x']+box['width'])+2)
    y = max(0, int(box['y']-h))
    bottom = min(image.shape[0], math.ceil(box['y']+box['height']+h))
    crop = image[y:bottom, x:right]
    if crop.size == 0:
        return False
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    white = ((hsv[:, :, 1] <= 65) & (hsv[:, :, 2] >= 175)).astype('uint8')
    dark = cv2.dilate((gray <= 95).astype('uint8'), np.ones((5, 5), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(white, 8)
    for i in range(1, count):
        _, yy, ww, hh, area = stats[i]
        top, end = y+yy, y+yy+hh
        if (hh < .3*h or area < 10 or ww > 3*h
                or min(end, box['y']+box['height'])-max(top, box['y']) < 3):
            continue
        if float(dark[labels == i].mean()) < .12:
            continue
        center = (top+end)/2
        if (box['y']+box['height'] >= roi[1]+roi[3]-2
                and end > roi[1]+roi[3]+3 and center > lane['center_y']+.5*h):
            return True
        if box['y'] <= roi[1]+2 and top < roi[1]-3 and center < lane['center_y']-.5*h:
            return True
    return False


def corroborate_other_row(items, width, fps):
    """Require a recurring smaller lower row paired with distinct Chinese turns."""
    primaries = [r for r in items if r['status'] == 'subtitle' and r['confidence'] == 'high'
                 and r['seconds'] >= .3 and len(re.findall(r'[\u3400-\u9fff]', r['text'])) >= 4]
    pairs = []
    for row in items:
        if (row['status'] != 'review' or row['visual'] != 'white-outline'
                or abs(row['cx']-width/2) > .25*width):
            continue
        s = row['segment']
        matches = []
        for primary in primaries:
            p = primary['segment']
            overlap = min(s['last_visible_frame'], p['last_visible_frame'])-max(s['first_visible_frame'], p['first_visible_frame'])+1
            if overlap < .8*(s['last_visible_frame']-s['first_visible_frame']+1):
                continue
            gap = row['cy']-row['height']/2-primary['cy']-primary['height']/2
            if (.1*primary['height'] <= gap <= .6*primary['height']
                    and .5*primary['height'] <= row['height'] <= .8*primary['height']):
                matches.append(primary)
        if matches:
            pairs.append((row, matches))
    for row, matches in pairs:
        mid = (row['segment']['first_visible_frame']+row['segment']['last_visible_frame'])/2
        witnesses = {}
        for other, related in pairs:
            omid = (other['segment']['first_visible_frame']+other['segment']['last_visible_frame'])/2
            if (abs(mid-omid) > 60*fps or abs(row['cy']-other['cy']) > .15*row['height']
                    or max(row['height'], other['height']) > 1.25*min(row['height'], other['height'])):
                continue
            for p in related:
                key = ''.join(re.findall(r'[\u3400-\u9fff]', p['text']))
                witnesses.setdefault(key, p['id'])
        if len(witnesses) >= 3:
            row.update(status='other-subtitle',
                       reason='Recurring smaller lower subtitle row, separated from the confirmed Chinese row across multiple turns',
                       other_row_witness_ids=sorted(witnesses.values()))


def aligned_with_lane(row, *, height_slack=2):
    ref = row.get('lane_reference')
    return bool(ref and abs(row['cy']-ref['center_y']) <= .25*ref['height']
                and .65*ref['height'] <= row['height'] <= 1.35*ref['height']+height_slack)


def recognition_review_flags(row):
    """Geometry identifies a lane, not the language or correctness of its text."""
    text = row['text']
    flags = []
    if row.get('confidence') in ('low', 'medium'):
        flags.append('weak_ocr_recognition')
    if re.search(r'[\u3040-\u30ff\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]', text):
        flags.append('non_chinese_script')
    if (re.search(r'[A-Za-z\uff21-\uff3a\uff41-\uff5a]', text)
            and re.search(r'[\u3400-\u9fff]', text)
            and row['seconds'] <= .2):
        flags.append('brief_mixed_script')
    return flags


def corroborate_same_caption(items, width, fps):
    """Recover bright-background fragments from direct, adjacent style evidence."""
    anchors = [r for r in items if r['status'] == 'subtitle'
               and r['visual'] == 'white-outline' and r['confidence'] == 'high'
               and r['seconds'] >= .2
               and r['segment'].get('observation_source_counts', {}).get('ocr', 0) >= 3
               and sum(s.get('kind') == 'white-outline' and not s.get('error')
                       and not s.get('other_lane_continuation') for s in r['samples']) >= 2]
    # Freeze direct anchors: an inferred caption must never become a new donor.
    for row in items:
        bright_kinds = ('unknown', 'white-outline', 'dark-on-light') if row['visual'] == 'dark-on-light' else ('unknown', 'white-outline')
        min_light = .65 if row['visual'] == 'dark-on-light' else .25
        if (row['status'] != 'review' or row['visual'] not in ('unknown', 'dark-on-light')
                or recognition_review_flags(row)
                or row['confidence'] != 'high' or not aligned_with_lane(row)
                or abs(row['cx']-width/2) > .09*width
                or len(re.findall(r'[\u3400-\u9fff]', row['text'])) < 2
                or row['segment'].get('observation_source_counts', {}).get('ocr', 0) < 2
                or any(s.get('other_lane_continuation') for s in row['samples'])
                or sum(not s.get('error') and s.get('kind') in bright_kinds
                       and s.get('light_ratio', 0) >= min_light for s in row['samples']) < 2):
            continue
        witnesses = []
        for anchor in anchors:
            if re.sub(r'\s+', '', anchor['text']) != re.sub(r'\s+', '', row['text']):
                continue
            a, b = sorted((row['segment'], anchor['segment']), key=lambda s: s['first_visible_frame'])
            gap = b['first_visible_frame']-a['last_visible_frame']-1
            h = min(row['height'], anchor['height'])
            boxes = [r['segment']['text_bbox'] for r in (row, anchor)]
            if (not 0 <= gap <= min(2, .1*fps) or h <= 0
                    or abs(row['cy']-anchor['cy']) > .2*h
                    or abs(row['cx']-anchor['cx']) > .2*h
                    or max(row['height'], anchor['height']) > 1.2*h
                    or min(b['width'] for b in boxes) <= 0
                    or max(b['width'] for b in boxes) > 1.2*min(b['width'] for b in boxes)):
                continue
            witnesses.append(anchor['id'])
        if witnesses:
            row.update(status='subtitle', style_witness_ids=sorted(witnesses),
                       reason='Bright-background caption corroborated by adjacent identical text and direct outlined glyphs')


def classify(items, width, fps, evidence):
    lane = evidence['lane']
    cy, h = lane['center_y'], lane['median_text_height']
    result = copy.deepcopy(items)
    eligible = []
    for r in result:
        r.pop('lane_reference', None)
        r.pop('other_row_witness_ids', None)
        r.pop('style_witness_ids', None)
        r.pop('recognition_review_flags', None)
        recognition_flags = recognition_review_flags(r)
        if recognition_flags:
            r['recognition_review_flags'] = recognition_flags
        seg = r['segment']
        conflicts = evidence.get('temporal_roi', {}).get('review_intervals', [])
        if any(seg['first_visible_frame'] <= c['last_frame'] and seg['last_visible_frame'] >= c['first_frame']
               for c in conflicts):
            r.update(status='review', reason='Chinese/neighbor row boundary is ambiguous in simultaneous source evidence')
            continue
        positions = [lane_at_frame(evidence, frame, fps) for frame in
                     (seg['first_visible_frame'], seg['last_visible_frame'])]
        if any(p is None for p in positions) or abs(positions[0]['center_y']-positions[1]['center_y']) > .25*min(p['median_text_height'] for p in positions):
            r.update(status='review', reason='Subtitle position changes or lacks nearby confirmed samples; review source')
            continue
        cy = sum(p['center_y'] for p in positions)/2
        h = sum(p['median_text_height'] for p in positions)/2
        r['lane_reference'] = {'center_y': cy, 'height': h}
        aligned = aligned_with_lane(r)
        continuation = sum(bool(s.get('other_lane_continuation')) for s in r['samples']) >= 2
        near_other = any(abs(r['cy']-c['center_y']) <= .3*c['median_text_height']
                         and abs(r['cy']-cy) > .6*h for c in evidence['neighbors'])
        if continuation or near_other:
            aligned = aligned_with_lane(r, height_slack=0)
        status, reason = 'review', 'Lane/appearance uncertain; check the full source image'
        if r['visual'] == 'white-outline' and not aligned and evidence['neighbors'] and (continuation or near_other):
            status, reason = 'other-subtitle', 'Other subtitle row confirmed by full-frame geometry/continuation'
        elif r['visual'] in ('colored', 'dark-on-light') and not aligned:
            status, reason = 'screen-text', 'Scene text differs from the confirmed subtitle row and style'
        elif r['visual'] == 'white-outline' and aligned:
            if recognition_flags:
                reason = 'Subtitle-like appearance, but OCR wording needs review: '+', '.join(recognition_flags)
            else:
                eligible.append(r)
            if not recognition_flags and abs(r['cx']-width/2) <= .09*width:
                status, reason = 'subtitle', 'Confirmed Chinese row, outlined glyphs and centered caption'
        r.update(status=status, reason=reason)

    if evidence.get('temporal_anchors'):
        corroborate_other_row(result, width, fps)
    corroborate_same_caption(result, width, fps)

    def compatible(a, b):
        sa, sb = a['segment'], b['segment']
        ba, bb = sa['text_bbox'], sb['text_bbox']
        left, right = sorted((ba, bb), key=lambda q: q['x'])
        return (abs(sa['first_visible_frame']-sb['first_visible_frame']) <= 2
                and abs(sa['last_visible_frame']-sb['last_visible_frame']) <= 2
                and min(sa['last_visible_frame'], sb['last_visible_frame']) >= max(sa['first_visible_frame'], sb['first_visible_frame'])
                and abs(a['cy']-b['cy']) <= .25*min(a['height'], b['height'])
                and max(a['height'], b['height'])/min(a['height'], b['height']) <= 1.35
                and 0 <= right['x']-left['x']-left['width'] <= 2*max(a['height'], b['height']))

    # Components avoid greedy pair merges (three-part captions need a group).
    remaining = {r['id']: r for r in eligible}
    groups, proposals = [], []
    while remaining:
        _, first = remaining.popitem()
        group, todo = [first], [first]
        while todo:
            a = todo.pop()
            for sid, b in list(remaining.items()):
                if compatible(a, b):
                    group.append(b); todo.append(b); del remaining[sid]
        if len(group) < 2:
            continue
        group.sort(key=lambda r: r['segment']['text_bbox']['x'])
        segs = [r['segment'] for r in group]
        left = min(s['text_bbox']['x'] for s in segs)
        right = max(s['text_bbox']['x']+s['text_bbox']['width'] for s in segs)
        coherent = (all(compatible(a, b) for a, b in zip(group, group[1:]))
                    and max(s['first_visible_frame'] for s in segs)-min(s['first_visible_frame'] for s in segs) <= 2
                    and max(s['last_visible_frame'] for s in segs)-min(s['last_visible_frame'] for s in segs) <= 2
                    and max(r['cy'] for r in group)-min(r['cy'] for r in group) <= .25*min(r['height'] for r in group)
                    and max(r['height'] for r in group)/min(r['height'] for r in group) <= 1.35
                    and abs((left+right)/2-width/2) <= .09*width)
        entry = {'ids': [r['id'] for r in group], 'text': ' '.join(r['text'].strip() for r in group),
                 'start': min(s['first_visible_frame'] for s in segs)/fps,
                 'end': (max(s['last_visible_frame'] for s in segs)+1)/fps}
        if coherent:
            groups.append(entry)
            for r in group:
                r.update(status='subtitle', reason='Synchronized Chinese caption group: '+entry['text'])
        else:
            proposals.append(entry)
    used = {sid for g in groups+proposals for sid in g['ids']}
    # Timing disagreement is a review proposal, never permission to extend a turn.
    for i, a in enumerate(eligible):
        for b in eligible[i+1:]:
            if a['id'] in used or b['id'] in used:
                continue
            sa, sb = a['segment'], b['segment']
            common = min(sa['last_visible_frame'], sb['last_visible_frame'])-max(sa['first_visible_frame'], sb['first_visible_frame'])+1
            longest = max(sa['last_visible_frame']-sa['first_visible_frame']+1,
                          sb['last_visible_frame']-sb['first_visible_frame']+1)
            probe = copy.deepcopy(b)
            probe['segment'].update(first_visible_frame=sa['first_visible_frame'], last_visible_frame=sa['last_visible_frame'])
            if common/longest < .8 or not compatible(a, probe):
                continue
            pair = sorted((a, b), key=lambda r: r['segment']['text_bbox']['x'])
            proposals.append({'ids':[r['id'] for r in pair], 'text':' '.join(r['text'].strip() for r in pair),
                              'start':min(sa['first_visible_frame'], sb['first_visible_frame'])/fps,
                              'end':(max(sa['last_visible_frame'], sb['last_visible_frame'])+1)/fps,
                              'reason':'Caption parts have different timing; review before merging'})
            used.update((a['id'], b['id']))
    return {'cy': lane['center_y'], 'height': lane['median_text_height'], 'lane_id': lane['id'],
            'temporal_anchors': evidence.get('temporal_anchors', [])}, result, groups, proposals


def merge_rows(rows, groups):
    from film_ocr import merge_caption_rows
    rows = copy.deepcopy(rows)
    repairs = []
    for group in groups:
        parts = [r for r in rows if r['ocr_segment_ids'] in [[sid] for sid in group['ids']]]
        if len(parts) != len(group['ids']):
            continue
        parts.sort(key=lambda r: group['ids'].index(r['ocr_segment_ids'][0]))
        row = copy.deepcopy(parts[0])
        for part in parts[1:]:
            merge_caption_rows(row, part)
        row['original'] = ' '.join(p['original'] for p in parts)
        rows = [r for r in rows if r not in parts]+[row]
        repairs.append({'reason': 'confirmed_lane_caption_group', 'ocr_segment_ids': group['ids'],
                        'text': row['original']})
    return rows, repairs
