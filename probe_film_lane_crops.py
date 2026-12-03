"""Read-only crop comparison, independent of production OCR and review decisions."""
import argparse
import html
import math
from fractions import Fraction
from pathlib import Path
import tempfile

import filmdub as f
from film_ocr import DEFAULT_PYTHON, roi_checked, run_paddle


def cases(values, source, baseline):
    fps = float(Fraction(source['fps']))
    result = []
    for value in values:
        seconds, y, height = map(float, value.split(':'))
        if not all(math.isfinite(v) for v in (seconds, y, height)) or seconds < 0:
            raise ValueError('Case must be finite seconds:y:height.')
        frame = round(seconds*fps)
        if frame >= source['frames'] or y != int(y) or height != int(height):
            raise ValueError('Case lies outside the video or has fractional crop pixels.')
        roi = roi_checked([baseline[0], int(y), baseline[2], int(height)], source)
        result.append({'frame': frame, 'time': frame/fps, 'baseline': baseline, 'narrow': roi})
    if not result:
        raise ValueError('Supply at least one --case seconds:y:height.')
    return result


def write_review(folder, plan, rows):
    cards = []
    for row in rows:
        parts = []
        for label in ('baseline', 'narrow'):
            text = '\n'.join(f"{d['text']} ({d['confidence']:.3f})" for d in row[label])
            parts.append('<div><h3>'+label+' '+str(row['case'][label])+'</h3><img src="'
                         +row['images'][label]+'"><pre>'+html.escape(text)+'</pre></div>')
        cards.append('<section><h2>'+str(row['case']['time'])+'s / frame '+str(row['case']['frame'])
                     +'</h2><img src="'+row['images']['source']+'"><div class="pair">'
                     +''.join(parts)+'</div></section>')
    f.atomic_json(folder/'comparison.json', {'plan': plan, 'results': rows})
    (folder/'review.html').write_text('<!doctype html><meta charset="utf-8">'
        '<title>Subtitle crop probe</title><style>body{font:15px Arial;margin:24px}'
        'img{max-width:100%}section{border-top:1px solid #aaa;margin-top:20px}'
        '.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px}pre{white-space:pre-wrap}'
        '@media(max-width:700px){.pair{grid-template-columns:1fr}}</style>'
        '<h1>Crop comparison, not approved OCR</h1><p>Raw Paddle detections only. '
        'No tracking, merging, dialogue or classification has been changed. '
        'Narrow crops are diagnostic and may cut glyphs: inspect the full source.</p>'
        +''.join(cards), encoding='utf-8')


def worker(path):
    import cv2
    from paddleocr import PaddleOCR
    plan = f.read_json(path)
    folder = path.parent
    source = plan['source']
    models = {}
    for kind, relative in [('det', 'det/ch/ch_PP-OCRv4_det_infer'),
                           ('rec', 'rec/ch/ch_PP-OCRv4_rec_infer'),
                           ('cls', 'cls/ch_ppocr_mobile_v2.0_cls_infer')]:
        installed = Path.home()/'.paddleocr/whl'/relative
        ready = all((installed/n).is_file() for n in ('inference.pdmodel', 'inference.pdiparams'))
        models[kind+'_model_dir'] = str(installed if ready else f.ROOT/'models/paddleocr'/relative)
    engine = PaddleOCR(lang='ch', use_angle_cls=True, use_gpu=True, show_log=False,
                       det_limit_side_len=2560, ocr_version='PP-OCRv4', **models)
    cap = cv2.VideoCapture(source['path'])
    rows = []
    def save(name, image):
        ok, encoded = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, 95])
        if not ok:
            raise ValueError('Cannot save diagnostic image.')
        (folder/name).write_bytes(encoded.tobytes())
        return name
    try:
        for i, case in enumerate(plan['cases']):
            f.log(f"Crop probe {i+1}/{len(plan['cases'])}: {case['time']:.3f}s")
            cap.set(cv2.CAP_PROP_POS_FRAMES, case['frame'])
            if abs(cap.get(cv2.CAP_PROP_POS_FRAMES)-case['frame']) > .5:
                raise ValueError('Decoder could not seek to requested frame.')
            ok, image = cap.read()
            if not ok or image.shape[:2] != (source['height'], source['width']):
                raise ValueError('Source frame/geometry mismatch.')
            row = {'case': case, 'images': {}}
            row['images']['source'] = save(f'{i:03}-source.jpg',
                cv2.resize(image, (960, round(source['height']*960/source['width']))))
            for label in ('baseline', 'narrow'):
                x, y, w, h = case[label]
                crop = image[y:y+h, x:x+w]
                row['images'][label] = save(f'{i:03}-{label}.jpg', crop)
                scale = plan['ocr_scale']
                output = engine.ocr(cv2.resize(crop, (round(w*scale), round(h*scale))), cls=True)
                detections = []
                for points, (text, confidence) in (output[0] or []) if output else []:
                    detections.append({'text': text, 'confidence': float(confidence),
                        'polygon': [[float(px)/scale+x, float(py)/scale+y] for px, py in points]})
                row[label] = detections
            rows.append(row)
            write_review(folder, plan, rows)
    finally:
        cap.release()
    f.log(f"Crop probe complete: {folder/'review.html'}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--job')
    p.add_argument('--audit-dir', type=Path)
    p.add_argument('--case', action='append', default=[])
    p.add_argument('--worker', type=Path)
    p.add_argument('--ocr-python', default=str(DEFAULT_PYTHON))
    p.add_argument('--cuda-path', default='C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA/v11.8')
    args = p.parse_args()
    try:
        if args.worker:
            worker(args.worker.resolve())
            return
        if not args.job or not args.audit_dir:
            raise ValueError('--job and --audit-dir are required.')
        root, data = f.load_job(args.job)
        audit = args.audit_dir.resolve()
        manifest = f.read_json(audit/'manifest.json')
        if manifest['source'] != data['source']:
            raise ValueError('Audit belongs to another source.')
        baseline = roi_checked(manifest['roi'], data['source'])
        planned = cases(args.case, data['source'], baseline)
        folder = Path(tempfile.mkdtemp(prefix='lane-crop-probe-', dir=root))
        plan = {'source': data['source'], 'audit': str(audit), 'ocr_scale': 1.5, 'cases': planned}
        path = folder/'plan.json'
        f.atomic_json(path, plan)
        f.log(f'Probe output: {folder}; {len(planned)} frames, two crops each. Existing audit unchanged.')
        run_paddle([args.ocr_python, '-B', '-X', 'utf8', str(Path(__file__).resolve()),
                    '--worker', str(path)], args.cuda_path)
    except (OSError, ValueError, KeyError) as exc:
        p.exit(2, f'Crop probe failed: {exc}\n')


if __name__ == '__main__':
    main()
