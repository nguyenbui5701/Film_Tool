"""Opt-in sampled Chinese-caption regions, independent for every subtitle ID."""
from fractions import Fraction
from collections import Counter
from difflib import SequenceMatcher
import html
import math
from pathlib import Path
from statistics import median

import filmdub as f
from film_auto_subtitle_rect import chinese, combined, match_samples, short_caption_text, stable_region
from film_source_proxy import cfr_proxy, ocr_source

POLICY = 'caption-specific-regions-v7'


def position_text(text):
    # Decorative pictographs are not recognized by Paddle. Keep letters, digits
    # and operators: dropping those could select a different short caption.
    stripped = ''.join(c for c in text if not 0x1F000 <= ord(c) <= 0x1FAFF)
    if stripped != text:
        stripped = stripped.replace('\ufe0f', '').replace('\u200d', '')
    return stripped


def stacked_candidates(detections, samples):
    """Join adjacent rows only when the complete observed block matches this cue."""
    output = list(detections)
    expected = [short_caption_text(line) for line in samples[0]['text'].splitlines() if line.strip()]
    target = ''.join(expected)
    if len(chinese(target)) < 3:
        return output
    for frame in {s['frame'] for s in samples}:
        rows = [r for r in detections if r['frame'] == frame and r.get('confidence', 0) >= .8
                and all(math.isfinite(r['bbox'][k]) for k in ('x', 'y', 'width', 'height'))
                and min(r['bbox']['width'], r['bbox']['height']) > 0]
        rows.sort(key=lambda r: (r['bbox']['y'], r['bbox']['x']))
        pending = [[i] for i in range(len(rows))]
        visited = 0
        while pending and visited < 512:
            path = pending.pop(); visited += 1
            group = [rows[i] for i in path]
            text = ''.join(short_caption_text(r['text']) for r in group)
            explicit = len(expected) > 1
            heights = [r['bbox']['height'] for r in group]
            mixed_sizes = max(heights)/min(heights) > 1.4
            if (len(group) >= 2 and (not explicit or len(group) == len(expected))
                    and SequenceMatcher(None, target, text).ratio() >= .95
                    and (not mixed_sizes or text == target)
                    and (not explicit or all(SequenceMatcher(None, want, short_caption_text(row['text'])).ratio() >= .8
                                             for want, row in zip(expected, group)))):
                output.append({**combined(group), 'frame': frame, 'components': group,
                               'position_multiline': True})
            if len(group) >= (len(expected) if explicit else 10) or len(text) > len(target)*1.1:
                continue
            a = group[-1]['bbox']; first = group[0]['bbox']
            for j in range(path[-1]+1, len(rows)):
                b = rows[j]['bbox']; h = min(a['height'], b['height'], first['height'])
                # Bound vertical spacing and common column alignment; never join
                # distant labels or combine observations from different frames.
                aligned = min(abs(b['x']-first['x']),
                              abs(b['x']+b['width']/2-first['x']-first['width']/2),
                              abs(b['x']+b['width']-first['x']-first['width'])) <= .65*h
                if (b['y']-a['y'] >= .5*h and -.25*h <= b['y']-a['y']-a['height'] <= 1.25*h
                        and max(a['height'], b['height'], first['height']) <= (1.4 if explicit else 1.8)*h and aligned):
                    pending.append([*path, j])
    return output


def frame_bounds(row, source):
    fps = float(Fraction(source['fps']))
    start, end = row.get('caption_start', row['start']), row.get('caption_end', row['end'])
    if not 0 <= start < end <= source['duration']:
        raise ValueError(row['id']+': invalid source caption interval.')
    first = max(0, math.ceil((start-source.get('video_start', 0))*fps))
    last = min(source['frames']-1, math.ceil((end-source.get('video_start', 0))*fps)-1)
    if first > last:
        raise ValueError(row['id']+': no source frame in caption interval.')
    return first, last


