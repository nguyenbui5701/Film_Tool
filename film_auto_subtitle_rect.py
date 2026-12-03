"""Opt-in sparse OCR positioning, matched against the reviewed Chinese captions."""
from collections import defaultdict
from difflib import SequenceMatcher
from fractions import Fraction
import html
import math
from pathlib import Path
import re
from statistics import median
import unicodedata

import filmdub as f

POLICY = 'caption-matched-fixed-region-v1'


def parse_rect(values):
    if values is None:
        return None
    if values in (['auto'], ['auto-per-caption']):
        return values[0]
    if len(values) != 4:
        raise ValueError('--subtitle-rect accepts auto, auto-per-caption OR X Y WIDTH HEIGHT.')
    try:
        rect = [float(v) for v in values]
    except (TypeError, ValueError) as exc:
        raise ValueError('Invalid --subtitle-rect values.') from exc
    if not all(math.isfinite(v) for v in rect):
        raise ValueError('--subtitle-rect values must be finite.')
    return rect


def chinese(text):
    return ''.join(re.findall(r'[\u3400-\u9fff]', text))


def sample_captions(data, count=32):
    fps = float(Fraction(data['source']['fps']))
    candidates = []
    for row in f.spoken_rows(data):
        if len(chinese(row.get('original', ''))) < 3:
            continue
        start, end = row.get('caption_start', row['start']), row.get('caption_end', row['end'])
        frame = round(((start+end)/2-data['source'].get('video_start', 0))*fps)
        if end > start and 0 <= frame < data['source']['frames']:
            candidates.append({'id': row['id'], 'frame': frame, 'text': row['original']})
    if len(candidates) > count:
        candidates = [candidates[round(i*(len(candidates)-1)/(count-1))] for i in range(count)]
    if len(candidates) < 3:
        raise ValueError('Auto region needs at least three captions with >=3 Chinese characters. Use a manual rectangle.')
    return candidates


def combined(rows):
    boxes = [r['bbox'] for r in rows]
    x, y = min(b['x'] for b in boxes), min(b['y'] for b in boxes)
    return {'text': ''.join(r['text'] for r in rows), 'confidence': min(r['confidence'] for r in rows),
            'bbox': {'x': x, 'y': y, 'width': max(b['x']+b['width'] for b in boxes)-x,
                     'height': max(b['y']+b['height'] for b in boxes)-y}}


def short_caption_text(text):
    # Ignore only spacing/punctuation, not Latin letters or digits mistaken for Han.
    return ''.join(c for c in text if not c.isspace() and not unicodedata.category(c).startswith('P'))


