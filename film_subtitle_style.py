"""Opt-in visual subtitle gate. Does not run OCR or modify raw OCR evidence."""
import argparse
import copy
from fractions import Fraction
import html
import os
from pathlib import Path
import shutil
import statistics

import filmdub as f

VERSION = 2
APPEARANCE_VERSION = 1
LEGACY_APPEARANCE_CODE = 'b78f7a37d457ea3af32b1e0fc6bc7b03efe18c39665e5cec434dd6ad16929198'


def lane_evidence(args, source):
    mode = getattr(args, 'subtitle_language_filter', 'off')
    if mode == 'off':
        return None
    path = getattr(args, 'subtitle_lane_confirmation', None)
    if mode != 'confirmed-lane' or not path:
        raise ValueError('Confirm the Chinese lane before using confirmed-lane filtering.')
    from film_confirmed_lane import context
    return context(path, source)


def report_signature(raw, source, roi, evidence=None):
    value = {'raw': raw, 'source': source, 'roi': roi, 'version': VERSION,
             'code': f.file_hash(Path(__file__))}
    if evidence:
        value['confirmed_lane'] = evidence
    return f.digest(value)


def classify(items, width):
    anchors = [r for r in items if r['visual'] == 'white-outline'
               and r['confidence'] == 'high' and len(r['text'].strip()) >= 4
               and r['seconds'] >= .3 and abs(r['cx'] - width/2) <= .06*width]
    model = None
    if len(anchors) >= 3:
        model = {k: statistics.median(r[k] for r in anchors) for k in ('cx', 'cy', 'height')}
        model['anchors'] = len(anchors)
        if (statistics.median(abs(r['cy']-model['cy']) for r in anchors) > .35*model['height']
                or statistics.median(abs(r['height']-model['height']) for r in anchors) > .25*model['height']):
            model = None
    result = []
    for item in items:
        row = copy.deepcopy(item)
        geometry = bool(model and .65*model['height'] <= row['height'] <= 1.55*model['height']
                        and abs(row['cy']-model['cy']) <= .6*model['height']
                        and abs(row['cx']-model['cx']) <= .09*width)
        if row['visual'] == 'white-outline' and geometry:
            status, reason = 'subtitle', 'White outlined glyphs and learned subtitle geometry'
        elif model and row['visual'] in ('colored', 'dark-on-light') and not geometry:
            status, reason = 'screen-text', 'Both appearance and geometry differ from subtitle samples'
        else:
            status, reason = 'review', 'Insufficient or conflicting visual/geometry evidence'
        row.update(status=status, reason=reason)
        result.append(row)
    return model, result


def appearance(crop):
    import cv2
    import numpy as np
    if crop.size == 0 or min(crop.shape[:2]) < 3:
        return {'kind': 'unknown'}
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    white = ((hsv[:, :, 1] <= 65) & (hsv[:, :, 2] >= 175)).astype('uint8')
    dark = (gray <= 95).astype('uint8')
    radius = max(1, min(4, round(crop.shape[0]*.045)))
    near_dark = cv2.dilate(dark, np.ones((2*radius+1, 2*radius+1), np.uint8))
    outlined = white & near_dark
    count, labels, stats, _ = cv2.connectedComponentsWithStats(white, 8)
    valid = np.zeros_like(white)
    for i in range(1, count):
        x, y, w, h, area = stats[i]
        # A single Han glyph can occupy most of the tight OCR crop. Reject
        # surrounding white background by border contact, not glyph width.
        borders = sum((x == 0, y == 0, x+w == crop.shape[1], y+h == crop.shape[0]))
        if (.22*crop.shape[0] <= h <= crop.shape[0] and area >= 5
                and borders < 3 and area < .65*white.size):
            valid[labels == i] = 1
    ratio = float((outlined & valid).mean())
    color = float(((hsv[:, :, 1] >= 100) & (hsv[:, :, 2] >= 140)).mean())
    light = float((gray >= 150).mean())
    black = float((gray <= 115).mean())
    if ratio >= .045:
        kind = 'white-outline'
    elif color >= .09 and float(white.mean()) < .04:
        kind = 'colored'
    elif light >= .65 and black >= .025 and ratio < .015:
        kind = 'dark-on-light'
    else:
        kind = 'unknown'
    return {'kind': kind, 'outline_ratio': ratio, 'color_ratio': color,
            'light_ratio': light, 'dark_ratio': black}