def samples_for(data, ids):
    rows = {row['id']: row for row in data['lines']}
    if not ids or len(ids) != len(set(ids)) or not set(ids) <= set(rows):
        raise ValueError('Per-caption regions require distinct current subtitle IDs.')
    source = data['source']
    fps = float(Fraction(source['fps']))
    samples = []
    for key in ids:
        row = rows[key]
        start, end = row.get('caption_start', row['start']), row.get('caption_end', row['end'])
        first, last = frame_bounds(row, source)
        frames = sorted({min(last, max(first, round((start+(end-start)*fraction-source.get('video_start', 0))*fps)))
                         for fraction in (.2, .5, .8)})
        for frame in frames:
            samples.append({'id': key, 'frame': frame, 'text': row.get('original', '')})
    return samples


def recovery_samples(data, samples, initial):
    """Confirm short-lived captions near their sole match, never borrow another cue."""
    rows = {r['id']: r for r in data['lines']}
    extra = []
    for key in initial['issues']:
        evidence = initial['evidence'][key]
        hits = {m['frame'] for m in evidence['matches']}
        if evidence['ambiguous'] or len(hits) != 1 or not chinese(rows[key].get('original', '')):
            continue
        first, last = frame_bounds(rows[key], data['source'])
        seen = {s['frame'] for s in samples if s['id'] == key}
        anchor = next(iter(hits))
        for frame in sorted({anchor+offset for offset in (-4, -2, 2, 4)}):
            if first <= frame <= last and frame not in seen:
                extra.append({'id': key, 'frame': frame, 'text': rows[key]['original']})
    return extra


def select_captions(detections, samples, source):
    regions, issues, evidence = {}, {}, {}
    for key in dict.fromkeys(s['id'] for s in samples):
        selected = [s for s in samples if s['id'] == key]
        positioned = [{**s, 'text': position_text(s['text'])} for s in selected]
        candidates = stacked_candidates(detections, positioned)
        # A complete observed block and its own long first row can both exceed
        # the fuzzy threshold. They are one caption, not competing locations.
        target = short_caption_text(positioned[0]['text'])
        parts = [part for row in candidates if row.get('position_multiline')
                 and short_caption_text(row['text']) == target
                 for part in row['components']]
        candidates = [row for row in candidates if row not in parts]
        report = match_samples(candidates, positioned, allow_short=True, literal_position=True, allow_box_overlap=True)
        if not report['ambiguous'] and len({m['frame'] for m in report['matches']}) < 2:
            report = match_samples(candidates, positioned, allow_short=True, position_fallback=True,
                                   literal_position=True, allow_box_overlap=True)
        for match in report['matches']:
            if match['text'] != selected[0]['text']:
                match.update(text=selected[0]['text'], position_emoji_ignored=True)
        relaxed = [m for m in report['matches'] if m.get('position_only_fallback')]
        counts = Counter(text for text, frame in {
            (chinese(m['observed']['text']), m['frame']) for m in report['matches']})
        report['sampled_frames'] = sorted({s['frame'] for s in selected})
        report['matched_frames'] = sorted({m['frame'] for m in report['matches']})
        evidence[key] = report
        if len(chinese(selected[0]['text'])) < 1:
            report['issue'] = 'Source text contains no Chinese characters; review a manual region.'
        elif report['ambiguous']:
            report['issue'] = 'Matching Chinese text at multiple positions; review the source frames.'
        elif len({m['frame'] for m in report['matches']}) < 2:
            report['issue'] = 'Fewer than two matching frames; check caption timing/text or missing OCR.'
        elif (any(m.get('position_literal') and m['observed']['confidence'] < .95 for m in report['matches'])
              and len(report['matched_frames']) < 3):
            report['issue'] = 'Moderate-confidence literal text needs three distinct frames; review position.'
        elif any(counts[chinese(m['observed']['text'])] < 2 for m in relaxed):
            report['issue'] = 'Position-only text variant lacks agreement across two distinct frames; review samples.'
        else:
            heights = [r['bbox']['height'] for m in report['matches']
                       for r in m['observed'].get('components', [m['observed']])]
            stable_region(report, source, padding_height=median(heights))
        if report.get('rect') is None:
            issues[key] = report['issue']
        else:
            regions[key] = report['rect']
    return {'rects': regions, 'issues': issues, 'evidence': evidence, 'complete': not issues}