def match_samples(detections, samples, *, allow_short=False, position_fallback=False, literal_position=False,
                  allow_box_overlap=False):
    by_frame = defaultdict(list)
    for row in detections:
        b = row['bbox']
        if row['confidence'] >= .8 and b['width'] > 0 and b['height'] > 0:
            by_frame[row['frame']].append(row)
    matches, missing, ambiguous = [], [], []
    for sample in samples:
        rows = by_frame[sample['frame']]
        candidates = list(rows)
        # OCR may split a single horizontal caption into adjacent word groups.
        lanes = []
        for row in sorted(rows, key=lambda r: r['bbox']['y']):
            b = row['bbox']
            lane = next((g for g in lanes if abs((b['y']+b['height']/2)-
                (g[0]['bbox']['y']+g[0]['bbox']['height']/2)) <= .25*min(b['height'], g[0]['bbox']['height'])
                and max(b['height'], g[0]['bbox']['height'])/min(b['height'], g[0]['bbox']['height']) <= 1.35), None)
            if lane is None:
                lanes.append([row])
            else:
                lane.append(row)
        for lane in lanes:
            lane.sort(key=lambda r: r['bbox']['x'])
            for i in range(len(lane)):
                for j in range(i+2, min(len(lane), i+5)+1):
                    group = lane[i:j]
                    if all((-.35*min(a['bbox']['height'], b['bbox']['height']) if allow_box_overlap else 0)
                           <= b['bbox']['x']-a['bbox']['x']-a['bbox']['width'] <= 2*max(a['bbox']['height'], b['bbox']['height'])
                           for a, b in zip(group, group[1:])):
                        candidates.append(combined(group))
        hits = []
        target = chinese(sample['text'])
        for row in candidates:
            text = chinese(row['text'])
            if allow_short and 1 <= len(target) <= 2:
                matched = (row['confidence'] >= .95 and short_caption_text(sample['text']) == target
                           and short_caption_text(row['text']) == target)
            else:
                matched = len(text) >= 3 and SequenceMatcher(None, target, text).ratio() >= .88
            if matched:
                hits.append(row)
        literal = False
        if not hits and literal_position and target:
            expected = short_caption_text(sample['text'])
            hits = [row for row in candidates if short_caption_text(row['text']) == expected]
            literal = bool(hits)
        relaxed = False
        if not hits and position_fallback and len(target) >= 3 and short_caption_text(sample['text']) == target:
            for row in candidates:
                text = chinese(row['text'])
                if (len(text) >= 3 and row['confidence'] >= .95 and short_caption_text(row['text']) == text
                        and .8 <= len(text)/len(target) <= 1.25
                        and SequenceMatcher(None, target, text).ratio() >= .70):
                    hits.append(row)
            relaxed = bool(hits)
        # Identical text at multiple locations is not enough to identify the dialogue lane.
        unique = {tuple(round(row['bbox'][k], 1) for k in ('x', 'y', 'width', 'height')): row for row in hits}
        if len(unique) == 1:
            match = {**sample, 'observed': next(iter(unique.values()))}
            if relaxed:
                match.update(position_only_fallback=True,
                             similarity=SequenceMatcher(None, target, chinese(match['observed']['text'])).ratio())
            if literal:
                match['position_literal'] = True
            matches.append(match)
        elif unique:
            ambiguous.append(sample['id'])
        else:
            missing.append(sample['id'])
    return {'matches': matches, 'missing': missing, 'ambiguous': ambiguous, 'rect': None}


def select_region(detections, samples, source):
    report = match_samples(detections, samples)
    matches, missing, ambiguous = report['matches'], report['missing'], report['ambiguous']
    if ambiguous or len(matches) < max(3, math.ceil(len(samples)*.8)):
        report['issue'] = 'Insufficient/unambiguous Chinese caption matches. Review samples or use a manual rectangle.'
        return report
    return stable_region(report, source)


def stable_region(report, source, *, padding_height=None):
    boxes = [m['observed']['bbox'] for m in report['matches']]
    if not boxes:
        report['issue'] = 'No matching OCR observations; geometry cannot be evaluated.'
        return report
    if any(not all(math.isfinite(b[k]) for k in ('x', 'y', 'width', 'height'))
                        or b['width'] <= 0 or b['height'] <= 0
                        or b['x'] < 0 or b['y'] < 0
                        or b['x']+b['width'] > source['width']
                        or b['y']+b['height'] > source['height'] for b in boxes):
        report['issue'] = 'Invalid or clipped OCR geometry; review source frames.'
        return report
    h = median(b['height'] for b in boxes)
    cy = median(b['y']+b['height']/2 for b in boxes)
    cx = median(b['x']+b['width']/2 for b in boxes)
    if any(abs(b['y']+b['height']/2-cy) > .35*h or abs(b['x']+b['width']/2-cx) > max(12, h)
           or not .7*h <= b['height'] <= 1.35*h for b in boxes):
        report['issue'] = 'Caption position/height changes across samples. One fixed region is unsafe; use reviewed placement.'
        return report
    padding = max(4, math.ceil((h if padding_height is None else padding_height)*.2))
    left, top = max(0, math.floor(min(b['x'] for b in boxes)-padding)), max(0, math.floor(min(b['y'] for b in boxes)-padding))
    right = min(source['width'], math.ceil(max(b['x']+b['width'] for b in boxes)+padding))
    bottom = min(source['height'], math.ceil(max(b['y']+b['height'] for b in boxes)+padding))
    report['rect'] = [left, top, right-left, bottom-top]
    return report


