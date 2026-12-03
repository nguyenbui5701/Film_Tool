"""Read-only diagnostic crop OCR for failed per-caption region jobs in a batch."""
import argparse
from difflib import SequenceMatcher
import html
import math
from pathlib import Path
import sys

import filmdub as f
from film_auto_subtitle_rect import chinese


def plan(report_path):
    from film_caption_regions import select_captions
    batch = f.read_json(report_path)
    tasks, sources = [], {}
    for item in batch['jobs']:
        if item.get('status') != 'failed' or item.get('stopped_at') != 'finish':
            continue
        job = f.safe_id(item['job'])
        root, data = f.load_job(job)
        paths = list((root/'subtitle-regions').glob('*/regions.json'))
        if not paths:
            continue
        path = max(paths, key=lambda p: p.stat().st_mtime)
        report = f.read_json(path)
        if report['spec']['source'] != data['source']:
            raise ValueError(job+': region report is for a different source.')
        raw = f.read_json(path.parent/'ocr.json')
        # Decode the same CFR proxy as the region pass, not VFR frame indices
        # against the original stream. Keep the original identity for auditing.
        sources[job] = report['spec'].get('detection_source', data['source'])
        rows = {r['id']: r for r in data['lines']}
        current = select_captions(raw['detections'], report['spec']['samples'], data['source'])
        for key in report['issues']:
            if key in current['rects']:
                continue
            samples = [s for s in report['spec']['samples'] if s['id'] == key]
            if not samples or any(s['text'] != rows[key]['original'] for s in samples):
                raise ValueError(job+'/'+key+': source text changed; reanalyze regions first.')
            target = chinese(rows[key]['original'])
            for sample in samples:
                candidates = [d for d in raw['detections'] if d['frame'] == sample['frame'] and chinese(d['text'])]
                candidate = max(candidates, key=lambda d: (
                    SequenceMatcher(None, target, chinese(d['text'])).ratio(), d['confidence']), default=None)
                score = SequenceMatcher(None, target, chinese(candidate['text'])).ratio() if candidate else 0
                lane = report.get('evidence', {}).get(key, {}).get('lane')
                source = data['source']
                if lane:
                    # This is a search crop, not an accepted mask. Wider vertical
                    # context keeps sloped/animated text out of crop boundaries.
                    h = lane['height']
                    x, right = 0, source['width']
                    y = max(0, math.floor(lane['cy']-4*h))
                    bottom = min(source['height'], math.ceil(lane['cy']+4*h))
                elif candidate and score >= .6:
                    b = candidate['bbox']
                    padding = max(24, math.ceil(b['height']))
                    x, y = max(0, math.floor(b['x']-padding)), max(0, math.floor(b['y']-padding))
                    right = min(source['width'], math.ceil(b['x']+b['width']+padding))
                    bottom = min(source['height'], math.ceil(b['y']+b['height']+padding))
                else:
                    x, y, right, bottom = 0, 0, source['width'], source['height']
                tasks.append({'job': job, 'id': key, **sample, 'rect': [x, y, right-x, bottom-y],
                              'candidate': candidate, 'region_report': str(path),
                              'original_source': data['source'],
                              'angles': [0, -12, 12] if score < .65 else [0]})
    if not tasks:
        raise ValueError('No failed caption regions found in this batch.')
    return {'type': 'caption-crop-probe-v2', 'sources': sources, 'tasks': tasks,
            'worker_revision': f.file_hash(Path(__file__)), 'scales': [2, 3]}


def source_box(points, inverse, scale, rect):
    """Undo diagnostic rotation/scale so reported boxes stay in source pixels."""
    x, y, _, _ = rect
    coords = [(inverse[0][0]*p[0]+inverse[0][1]*p[1]+inverse[0][2],
               inverse[1][0]*p[0]+inverse[1][1]*p[1]+inverse[1][2]) for p in points]
    xs, ys = [p[0]/scale+x for p in coords], [p[1]/scale+y for p in coords]
    return {'x': min(xs), 'y': min(ys), 'width': max(xs)-min(xs), 'height': max(ys)-min(ys)}