def sample_frames(segment):
    a, b = segment['first_visible_frame'], segment['last_visible_frame']
    return sorted({a + round((b-a)*p) for p in (.2, .5, .8)})


def analyze(manifest, output):
    import cv2
    from film_ocr import source_bbox
    job = f.read_json(manifest)
    raw = f.read_json(job['raw_path'])
    source, roi = job['source'], job['roi']
    fps = float(Fraction(source['fps']))
    cap = cv2.VideoCapture(source['path'])
    if not cap.isOpened():
        raise ValueError('Cannot open original video for visual subtitle verification')
    items = []
    try:
        for index, seg in enumerate(raw['segments']):
            sid = f.safe_id(seg['id'])
            box = source_bbox(seg.get('text_bbox') or seg['cover_bbox'], roi)
            samples = []
            for frame in sample_frames(seg):
                cap.set(cv2.CAP_PROP_POS_FRAMES, frame)
                ok, image = cap.read()
                if not ok:
                    samples.append({'frame': frame, 'kind': 'unknown', 'error': 'decode failed'})
                    continue
                x, y = max(0, int(box['x'])), max(0, int(box['y']))
                right = min(image.shape[1], int(box['x']+box['width']+.999))
                bottom = min(image.shape[0], int(box['y']+box['height']+.999))
                crop = image[y:bottom, x:right]
                metrics = appearance(crop)
                if job.get('confirmed_lane'):
                    from film_confirmed_lane import glyph_continuation
                    metrics['other_lane_continuation'] = glyph_continuation(
                        image, box, roi, job['confirmed_lane']['lane'])
                    full = f'{sid}-{frame}-full.jpg'
                    thumb = cv2.resize(image, (960, round(image.shape[0]*960/image.shape[1])))
                    scale = 960/image.shape[1]
                    cv2.rectangle(thumb, (round(box['x']*scale), round(box['y']*scale)),
                                  (round((box['x']+box['width'])*scale), round((box['y']+box['height'])*scale)),
                                  (0, 200, 0), 1)
                    ok, encoded = cv2.imencode('.jpg', thumb)
                    if ok:
                        (output/full).write_bytes(encoded.tobytes())
                        metrics['full_preview'] = full
                preview = f'{sid}-{frame}.jpg'
                if crop.size:
                    ok, encoded = cv2.imencode('.jpg', crop)
                    if ok:
                        (output/preview).write_bytes(encoded.tobytes())
                        metrics['preview'] = preview
                samples.append({'frame': frame, **metrics})
            kinds = [s['kind'] for s in samples]
            # A fade or mixed evidence goes to review, never to automatic exclusion.
            visual = ('white-outline' if kinds.count('white-outline') >= 2 else
                      kinds[0] if len(kinds) >= 2 and len(set(kinds)) == 1 else 'unknown')
            if seg.get('tracking') == 'keyframed' or seg.get('bbox_keyframes'):
                visual = 'unknown'  # Static style matching must not guess a moving crop.
            items.append({'id': sid, 'text': seg['text'], 'samples': samples, 'visual': visual,
                          'confidence': seg.get('ocr_confidence'),
                          'seconds': (seg['last_visible_frame']-seg['first_visible_frame']+1)/fps,
                          'cx': box['x']+box['width']/2, 'cy': box['y']+box['height']/2,
                          'height': box['height'], 'segment': seg})
            if index % 25 == 0:
                f.log(f'Subtitle appearance: {index+1}/{len(raw["segments"])}')
    finally:
        cap.release()
    groups, proposals = [], []
    if job.get('confirmed_lane'):
        from film_confirmed_lane import classify as classify_lane
        model, items, groups, proposals = classify_lane(items, source['width'], fps, job['confirmed_lane'])
    else:
        model, items = classify(items, source['width'])
    report = {'type': 'filmdub-subtitle-style-v1', 'signature': job['signature'],
              'source': source, 'roi': roi, 'model': model, 'items': items,
              'confirmed_lane': job.get('confirmed_lane'), 'caption_groups': groups,
              'merge_proposals': proposals}
    report['appearance_version'] = APPEARANCE_VERSION
    write_report(output, report)


