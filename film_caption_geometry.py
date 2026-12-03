"""Position-only fallback using established caption lanes and Paddle text detection."""
import argparse
import copy
from fractions import Fraction
import math
from pathlib import Path
from statistics import median

import filmdub as f
from film_auto_subtitle_rect import stable_region, short_caption_text


def geometry(box):
    return box['x']+box['width']/2, box['y']+box['height']/2, box['height']


def lane_for(key, samples, data, result):
    rows = {r['id']: r for r in data['lines']}
    if rows[key].get('kind') == 'screen-text':
        return None
    at = median(s['frame'] for s in samples if s['id'] == key)
    fps = float(Fraction(data['source']['fps']))
    anchors = []
    for other in result['rects']:
        if other == key or rows[other].get('kind') == 'screen-text':
            continue
        matches = result['evidence'][other]['matches']
        distance = abs(median(m['frame'] for m in matches)-at)
        if distance > 30*fps:
            continue
        shapes = [geometry(m['observed']['bbox']) for m in matches]
        anchors.append({'id': other, 'distance': distance,
                        'shape': [median(v[i] for v in shapes) for i in range(3)]})
    anchors = sorted(anchors, key=lambda a: a['distance'])[:9]
    groups = []
    for a in anchors:
        x, y, h = a['shape']
        group = [b for b in anchors if abs(b['shape'][0]-x) <= max(20, h)
                 and abs(b['shape'][1]-y) <= .35*h and .7 <= b['shape'][2]/h <= 1.4]
        groups.append(group)
    group = max(groups, key=len, default=[])
    if len(group) < 3 or len(group) < .6*len(anchors):
        return None
    return {'cx': median(a['shape'][0] for a in group), 'cy': median(a['shape'][1] for a in group),
            'height': median(a['shape'][2] for a in group), 'anchors': [a['id'] for a in group]}


def detection_fragments(detections):
    rows = [r for r in detections if not r.get('detection_only')]
    groups = []
    for row in sorted((r for r in detections if r.get('detection_only')), key=lambda r: r['bbox']['x']):
        b = row['bbox']; _, cy, h = geometry(b)
        group = next((g for g in groups if 0 <= b['x']-g[-1]['bbox']['x']-g[-1]['bbox']['width'] <= .75*h
                      and abs(geometry(g[-1]['bbox'])[1]-cy) <= .25*h
                      and .75 <= g[-1]['bbox']['height']/h <= 1.35), None) if h > 0 else None
        if group is None:
            groups.append([row])
        else:
            group.append(row)
    for group in groups:
        if len(group) == 1:
            rows.extend(group)
            continue
        boxes = [r['bbox'] for r in group]
        x, y = min(b['x'] for b in boxes), min(b['y'] for b in boxes)
        rows.append({**group[0], 'components': group, 'bbox': {
            'x': x, 'y': y, 'width': max(b['x']+b['width'] for b in boxes)-x,
            'height': max(b['y']+b['height'] for b in boxes)-y}})
    return rows


def choose_boxes(detections, lane, source):
    candidates = []
    for row in detection_fragments(detections):
        b = row['bbox']
        if (not all(math.isfinite(b[k]) for k in ('x', 'y', 'width', 'height'))
                or min(b['width'], b['height']) <= 0 or min(b['x'], b['y']) < 0
                or b['x']+b['width'] > source['width'] or b['y']+b['height'] > source['height']):
            continue
        x, y, h = geometry(b)
        ref = lane['height']
        if (abs(x-lane['cx']) > max(24, ref) or abs(y-lane['cy']) > .4*ref
                or not .6 <= h/ref <= 1.5 or b['width'] < .5*h):
            continue
        score = abs(y-lane['cy'])/ref + .4*abs(x-lane['cx'])/ref + .2*abs(h/ref-1)
        candidates.append((score, row))
    candidates.sort(key=lambda item: item[0])
    if len(candidates) > 1 and candidates[1][0]-candidates[0][0] < .25:
        return None, True
    return (candidates[0][1], False) if candidates else (None, False)