def worker(manifest_path, output):
    import cv2
    from paddleocr import PaddleOCR
    manifest = f.read_json(manifest_path)
    for source in manifest['sources'].values():
        if f.file_hash(Path(source['path'])) != source['sha256']:
            raise ValueError('Source changed; refusing stale probe.')
    for task in manifest['tasks']:
        source = task.get('original_source')
        if source and f.file_hash(Path(source['path'])) != source['sha256']:
            raise ValueError('Original source changed; refusing stale probe.')
    models = {}
    for kind, relative in [('det', 'det/ch/ch_PP-OCRv4_det_infer'),
                           ('rec', 'rec/ch/ch_PP-OCRv4_rec_infer'),
                           ('cls', 'cls/ch_ppocr_mobile_v2.0_cls_infer')]:
        existing = Path.home()/'.paddleocr/whl'/relative
        ready = all((existing/name).is_file() for name in ('inference.pdmodel', 'inference.pdiparams'))
        models[kind+'_model_dir'] = str(existing if ready else f.ROOT/'models/paddleocr'/relative)
    engine = PaddleOCR(lang='ch', use_angle_cls=True, use_gpu=True, show_log=False,
                       det_limit_side_len=1920, ocr_version='PP-OCRv4', **models)
    records, cards = [], []
    for job, source in manifest['sources'].items():
        cap = cv2.VideoCapture(source['path'])
        try:
            for task in (t for t in manifest['tasks'] if t['job'] == job):
                cap.set(cv2.CAP_PROP_POS_FRAMES, task['frame'])
                ok, frame = cap.read()
                if not ok or frame.shape[:2] != (source['height'], source['width']):
                    raise ValueError('Cannot decode expected source frame.')
                x, y, w, h = task['rect']
                crop = frame[y:y+h, x:x+w]
                attempts = []
                for scale in manifest['scales']:
                    enlarged = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
                    eh, ew = enlarged.shape[:2]
                    for angle in task.get('angles', [0]):
                        matrix = cv2.getRotationMatrix2D((ew/2, eh/2), angle, 1)
                        nw = math.ceil(eh*abs(matrix[0, 1])+ew*abs(matrix[0, 0]))
                        nh = math.ceil(eh*abs(matrix[0, 0])+ew*abs(matrix[0, 1]))
                        matrix[0, 2] += (nw-ew)/2
                        matrix[1, 2] += (nh-eh)/2
                        view = cv2.warpAffine(enlarged, matrix, (nw, nh), borderMode=cv2.BORDER_REPLICATE) if angle else enlarged
                        inverse = cv2.invertAffineTransform(matrix)
                        result = engine.ocr(view, cls=True)
                        detections = []
                        for points, (text, confidence) in (result[0] or []) if result else []:
                            detections.append({'text': text, 'confidence': float(confidence),
                                'bbox': source_box(points, inverse, scale, task['rect'])})
                        attempts.append({'scale': scale, 'angle': angle, 'detections': detections})
                filename = f'{job}-{task["id"]}-{task["frame"]}.jpg'
                ok, encoded = cv2.imencode('.jpg', cv2.resize(crop, None, fx=2, fy=2))
                if not ok:
                    raise ValueError('Cannot encode diagnostic image.')
                (output/filename).write_bytes(encoded.tobytes())
                records.append({**task, 'attempts': attempts, 'image': filename})
                observed = ' | '.join(str(a['scale'])+'x / '+str(a['angle'])+' deg: '+', '.join(
                    d['text']+f" ({d['confidence']:.2f})" for d in a['detections']) for a in attempts)
                cards.append('<section><h2>'+html.escape(job+'/'+task['id'])+'</h2><p>'+html.escape(
                    f"Frame {task['frame']} | JSON: {task['text']} | "+observed)+
                    '</p><img src="'+filename+'"></section>')
                f.log(f"Crop probe {len(records)}/{len(manifest['tasks'])}: {job}/{task['id']}")
        finally:
            cap.release()
    f.atomic_json(output/'report.json', {'signature': f.digest(manifest), 'spec': manifest, 'results': records,
                                       'notice': 'Diagnostic only; no source/job/translation/region cache changed.'})
    (output/'review.html').write_text('<!doctype html><meta charset="utf-8"><title>Caption crop probe</title>'
        '<style>body{font:16px system-ui;margin:24px}img{max-width:100%}section{border-top:1px solid #ccc}</style>'+
        '<h1>Diagnostic crops</h1>'+''.join(cards), encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('batch_report', nargs='?')
    parser.add_argument('--worker', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    try:
        if args.worker:
            worker(args.worker, args.output)
            return 0
        if not args.batch_report:
            raise ValueError('Supply the batch report.json path.')
        manifest = plan(args.batch_report)
        output = args.output or Path(args.batch_report).resolve().parent/'caption-crop-probe'/f.digest(manifest)[:16]
        output.mkdir(parents=True, exist_ok=True)
        if not (output/'report.json').exists():
            from film_ocr import DEFAULT_PYTHON, run_paddle
            f.atomic_json(output/'manifest.json', manifest)
            run_paddle([str(DEFAULT_PYTHON), '-B', '-X', 'utf8', str(Path(__file__).resolve()),
                        '--worker', str(output/'manifest.json'), '--output', str(output)],
                       'C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA/v11.8')
        if f.read_json(output/'report.json')['signature'] != f.digest(manifest):
            raise ValueError('Probe output belongs to a different request. Use a new output directory.')
        f.log('Diagnostic report: '+str(output/'report.json'))
        f.log('Images: '+str(output/'review.html'))
        return 0
    except (ValueError, OSError, KeyError) as exc:
        print('Caption crop probe failed: '+str(exc), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
