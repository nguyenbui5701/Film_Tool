"""Sample subtitle lanes without changing the meme OCR pipeline or existing jobs."""
import argparse
import html
import math
from pathlib import Path
import re
import statistics
import sys
import tempfile

import filmdub as f
from film_ocr import DEFAULT_PYTHON, HAN, JAPANESE, run_paddle, roi_checked


def sample_frames(total, count):
    if total <= 0 or not 8 <= count <= 200:
        raise ValueError('Need a positive frame count and 8-200 samples.')
    return sorted({round(i*(total-1)/(count-1)) for i in range(count)})


def lane_candidates(observations, source, sampled_frames):
    width, height = source['width'], source['height']
    usable, ignored = [], []
    for detection in observations:
        text = str(detection['text']).strip()
        b = detection['bbox']
        x, y, w, h = [float(b[k]) for k in ('x', 'y', 'width', 'height')]
        if not all(math.isfinite(v) for v in (x, y, w, h)) or min(w, h) <= 0:
            raise ValueError('Non-finite or empty detection bbox.')
        if detection['frame'] not in sampled_frames or x < 0 or y < 0 or x+w > width+1 or y+h > height+1:
            raise ValueError('Sample detection has invalid frame or geometry.')
        # These are proposal heuristics, never an automatic speech/label verdict.
        reason = None
        if JAPANESE.search(text) or not HAN.search(text):
            reason = 'kana_or_no_han'
        elif detection['confidence'] < .65:
            reason = 'weak_recognition'
        elif w < .8*h:
            reason = 'vertical_text'
        elif not .012*height <= h <= .13*height:
            reason = 'unusual_text_size'
        elif abs(x+w/2-width/2) > .30*width:
            reason = 'off_center'
        if reason:
            ignored.append({**detection, 'reason': reason})
        else:
            usable.append(detection)
    clusters = []
    for d in sorted(usable, key=lambda d: d['bbox']['y']+d['bbox']['height']/2):
        b = d['bbox']
        cy = b['y']+b['height']/2
        match = None
        for cluster in clusters:
            ch = statistics.median(r['bbox']['height'] for r in cluster)
            cc = statistics.median(r['bbox']['y']+r['bbox']['height']/2 for r in cluster)
            if abs(cy-cc) <= .45*max(ch, b['height']) and max(ch, b['height'])/min(ch, b['height']) <= 1.65:
                match = cluster
                break
        if match is None:
            clusters.append([d])
        else:
            match.append(d)
    # The same subtitle band can shift slightly between scenes. Unite nearby
    # overlapping bands only when samples never show them simultaneously.
    # This is still a proposal: sparse sampling cannot prove language identity.
    changed = True
    while changed:
        changed = False
        for i, a in enumerate(clusters):
            if len({d['frame'] for d in a}) < 3:
                continue
            ah = statistics.median(d['bbox']['height'] for d in a)
            ay = statistics.median(d['bbox']['y']+d['bbox']['height']/2 for d in a)
            ax = statistics.median(d['bbox']['x']+d['bbox']['width']/2 for d in a)
            if abs(ax-width/2) > .06*width:
                continue
            for j in range(i+1, len(clusters)):
                b = clusters[j]
                if len({d['frame'] for d in b}) < 3 or {d['frame'] for d in a} & {d['frame'] for d in b}:
                    continue
                bh = statistics.median(d['bbox']['height'] for d in b)
                by = statistics.median(d['bbox']['y']+d['bbox']['height']/2 for d in b)
                bx = statistics.median(d['bbox']['x']+d['bbox']['width']/2 for d in b)
                combined = a+b
                centers = [d['bbox']['y']+d['bbox']['height']/2 for d in combined]
                if (abs(bx-width/2) <= .06*width and max(ah, bh)/min(ah, bh) <= 1.25
                        and abs(ay-by) <= .75*min(ah, bh)
                        and max(centers)-min(centers) <= min(ah, bh)):
                    clusters[i] = combined
                    del clusters[j]
                    changed = True
                    break
            if changed:
                break
    candidates = []
    for group in clusters:
        frames = sorted({r['frame'] for r in group})
        texts = sorted({re.sub(r'\W', '', r['text']) for r in group})
        if len(frames) < 3 or len(texts) < 3:
            continue
        h = statistics.median(r['bbox']['height'] for r in group)
        cy = statistics.median(r['bbox']['y']+r['bbox']['height']/2 for r in group)
        top = max(0, math.floor((min(r['bbox']['y'] for r in group)-.2*h)/2)*2)
        bottom = min(height//2*2, math.ceil((max(r['bbox']['y']+r['bbox']['height'] for r in group)+.2*h)/2)*2)
        roi = [0, top, width//2*2, bottom-top]
        coverage = len(frames)/len(sampled_frames)
        score = coverage * min(1, len(texts)/6) * (1 if cy >= height*.45 else .7)
        candidates.append({'roi': roi, 'score': round(score, 6), 'sample_coverage': coverage,
                           'observed_frames': frames, 'distinct_texts': len(texts),
                           'examples': [r['text'] for r in group[:8]], 'center_y': cy,
                           'median_text_height': h,
                           'glyph_bounds': [min(r['bbox']['y'] for r in group),
                                            max(r['bbox']['y']+r['bbox']['height'] for r in group)],
                           'temporal_span': (frames[-1]-frames[0])/max(1, source['frames']-1)})
    candidates.sort(key=lambda c: (-c['score'], c['center_y']))
    for index, candidate in enumerate(candidates, 1):
        candidate['id'] = f'lane_{index:03}'
    top = candidates[0] if candidates else None
    clear = (top and top['sample_coverage'] >= .15 and top['temporal_span'] >= .4
             and (len(candidates) == 1 or top['score'] > 1.35*candidates[1]['score']))
    return {'candidates': candidates, 'recommended_id': top['id'] if clear else None,
            'ambiguous': not bool(clear), 'ignored_for_lane_proposal': ignored,
            'human_review_required': True}


def selected_roi(report, source, candidate_id=None):
    if report.get('type') != 'filmdub-subtitle-lanes-v1' or report.get('source') != source:
        raise ValueError('Subtitle lane report belongs to a different source/revision; run prepare again.')
    choice = candidate_id or report.get('recommended_id')
    candidates = [c for c in report['candidates'] if c['id'] == choice]
    if len(candidates) != 1:
        raise ValueError('No unambiguous subtitle lane. Review subtitle-lanes.html and set subtitle_lane, '
                         'or use a manual chinese_roi for multiline/changing-position subtitles.')
    return roi_checked(candidates[0]['roi'], source)


def worker(manifest_path, output):
    # Only this subprocess uses the already installed Paddle/CV2 environment.
    import cv2
    from paddleocr import PaddleOCR
    manifest = f.read_json(manifest_path)
    source = manifest['source']
    models = {}
    for kind, relative in [('det', 'det/ch/ch_PP-OCRv4_det_infer'),
                           ('rec', 'rec/ch/ch_PP-OCRv4_rec_infer'),
                           ('cls', 'cls/ch_ppocr_mobile_v2.0_cls_infer')]:
        existing = Path.home()/'.paddleocr/whl'/relative
        # Reuse installed weights read-only; new downloads stay inside FilmDubLab.
        ready = all((existing/name).is_file() for name in ('inference.pdmodel', 'inference.pdiparams'))
        models[kind+'_model_dir'] = str(existing if ready else f.ROOT/'models/paddleocr'/relative)
    engine = PaddleOCR(lang='ch', use_angle_cls=True, use_gpu=True, show_log=False,
                       det_limit_side_len=1920, ocr_version='PP-OCRv4', **models)
    cap = cv2.VideoCapture(source['path'])
    records = []
    try:
        for index, frame in enumerate(manifest['sampled_frames']):
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame)
            ok, image = cap.read()
            if not ok or image.shape[:2] != (source['height'], source['width']):
                raise ValueError(f'Cannot decode frame {frame} at expected geometry.')
            result = engine.ocr(image, cls=True)
            for row in (result[0] or []) if result else []:
                points, (text, confidence) = row
                points = [[float(x), float(y)] for x, y in points]
                xs, ys = [p[0] for p in points], [p[1] for p in points]
                x, y = max(0, min(xs)), max(0, min(ys))
                right, bottom = min(source['width'], max(xs)), min(source['height'], max(ys))
                if right <= x or bottom <= y:
                    continue
                records.append({'frame': frame, 'text': text, 'confidence': float(confidence),
                                'bbox': {'x': x, 'y': y, 'width': right-x, 'height': bottom-y},
                                'polygon': points})
            f.log(f'Lane probe {index+1}/{len(manifest["sampled_frames"])}: frame {frame}')
        analysis = lane_candidates(records, source, manifest['sampled_frames'])
        report = {'type': 'filmdub-subtitle-lanes-v1', **manifest, **analysis,
                  'detections': records, 'notice': 'Samples only: not a complete subtitle or overlay timeline.'}
        f.atomic_json(output/'report.json', report)
        cards = []
        # Use representative matching frames, not arbitrary frames with no captions.
        for candidate in analysis['candidates']:
            examples = candidate['observed_frames']
            frames = sorted({examples[0], examples[len(examples)//2], examples[-1]})
            images = []
            for frame in frames:
                cap.set(cv2.CAP_PROP_POS_FRAMES, frame)
                ok, image = cap.read()
                if not ok:
                    raise ValueError('Cannot decode lane preview.')
                x, y, w, h = candidate['roi']
                cv2.rectangle(image, (x, y), (x+w-1, y+h-1), (0, 230, 0), 3)
                image = cv2.resize(image, (960, round(source['height']*960/source['width'])))
                filename = f'{candidate["id"]}.{frame}.jpg'
                ok, encoded = cv2.imencode('.jpg', image)
                if not ok:
                    raise ValueError('Cannot encode lane preview.')
                (output/filename).write_bytes(encoded.tobytes())
                images.append(f'<figure><img src="{filename}"><figcaption>Frame {frame}</figcaption></figure>')
            cards.append('<section><h2>'+candidate['id']+'</h2><p>ROI '+str(candidate['roi'])
                         +' | '+html.escape(' / '.join(candidate['examples']))+'</p>'+''.join(images)+'</section>')
        (output/'review.html').write_text('<!doctype html><meta charset="utf-8"><title>Subtitle lane review</title>'
            '<style>body{font:16px sans-serif;margin:24px}img{max-width:100%}section{border-top:1px solid #aaa}</style>'
            '<h1>Subtitle lane proposals</h1><p>Review the green region across frames. '
            'Other on-screen text is not approved for dubbing. Multiple subtitle rows need manual review.</p>'
            +(''.join(cards) or '<p>No reliable candidate. Set a manual ROI or increase samples.</p>'), encoding='utf-8')
    finally:
        cap.release()


def discover(args):
    root, data = f.load_job(args.job)
    source = data['source']
    from film_source_proxy import cfr_proxy
    proxy = cfr_proxy(root, source)
    detection_source = {**source, 'path': str(proxy)}
    audit = Path(tempfile.mkdtemp(prefix='subtitle-lanes-', dir=root))
    manifest = {'source': source, 'sampled_frames': sample_frames(source['frames'], args.samples)}
    f.atomic_json(audit/'manifest.json', manifest)
    run_paddle([args.ocr_python, '-B', '-X', 'utf8', str(Path(__file__).resolve()),
                'worker', '--manifest', str(audit/'manifest.json'), '--output', str(audit)], args.cuda_path)
    report = f.read_json(audit/'report.json')
    report['audit_path'] = str(audit)
    f.atomic_json(root/'subtitle-lanes.json', report)
    (root/'subtitle-lanes.html').write_text('<!doctype html><meta charset="utf-8"><a href="'
        +html.escape(audit.name+'/review.html', quote=True)+'">Open subtitle lane proposals</a>', encoding='utf-8')
    f.log(f'Lane proposals: {root / "subtitle-lanes.html"}. Select a lane after reviewing, then run OCR.')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    scan = sub.add_parser('discover')
    scan.add_argument('--job', required=True)
    scan.add_argument('--samples', type=int, default=48)
    scan.add_argument('--ocr-python', default=str(DEFAULT_PYTHON))
    scan.add_argument('--cuda-path', default='C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA/v11.8')
    task = sub.add_parser('worker')
    task.add_argument('--manifest', type=Path, required=True)
    task.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    try:
        if args.command == 'worker':
            worker(args.manifest, args.output)
        else:
            discover(args)
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        f.log('Subtitle lane discovery failed: ' + str(exc))
        return 2


if __name__ == '__main__':
    sys.exit(main())