def apply_geometry(detections, samples, data, strict, overrides=None):
    result = copy.deepcopy(strict)
    lanes = {}
    for key in strict['issues']:
        lane = lane_for(key, samples, data, strict)
        if lane is None:
            continue
        lanes[key] = lane
        selected = [s for s in samples if s['id'] == key]
        evidence = {'matches': [], 'missing': [], 'ambiguous': [], 'rect': None, 'lane': lane,
                    'position_method': 'paddle-geometry', 'sampled_frames': sorted({s['frame'] for s in selected}),
                    'text_match_evidence': strict['evidence'][key]}
        for sample in selected:
            pair = (key, sample['frame'])
            rows = ((overrides or {})[pair] if pair in (overrides or {}) else
                    [d for d in detections if d['frame'] == sample['frame']])
            best, ambiguous = choose_boxes(rows, lane, data['source'])
            if ambiguous:
                evidence['ambiguous'].append(key)
            elif best:
                evidence['matches'].append({**sample, 'observed': best, 'position_only_geometry': True})
            else:
                evidence['missing'].append(key)
        evidence['matched_frames'] = sorted({m['frame'] for m in evidence['matches']})
        if evidence['ambiguous']:
            evidence['issue'] = 'Multiple competing boxes in the subtitle lane; review position.'
        elif len(evidence['matched_frames']) < 2:
            evidence['issue'] = 'No stable Paddle box in the subtitle lane across two frames; crop detection needed.'
        else:
            stable_region(evidence, data['source'])
            widths = [m['observed']['bbox']['width'] for m in evidence['matches']]
            if max(widths)/min(widths) > 1.5:
                evidence['rect'] = None
                evidence['issue'] = 'Detected caption width changes substantially; review position.'
            shapes = [geometry(m['observed']['bbox']) for m in evidence['matches']]
            h = median(s[2] for s in shapes)
            if max(s[0] for s in shapes)-min(s[0] for s in shapes) > .5*h:
                evidence['rect'] = None
                evidence['issue'] = 'Detected caption moves horizontally; one static region is unsafe.'
        result['evidence'][key] = evidence
        if evidence['rect']:
            result['rects'][key] = evidence['rect']
            del result['issues'][key]
        else:
            result['issues'][key] = evidence['issue']
    result['complete'] = not result['issues']
    return result, lanes


def crop_tasks(samples, lanes, result, source):
    tasks = []
    for sample in samples:
        key = sample['id']
        if key not in result['issues'] or key not in lanes or result['evidence'][key]['ambiguous']:
            continue
        lane = lanes[key]; h = lane['height']
        width = max(6*h, len(short_caption_text(sample['text']))*h*1.5)
        x, y = max(0, math.floor(lane['cx']-width/2)), max(0, math.floor(lane['cy']-1.5*h))
        right, bottom = min(source['width'], math.ceil(lane['cx']+width/2)), min(source['height'], math.ceil(lane['cy']+1.5*h))
        tasks.append({**sample, 'crop': [x, y, right-x, bottom-y]})
    return tasks


def polygons_to_rows(polygons, task, scale):
    x, y, w, h = task['crop']
    rows = []
    for polygon in polygons:
        xs, ys = [float(p[0])/scale for p in polygon], [float(p[1])/scale for p in polygon]
        left, top, right, bottom = max(0, min(xs)), max(0, min(ys)), min(w, max(xs)), min(h, max(ys))
        # A detection clipped by the search crop is not a complete text box.
        if left <= 1 or top <= 1 or right >= w-1 or bottom >= h-1 or right <= left or bottom <= top:
            continue
        rows.append({'frame': task['frame'], 'text': '', 'detection_only': True,
                     'bbox': {'x': x+left, 'y': y+top, 'width': right-left, 'height': bottom-top}})
    return rows


def retry_positions(root, detections, samples, data, strict, positioned, lanes):
    """Two extra scales, only unresolved captions; never merge duplicate scale boxes."""
    from film_caption_regions import select_captions
    result = copy.deepcopy(positioned)
    overrides, attempts = {}, []
    source = data['source']
    for attempt in range(2):
        tasks = []
        crops = {(t['id'], t['frame']): t for t in crop_tasks(samples, lanes, result, source)}
        for sample in samples:
            key = sample['id']
            if key not in result['issues'] or result['evidence'][key]['ambiguous']:
                continue
            if key in lanes:
                pair = (key, sample['frame'])
                current = overrides.get(pair, [d for d in detections if d['frame'] == sample['frame']])
                best, ambiguous = choose_boxes(current, lanes[key], source)
                if best or ambiguous:
                    continue
                tasks.append({**crops[pair], 'scale': (2, 3)[attempt]})
            else:
                tasks.append({**sample, 'crop': [0, 0, source['width'], source['height']],
                              'scale': (.75, 1.25)[attempt], 'recognize': True})
        if not tasks:
            break
        f.log(f'Caption scale retry {attempt+1}/2: {len(tasks)} frame/caption tasks; '
              'successful regions are not rescanned.')
        found = detect_crops(root, source, tasks)
        for task in tasks:
            pair = (task['id'], task['frame'])
            if found[pair]:
                overrides[pair] = found[pair]
        for key in dict.fromkeys(t['id'] for t in tasks):
            if key in lanes:
                candidate, _ = apply_geometry(detections, samples, data, strict, overrides)
            else:
                selected = [s for s in samples if s['id'] == key]
                rows = [d for s in selected for d in overrides.get((key, s['frame']),
                        [d for d in detections if d['frame'] == s['frame']])]
                candidate = select_captions(rows, selected, source)
            result['evidence'][key] = candidate['evidence'][key]
            if key in candidate['rects']:
                result['rects'][key] = candidate['rects'][key]
                result['issues'].pop(key, None)
            else:
                result['issues'][key] = candidate['issues'][key]
        attempts.append({'attempt': attempt+1, 'tasks': tasks,
                         'unresolved_ids': list(result['issues'])})
    result['complete'] = not result['issues']
    return result, attempts