def resolve(job):
    from film_ocr import DEFAULT_PYTHON, run_paddle
    import film_subtitle_lanes
    from film_source_proxy import ocr_source
    root, data = f.load_job(job)
    source = data['source']
    if f.file_hash(Path(source['path'])) != source['sha256']:
        raise ValueError('Source video changed; cannot reuse auto region.')
    detection_source = ocr_source(root, source)
    samples = sample_captions(data)
    spec = {'policy': POLICY, 'source': source, 'detection_source': detection_source, 'samples': samples,
            'worker_revision': f.file_hash(Path(film_subtitle_lanes.__file__)),
            'selector_revision': f.file_hash(Path(__file__))}
    signature = f.digest(spec)
    folder = root/'subtitle-rect-auto'/signature[:20]
    folder.mkdir(parents=True, exist_ok=True)
    result_path = folder/'region.json'
    if result_path.exists():
        result = f.read_json(result_path)
        if result.get('signature') != signature:
            raise ValueError('Auto region report signature mismatch.')
    else:
        manifest = folder/'manifest.json'
        f.atomic_json(manifest, {'source': detection_source, 'sampled_frames': sorted({s['frame'] for s in samples})})
        if not (folder/'report.json').exists():
            if not DEFAULT_PYTHON.is_file():
                raise ValueError('Paddle environment missing: '+str(DEFAULT_PYTHON))
            run_paddle([str(DEFAULT_PYTHON), '-B', '-X', 'utf8', str(Path(film_subtitle_lanes.__file__)),
                        'worker', '--manifest', str(manifest), '--output', str(folder)],
                       'C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA/v11.8')
        raw = f.read_json(folder/'report.json')
        if raw['source'] != detection_source or raw['sampled_frames'] != sorted({s['frame'] for s in samples}):
            raise ValueError('Auto OCR sample report does not match this request.')
        result = {'signature': signature, 'spec': spec, **select_region(raw['detections'], samples, source)}
        f.atomic_json(result_path, result)
    if result['rect'] is None:
        raise ValueError(result['issue']+' Report: '+str(result_path)+'; images: '+str(folder/'review.html'))
    rect = result['rect']
    review = folder/'region.html'
    if not review.exists():
        examples = result['matches']
        page = ['<!doctype html><meta charset="utf-8"><title>Auto subtitle region</title>',
                '<h1>Sampled region: '+html.escape(str(rect))+'</h1>',
                '<p>Sample-based placement, not a full-video guarantee. Check before export.</p>']
        for i, index in enumerate(sorted({0, len(examples)//2, len(examples)-1})):
            sample = examples[index]
            path = folder/f'region-{i}.jpg'
            x, y, w, h = rect
            f.ffmpeg('-ss', str(sample['frame']/float(Fraction(source['fps']))), '-i', detection_source['path'],
                     '-frames:v', '1', '-vf', f'drawbox=x={x}:y={y}:w={w}:h={h}:color=lime:t=3,scale=960:-2',
                     '-update', '1', path)
            page.append('<p>'+html.escape(sample['id']+' '+sample['text'])+'</p><img style="max-width:100%" src="'+path.name+'">')
        review.write_text('\n'.join(page), encoding='utf-8')
    f.log('Auto subtitle region: '+str(rect)+'; sampled preview: '+str(review))
    return rect, {'report': str(result_path), 'sha256': f.file_hash(result_path), 'signature': signature}


if __name__ == '__main__':
    raise SystemExit('Use run_build_voice_project.cmd --subtitle-rect auto')