def cached_frames(root, source, worker_revision, detection_source=None):
    # Reuse only raw source-frame OCR from compatible workers, never inferred rectangles.
    available = {}
    paths = list((root/'subtitle-rect-auto').glob('*/region.json'))
    paths += list((root/'subtitle-regions').glob('*/regions.json'))
    for path in paths:
        receipt = f.read_json(path)
        spec = receipt.get('spec', {})
        if spec.get('source') != source or spec.get('worker_revision') != worker_revision:
            continue
        if spec.get('detection_source', source) != (detection_source or source):
            continue
        raw_path = path.parent/('report.json' if path.name == 'region.json' else 'ocr.json')
        if not raw_path.is_file():
            continue
        raw = f.read_json(raw_path)
        if raw.get('source') != source:
            continue
        by_frame = {frame: [] for frame in raw['sampled_frames']}
        for detection in raw['detections']:
            if detection['frame'] in by_frame:
                by_frame[detection['frame']].append(detection)
        available.update(by_frame)
    return available


def ensure_frames(folder, source, frames, available):
    from film_ocr import DEFAULT_PYTHON, run_paddle
    import film_subtitle_lanes
    missing = sorted(set(frames)-available.keys())
    if not missing:
        return
    manifest = {'source': source, 'sampled_frames': missing}
    probe_folder = folder/f.digest(manifest)[:20]
    probe_folder.mkdir(parents=True, exist_ok=True)
    raw_path = probe_folder/'report.json'
    if not raw_path.exists():
        if not DEFAULT_PYTHON.is_file():
            raise ValueError('Paddle environment missing: '+str(DEFAULT_PYTHON))
        f.atomic_json(probe_folder/'manifest.json', manifest)
        run_paddle([str(DEFAULT_PYTHON), '-B', '-X', 'utf8', str(Path(film_subtitle_lanes.__file__)),
                    'worker', '--manifest', str(probe_folder/'manifest.json'), '--output', str(probe_folder)],
                   'C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA/v11.8')
    raw = f.read_json(raw_path)
    if raw.get('source') != source or raw.get('sampled_frames') != missing:
        raise ValueError('Per-caption OCR probe does not match the request.')
    available.update({frame: [] for frame in missing})
    for detection in raw['detections']:
        if detection['frame'] in missing:
            available[detection['frame']].append(detection)