def worker(manifest, output):
    import cv2
    from paddleocr import PaddleOCR
    spec = f.read_json(manifest); source = spec['source']
    if f.file_hash(Path(source['path'])) != source['sha256']:
        raise ValueError('Source changed before crop detection.')
    models = {}
    for kind, relative in [('det', 'det/ch/ch_PP-OCRv4_det_infer'), ('rec', 'rec/ch/ch_PP-OCRv4_rec_infer'),
                           ('cls', 'cls/ch_ppocr_mobile_v2.0_cls_infer')]:
        existing = Path.home()/'.paddleocr/whl'/relative
        ready = all((existing/name).is_file() for name in ('inference.pdmodel', 'inference.pdiparams'))
        models[kind+'_model_dir'] = str(existing if ready else f.ROOT/'models/paddleocr'/relative)
    engine = PaddleOCR(lang='ch', use_angle_cls=False, use_gpu=True, show_log=False,
                       det_limit_side_len=1920, ocr_version='PP-OCRv4', **models)
    cap = cv2.VideoCapture(source['path']); results = []
    try:
        for task in spec['tasks']:
            cap.set(cv2.CAP_PROP_POS_FRAMES, task['frame'])
            ok, image = cap.read()
            if not ok or image.shape[:2] != (source['height'], source['width']):
                raise ValueError('Cannot decode expected crop-detection frame.')
            x, y, w, h = task['crop']
            scale = task.get('scale', 2)
            if scale not in (.75, 1.25, 2, 3):
                raise ValueError('Unsupported caption retry scale.')
            image = cv2.resize(image[y:y+h, x:x+w], None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            recognize = task.get('recognize', False)
            detected = engine.ocr(image, det=True, rec=recognize, cls=False)
            raw = (detected[0] or []) if detected else []
            rows = []
            for item in raw:
                polygon = item[0] if recognize else item
                mapped = polygons_to_rows([polygon], task, scale)
                if mapped and recognize:
                    mapped[0].pop('detection_only')
                    mapped[0].update(text=item[1][0], confidence=float(item[1][1]))
                rows.extend(mapped)
            results.append({'id': task['id'], 'frame': task['frame'], 'scale': scale, 'detections': rows})
            f.log(f"Caption retry {len(results)}/{len(spec['tasks'])}: {task['id']} scale={scale:g}")
    finally:
        cap.release()
    f.atomic_json(output, {'spec': spec, 'signature': f.digest(spec), 'results': results})


def detect_crops(root, source, tasks):
    from film_ocr import DEFAULT_PYTHON, run_paddle
    spec = {'source': source, 'tasks': tasks, 'worker_revision': f.file_hash(Path(__file__))}
    folder = root/'subtitle-detection'/f.digest(spec)[:20]
    folder.mkdir(parents=True, exist_ok=True)
    output = folder/'report.json'
    if not output.exists():
        f.atomic_json(folder/'manifest.json', spec)
        run_paddle([str(DEFAULT_PYTHON), '-B', '-X', 'utf8', str(Path(__file__).resolve()),
                    '--manifest', str(folder/'manifest.json'), '--output', str(output)],
                   'C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA/v11.8')
    report = f.read_json(output)
    if report.get('signature') != f.digest(spec) or report.get('spec') != spec:
        raise ValueError('Crop detection cache does not match current source/tasks.')
    rows = report['results']
    expected = {(t['id'], t['frame']) for t in tasks}
    if len(rows) != len(expected) or {(r['id'], r['frame']) for r in rows} != expected:
        raise ValueError('Crop detection results are incomplete or duplicated.')
    return {(r['id'], r['frame']): r['detections'] for r in rows}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--manifest', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    worker(args.manifest, args.output)