def write_report(output, report):
    items = report['items']
    f.atomic_json(output/'decisions.example.json', {'signature': report['signature'],
                  'decisions': {r['id']: 'review' for r in items if r['status'] == 'review'}})
    cards = []
    for row in items:
        images = ''.join('<img src="'+s.get('full_preview', s['preview'])+'">' for s in row['samples'] if s.get('preview'))
        cards.append('<section><h2>'+html.escape(row['id']+' | '+row['status'])+'</h2><p>'
                     +html.escape(row['text'])+'</p><p>'+html.escape(row['reason'])+'</p>'+images+'</section>')
    (output/'review.html').write_text('<!doctype html><meta charset="utf-8"><title>Subtitle style review</title>'
        '<style>body{font:16px sans-serif}section{border-top:1px solid #aaa}img{max-width:32%;margin:4px}</style>'
        '<h1>Subtitle style review</h1><p>Review uncertain items. In a copy of decisions.example.json, '
        'replace review with subtitle or screen-text. IDs refer to raw OCR, not dialogue lines.</p>'
        +''.join(cards), encoding='utf-8')
    f.atomic_json(output/'report.json', report)


def reuse_appearance(raw, manifest, output):
    """Reclassify identical cached measurements; never reuse human decisions."""
    evidence = manifest.get('confirmed_lane')
    if not evidence:
        return False
    for path in sorted(output.parent.glob('subtitle-style-*/report.json')):
        if path.parent == output:
            continue
        old = f.read_json(path)
        if old.get('source') != manifest['source'] or old.get('roi') != manifest['roi']:
            continue
        previous = old.get('confirmed_lane') or {}
        if any(previous.get(k) != evidence.get(k) for k in ('lane', 'neighbors', 'confirmation')):
            continue
        if old.get('appearance_version') != APPEARANCE_VERSION:
            expected = f.digest({'raw': raw, 'source': manifest['source'], 'roi': manifest['roi'],
                'version': VERSION, 'code': LEGACY_APPEARANCE_CODE, 'confirmed_lane': previous})
            if old.get('signature') != expected:
                continue
        if ([r.get('segment') for r in old['items']] != raw['segments']
                or len({r['id'] for r in old['items']}) != len(raw['segments'])):
            continue
        pictures = {s[k] for r in old['items'] for s in r['samples']
                    for k in ('preview', 'full_preview') if s.get(k)}
        if any(Path(n).name != n or not (path.parent/n).is_file() for n in pictures):
            continue
        from film_confirmed_lane import classify as classify_lane
        fps = float(Fraction(manifest['source']['fps']))
        model, items, groups, proposals = classify_lane(old['items'], manifest['source']['width'], fps, evidence)
        for name in pictures:
            target = output/name
            if not target.exists():
                try:
                    os.link(path.parent/name, target)
                except OSError:
                    shutil.copy2(path.parent/name, target)
        report = {'type': 'filmdub-subtitle-style-v1', 'signature': manifest['signature'],
                  'source': manifest['source'], 'roi': manifest['roi'], 'model': model,
                  'items': items, 'confirmed_lane': evidence, 'caption_groups': groups,
                  'merge_proposals': proposals, 'appearance_version': APPEARANCE_VERSION,
                  'reused_appearance_from': str(path)}
        write_report(output, report)
        f.log('Reused verified appearance samples; no Paddle or video decoding: '+str(path))
        return True
    return False