def write_review(folder, result, source):
    proxy_source = source
    try:
        root = folder.parents[1] if len(folder.parents) > 1 else folder.parent
        proxy = cfr_proxy(root, source)
        proxy_source = {**source, 'path': str(proxy)}
    except ValueError:
        proxy_source = source
    page = ['<!doctype html><meta charset="utf-8"><title>Caption regions</title>',
            '<style>body{font:16px system-ui;max-width:1100px;margin:auto;padding:20px}'
            'img{max-width:100%}section{border-top:1px solid #ccc;padding:12px 0}</style>',
            '<h1>Caption regions</h1><p>Sampled evidence, not continuous motion tracking.</p>']
    for index, (key, evidence) in enumerate(result['evidence'].items()):
        rect = result['rects'].get(key)
        matches = evidence['matches']
        sample = matches[len(matches)//2] if matches else next(s for s in result['spec']['samples'] if s['id'] == key)
        path = folder/f'caption-{index:04}.jpg'
        if not path.exists():
            vf = 'scale=960:-2'
            if rect:
                x, y, w, h = rect
                vf = f'drawbox=x={x}:y={y}:w={w}:h={h}:color=lime:t=3,'+vf
            f.ffmpeg('-ss', str(sample['frame']/float(Fraction(source['fps']))), '-i', proxy_source['path'],
                     '-frames:v', '1', '-vf', vf, '-update', '1', path)
        warning = result.get('warnings', {}).get(key, '')
        status = f"Matched frames: {evidence.get('matched_frames', [])}; sampled: {evidence.get('sampled_frames', [])}"
        variants = sorted({m['observed']['text'] or '[detection only]' for m in matches
                           if m.get('position_only_fallback') or m.get('position_only_geometry') or m.get('position_literal')})
        if variants:
            status += '; position-only OCR text: '+', '.join(variants)
        blocks = [len(m['observed']['components']) for m in matches if m['observed'].get('position_multiline')]
        if blocks:
            status += '; stacked OCR rows: '+str(max(blocks))
        page.append('<section><h2>'+html.escape(key)+'</h2><p>'+html.escape(sample['text'])+'</p><p>'+
                    html.escape(str(rect) if rect else result['issues'][key])+'</p><p>'+html.escape(status)+
                    '</p><p>'+html.escape(warning)+'</p><img src="'+path.name+'"></section>')
    (folder/'review.html').write_text('\n'.join(page), encoding='utf-8')


def resolve(job, ids):
    import film_subtitle_lanes
    import film_caption_geometry as geo
    root, data = f.load_job(job)
    source = data['source']
    if f.file_hash(Path(source['path'])) != source['sha256']:
        raise ValueError('Source video changed; cannot reuse caption regions.')
    detection_source = ocr_source(root, source)
    samples = samples_for(data, ids)
    spec = {'policy': POLICY, 'source': source, 'detection_source': detection_source, 'samples': samples,
            'caption_bounds': {r['id']: list(frame_bounds(r, source)) for r in data['lines'] if r['id'] in ids},
            'worker_revision': f.file_hash(Path(film_subtitle_lanes.__file__)),
            'selector_revision': f.file_hash(Path(__file__)),
            'matcher_revision': f.file_hash(Path(__file__).with_name('film_auto_subtitle_rect.py'))}
    spec['geometry_revision'] = f.file_hash(Path(geo.__file__))
    spec['caption_kinds'] = {r['id']: r.get('kind', 'speech') for r in data['lines'] if r['id'] in ids}
    spec['manual_regions'] = {r['id']: [r['caption_bbox'][k] for k in ('x', 'y', 'width', 'height')]
                              for r in data['lines'] if r['id'] in ids and r.get('caption_bbox')}
    signature = f.digest(spec)
    folder = root/'subtitle-regions'/signature[:20]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/'regions.json'
    if path.exists():
        result = f.read_json(path)
        if result.get('signature') != signature or result.get('spec') != spec:
            raise ValueError('Per-caption region report signature mismatch.')
    else:
        frames = sorted({s['frame'] for s in samples})
        available = cached_frames(root, source, spec['worker_revision'], detection_source)
        missing = [frame for frame in frames if frame not in available]
        f.log(f'Caption regions: {len(ids)} captions, {len(frames)-len(missing)} cached frames, {len(missing)} new probe frames.')
        ensure_frames(folder/'probe', detection_source, frames, available)
        detections = [d for frame in frames for d in available[frame]]
        initial, _ = geo.apply_geometry(detections, samples, data, select_captions(detections, samples, source))
        extra = recovery_samples(data, samples, initial)
        if extra:
            needed = {s['frame'] for s in extra}
            f.log(f'Caption recovery: {len({s["id"] for s in extra})} captions, '
                  f'{len(needed-available.keys())} new nearby frames; original timing unchanged.')
            ensure_frames(folder/'recovery-probe', detection_source, needed, available)
            frames = sorted(set(frames) | needed)
            detections = [d for frame in frames for d in available[frame]]
        f.atomic_json(folder/'ocr.json', {'source': source, 'sampled_frames': frames, 'detections': detections})
        all_samples = [*samples, *extra]
        strict = select_captions(detections, all_samples, source)
        positioned, lanes = geo.apply_geometry(detections, all_samples, data, strict)
        # Reviewed manual rectangles do not need any model retry.
        retry_input = {**positioned, 'issues': {k: v for k, v in positioned['issues'].items()
                                              if k not in spec['manual_regions']}}
        positioned, attempts = geo.retry_positions(root, detections, all_samples,
            {**data, 'source': detection_source}, strict, retry_input, lanes)
        result = {'spec': spec, 'signature': signature, 'recovery_samples': extra,
                  'scale_retries': attempts, 'detection_tasks': [t for a in attempts for t in a['tasks']], **positioned}
        rows = {row['id']: row for row in data['lines']}
        for key, box in spec['manual_regions'].items():
            x, y, w, h = box
            if (not all(type(v) in (int, float) and math.isfinite(v) for v in box)
                    or x < 0 or y < 0 or w <= 0 or h <= 0
                    or x+w > source['width'] or y+h > source['height']):
                raise ValueError(key+': manually reviewed caption region is outside the source frame.')
            result['rects'][key] = box
            result['issues'].pop(key, None)
            evidence = result['evidence'].setdefault(key, {})
            evidence['rect'] = box
            evidence['position_method'] = 'manual-review'
            evidence['issue'] = 'Human-reviewed region; source text and timing unchanged.'
        result['complete'] = not result['issues']
        result['warnings'] = {key: ('Position confirmed near a short-lived caption; other samples did not match. '
                             'Original subtitle/mask timing retained. Check visibility and end timing in CapCut.')
                             for key in initial['issues'] if key in result['rects']}
        for key in result['rects']:
            evidence = result['evidence'][key]
            if any(m.get('position_emoji_ignored') for m in evidence['matches']):
                notice = 'Decorative emoji ignored for text matching only; region covers OCR characters, not the emoji graphic. Source/translation unchanged.'
                result['warnings'][key] = (result['warnings'].get(key, '')+' '+notice).strip()
            if any(m['observed'].get('position_multiline') for m in evidence['matches']):
                notice = 'Adjacent OCR rows matched as one caption block; mask includes all rows with per-line padding.'
                result['warnings'][key] = (result['warnings'].get(key, '')+' '+notice).strip()
            if evidence.get('position_method') == 'paddle-geometry':
                notice = 'Paddle position used without matching source text; check the marked region in CapCut. Source/translation unchanged.'
                result['warnings'][key] = (result['warnings'].get(key, '')+' '+notice).strip()
            elif any(m.get('position_literal') for m in evidence['matches']):
                notice = 'Literal text/number/symbol position confirmed across frames; source/translation unchanged.'
                result['warnings'][key] = (result['warnings'].get(key, '')+' '+notice).strip()
            relaxed = [m for m in result['evidence'][key]['matches'] if m.get('position_only_fallback')]
            if relaxed:
                score = min(m['similarity'] for m in relaxed)
                notice = f'Position-only text match {score:.0%}; OCR variant confirmed across frames. Source/translation unchanged.'
                result['warnings'][key] = (result['warnings'].get(key, '')+' '+notice).strip()
        f.atomic_json(path, result)
    if not (folder/'review.html').exists():
        write_review(folder, result, source)
    if result['issues']:
        for key, issue in result['issues'].items():
            f.log(key+': '+issue)
        raise ValueError(f"Per-caption regions need review for {len(result['issues'])} ID(s). Report: {path}; images: {folder/'review.html'}")
    if set(result['rects']) != set(ids):
        raise ValueError('Per-caption regions do not cover every requested ID.')
    for key, warning in result.get('warnings', {}).items():
        f.log(key+': '+warning)
    f.log('Caption-specific mask preview: '+str(folder/'review.html'))
    return result['rects'], {'report': str(path), 'sha256': f.file_hash(path), 'signature': signature}