def apply_decisions(raw, report, decisions=None):
    if decisions is not None and decisions.get('signature') != report['signature']:
        raise ValueError('Subtitle decisions belong to different OCR/source/filter settings')
    choices = (decisions or {}).get('decisions', {})
    ids = {s['id'] for s in raw['segments']}
    allowed = ('subtitle', 'screen-text', 'review', 'other-subtitle') if report.get('confirmed_lane') else ('subtitle', 'screen-text', 'review')
    if set(choices)-ids or any(v not in allowed for v in choices.values()):
        raise ValueError('Invalid subtitle decision ID or value')
    if {r['id'] for r in report['items']} != ids or len(report['items']) != len(ids):
        raise ValueError('Incomplete visual subtitle report')
    kept, excluded, pending = [], [], []
    by_id = {s['id']: s for s in raw['segments']}
    for row in report['items']:
        status = choices.get(row['id'], row['status'])
        if status == 'subtitle':
            kept.append(by_id[row['id']])
        elif status in ('screen-text', 'other-subtitle'):
            excluded.append({**row, 'decision': status, 'human_override': row['id'] in choices})
        else:
            pending.append(row['id'])
    result = copy.deepcopy(raw)
    result['segments'] = copy.deepcopy(kept)
    if report.get('confirmed_lane'):
        kept_ids = {s['id'] for s in kept}
        result['_confirmed_caption_groups'] = [copy.deepcopy(g) for g in report.get('caption_groups', [])
                                               if set(g['ids']) <= kept_ids]
    return result, excluded, pending


def filter_timeline(raw, data, roi, audit, args):
    evidence = lane_evidence(args, data.get('source'))
    if getattr(args, 'subtitle_filter', 'off') == 'off' and not evidence:
        return raw, None
    from film_ocr import DEFAULT_PYTHON, run_paddle
    source = data['source']
    if f.file_hash(source['path']) != source['sha256']:
        raise ValueError('Source video changed since OCR; visual filtering stopped')
    signature = report_signature(raw, source, roi, evidence)
    output = audit/('subtitle-style-'+signature[:16])
    output.mkdir(exist_ok=True)
    if not (output/'report.json').exists():
        manifest = {'raw_path': str(audit/'paddle.timeline.json'), 'source': source,
                    'roi': roi, 'signature': signature, 'confirmed_lane': evidence}
        f.atomic_json(output/'manifest.json', manifest)
        if not reuse_appearance(raw, manifest, output):
            run_paddle([str(getattr(args, 'ocr_python', DEFAULT_PYTHON)), '-B', '-X', 'utf8',
                        str(Path(__file__).resolve()), '--manifest', str(output/'manifest.json'),
                        '--output', str(output)], getattr(args, 'cuda_path', ''))
    report = f.read_json(output/'report.json')
    if report['signature'] != signature:
        raise ValueError('Visual subtitle report is stale')
    decisions = f.read_json(args.subtitle_decisions) if getattr(args, 'subtitle_decisions', None) else None
    filtered, excluded, pending = apply_decisions(raw, report, decisions)
    f.atomic_json(output/'screen-text.json', {'source': source, 'roi': roi,
                  'segment_coordinate_space': 'roi-local',
                  'items': [r for r in excluded if r['decision'] == 'screen-text']})
    if evidence:
        f.atomic_json(output/'other-subtitles.json', {'source': source, 'roi': roi,
                      'items': [r for r in excluded if r['decision'] == 'other-subtitle']})
    (audit/'subtitle-style.html').write_text('<!doctype html><meta charset="utf-8"><a href="'
        +output.name+'/review.html">Open subtitle style review</a>', encoding='utf-8')
    f.log(f'Subtitle filter: keep={len(filtered["segments"])}; '
          f'screen text={sum(r["decision"] == "screen-text" for r in excluded)}; '
          f'other subtitle={sum(r["decision"] == "other-subtitle" for r in excluded)}; review={len(pending)}')
    f.log(f'Visual review: {output / "review.html"}')
    if pending and not getattr(args, 'review_only', False):
        raise ValueError(f'Subtitle style needs decisions for {len(pending)} item(s): {pending[:20]}. Edit a COPY of '
                         f'{output / "decisions.example.json"}, then import with --subtitle-decisions FILE. '
                         'No new job published; no OCR rerun required.')
    return filtered, {'report': str(output/'report.json'), 'signature': signature,
                      'excluded_ids': [r['id'] for r in excluded],
                      'other_subtitle_ids': [r['id'] for r in excluded if r['decision'] == 'other-subtitle'],
                      'decisions': decisions}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    analyze(args.manifest, args.output)
