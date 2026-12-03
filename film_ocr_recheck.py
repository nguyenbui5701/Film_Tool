"""Targeted, read-only OCR evidence collection for failed film timing windows.

This tool proposes repairs; it never edits dialogue, translations, takes or approvals.
"""
import argparse
import copy
from datetime import datetime
from difflib import SequenceMatcher
from fractions import Fraction
import html
import math
from pathlib import Path
import statistics

import filmdub as f
from film_ocr import DEFAULT_PYTHON, HAN, JAPANESE, caption_key, roi_checked, run_paddle, union_bbox


VERSION = 'film-ocr-recheck-v1'


def near_geometry(a, b):
    aa, bb = a.get('caption_bbox'), b.get('caption_bbox')
    if not aa or not bb:
        return False
    h = max(aa['height'], bb['height'])
    return (abs(aa['x']+aa['width']/2-bb['x']-bb['width']/2) <= h
            and abs(aa['y']+aa['height']/2-bb['y']-bb['height']/2) <= .5*h)


def related(a, b):
    if not near_geometry(a, b):
        return False
    ka, kb = caption_key(a['original']), caption_key(b['original'])
    # Translation equality only selects windows to inspect. It never authorizes
    # merging, since different Chinese utterances can share a Vietnamese gloss.
    return (ka == kb or SequenceMatcher(None, ka, kb).ratio() >= .55
            or bool(a.get('spoken_vi') and a.get('spoken_vi') == b.get('spoken_vi')))


def make_plan(data, report, *, roi=None, line_ids=None, padding=.6):
    if report is None and not line_ids:
        raise ValueError('Explicit line IDs are required for a source review without a timing report.')
    if report is not None and report.get('type') != 'filmdub-render-timing-issues-v1':
        raise ValueError('Expected render-timing-issues.json.')
    if report is not None and report.get('script') != f.script_signature(data):
        raise ValueError('Timing report is stale. Render again for the current dialogue before rechecking.')
    source = data['source']
    fps = float(Fraction(source['fps']))
    if not math.isfinite(padding) or not 0 <= padding <= 3:
        raise ValueError('Context padding must be between 0 and 3 seconds.')
    rows = sorted(f.spoken_rows(data), key=lambda r: (r['start'], r['end']))
    wanted = set(line_ids or [r['id'] for r in report['issues']])
    if not wanted or not wanted <= {r['id'] for r in rows}:
        raise ValueError('Supply existing spoken line IDs, or a nonempty current timing issue report.')
    selected = set()
    intervals = []
    for index, row in enumerate(rows):
        if row['id'] not in wanted:
            continue
        left = right = index
        while left > 0 and rows[left]['start']-rows[left-1]['end'] <= .4:
            if row['end']-rows[left-1]['start'] > 15 or not related(rows[left-1], rows[left]):
                break
            left -= 1
        while right+1 < len(rows) and rows[right+1]['start']-rows[right]['end'] <= .4:
            if rows[right+1]['end']-rows[left]['start'] > 15 or not related(rows[right], rows[right+1]):
                break
            right += 1
        selected.update(r['id'] for r in rows[left:right+1])
        offset = source.get('video_start', 0)
        start = max(0, math.floor((rows[left]['start']-offset-padding)*fps+1e-7))
        end = min(source['frames'], math.ceil((rows[right]['end']-offset+padding)*fps-1e-7))
        intervals.append((start, end))
    if roi is None:
        original = data.get('ocr_provenance', {}).get('roi')
        if not original:
            raise ValueError('No OCR ROI metadata. Supply --roi X Y W H.')
        x, y, w, h = original
        extra = max(24, round(h*.35))
        top = max(0, (y-extra)//2*2)
        bottom = min(source['height']//2*2, math.ceil((y+h+extra)/2)*2)
        roi = [x, top, w, bottom-top]
    roi = roi_checked(roi, source)
    windows = []
    for start, end in sorted(intervals):
        if windows and start <= windows[-1]['end_frame']:
            windows[-1]['end_frame'] = max(end, windows[-1]['end_frame'])
        else:
            windows.append({'first_frame': start, 'end_frame': end})
    for i, window in enumerate(windows, 1):
        window['id'] = f'window_{i:03}'
        window['line_ids'] = [r['id'] for r in rows if
            r['start'] < source.get('video_start', 0)+window['end_frame']/fps and
            r['end'] > source.get('video_start', 0)+window['first_frame']/fps]
    return {'type': VERSION, 'source': source, 'script': f.script_signature(data),
            'roi': roi, 'requested_line_ids': sorted(wanted),
            'selected_line_ids': sorted(selected), 'windows': windows,
            'lines': [{k: r.get(k) for k in ('id', 'original', 'spoken_vi', 'start', 'end', 'caption_bbox')}
                      for r in rows if any(r['id'] in w['line_ids'] for w in windows)],
            'settings': {'ocr_scale': 1.5, 'det_limit_side_len': 2560,
                         'sample_step_frames': 1, 'reuse': False, 'min_confidence': .65},
            'total_frames_to_check': sum(w['end_frame']-w['first_frame'] for w in windows),
            'human_review_required': True}


def validate_plan(plan):
    if plan.get('type') != VERSION:
        raise ValueError('Unsupported recheck plan.')
    roi_checked(plan['roi'], plan['source'])
    if not plan.get('windows') or plan.get('settings', {}).get('sample_step_frames') != 1:
        raise ValueError('Invalid windows or sampling settings.')
    last, seen = -1, set()
    for w in plan['windows']:
        f.safe_id(w['id'])
        if (w['id'] in seen or type(w['first_frame']) is not int or type(w['end_frame']) is not int
                or not 0 <= w['first_frame'] < w['end_frame'] <= plan['source']['frames']
                or w['first_frame'] < last):
            raise ValueError('Invalid or overlapping frame windows.')
        seen.add(w['id'])
        last = w['end_frame']


def make_audit_plan(data, audit, roi, start, end):
    """Recheck a bounded source interval before an OCR job can be published."""
    audit = Path(audit).resolve()
    manifest = f.read_json(audit/'manifest.json')
    source = data['source']
    if manifest['source'] != source or manifest.get('probe_only'):
        raise ValueError('Audit belongs to another source or is only a probe.')
    if not all(math.isfinite(v) for v in (start, end)) or not 0 <= start < end <= source['duration']:
        raise ValueError('Invalid source interval.')
    if end-start > 20:
        raise ValueError('Audit recheck is limited to 20 seconds per plan.')
    fps = float(Fraction(source['fps']))
    offset = source.get('video_start', 0)
    first = max(0, math.floor((start-offset)*fps+1e-7))
    last = min(source['frames'], math.ceil((end-offset)*fps-1e-7))
    lines = [r for r in f.read_json(audit/'dialogue.candidates.json')['lines']
             if r['start'] < end and r['end'] > start]
    if not lines:
        raise ValueError('No existing caption candidates in this interval.')
    identity = {name: f.file_hash(audit/name) for name in
                ('manifest.json', 'paddle.timeline.json', 'dialogue.candidates.json')}
    plan = {'type': VERSION, 'source': source, 'script': f.digest(identity),
            'audit_evidence': {'directory': str(audit), 'hashes': identity},
            'roi': roi_checked(roi, source),
            'requested_line_ids': [r['id'] for r in lines],
            'selected_line_ids': [r['id'] for r in lines],
            'windows': [{'id': 'window_001', 'first_frame': first, 'end_frame': last,
                         'line_ids': [r['id'] for r in lines]}],
            'lines': lines, 'settings': {'ocr_scale': 1.5, 'det_limit_side_len': 2560,
                'sample_step_frames': 1, 'reuse': False, 'min_confidence': .65},
            'total_frames_to_check': last-first, 'human_review_required': True}
    validate_plan(plan)
    return plan


def caption_at_frame(detections, old_rows, source_width):
    boxes = [r['caption_bbox'] for r in old_rows if r.get('caption_bbox')]
    if not boxes:
        return None
    cy = statistics.median(b['y']+b['height']/2 for b in boxes)
    height = statistics.median(b['height'] for b in boxes)
    usable = [d for d in detections if HAN.search(d['text']) and not JAPANESE.search(d['text'])
              and d['confidence'] >= .65
              and abs(d['bbox']['y']+d['bbox']['height']/2-cy) <= .65*max(height, d['bbox']['height'])
              and .45*height <= d['bbox']['height'] <= 1.8*height]
    groups = []
    for d in sorted(usable, key=lambda d: d['bbox']['x']):
        b = d['bbox']
        match = next((g for g in groups if
            abs(g['bbox']['y']+g['bbox']['height']/2-b['y']-b['height']/2) <= .3*height
            and -.3*height <= b['x']-g['bbox']['x']-g['bbox']['width'] <= 1.2*height), None)
        if match is None:
            groups.append({'text': d['text'], 'bbox': dict(b), 'confidence': d['confidence']})
        else:
            match['text'] += ' '+d['text']
            match['bbox'] = union_bbox(match['bbox'], b)
            match['confidence'] = min(match['confidence'], d['confidence'])
    groups = [g for g in groups if abs(g['bbox']['x']+g['bbox']['width']/2-source_width/2) <= .08*source_width]
    # Multiple plausible lanes/objects are left unresolved rather than guessed.
    if len(groups) != 1:
        return None
    return groups[0]


def summarize_window(plan, window, frames):
    fps = float(Fraction(plan['source']['fps']))
    offset = plan['source'].get('video_start', 0)
    old = [r for r in plan['lines'] if r['id'] in window['line_ids']]
    references_in_crop = copy.deepcopy(old)
    x, y, width, height = plan['roi']
    for row in references_in_crop:
        box = row.get('caption_bbox')
        if box:
            left, top = max(x, box['x']), max(y, box['y'])
            right = min(x+width, box['x']+box['width'])
            bottom = min(y+height, box['y']+box['height'])
            row['caption_bbox'] = (dict(x=left, y=top, width=right-left, height=bottom-top)
                                   if right > left and bottom > top else None)
    runs = []
    for item in frames:
        frame = item['frame']
        time = offset+frame/fps
        references = [r for r in references_in_crop if r['start']-.4 <= time < r['end']+.4] or references_in_crop
        best = caption_at_frame(item['detections'], references, plan['source']['width'])
        if not best:
            continue
        if (runs and runs[-1]['end_frame'] == frame
                and caption_key(runs[-1]['text']) == caption_key(best['text'])
                and near_geometry({'caption_bbox': runs[-1]['bbox']}, {'caption_bbox': best['bbox']})):
            r = runs[-1]
            r['end_frame'] = frame+1
            r['evidence_frames'] += 1
            r['confidence'] = min(r['confidence'], best['confidence'])
            r['bbox'] = union_bbox(r['bbox'], best['bbox'])
        else:
            runs.append({**best, 'first_frame': frame, 'end_frame': frame+1, 'evidence_frames': 1})
    for r in runs:
        r['start'], r['end'] = offset+r['first_frame']/fps, offset+r['end_frame']/fps
        r['overlapping_line_ids'] = [x['id'] for x in old if x['start'] < r['end']-1e-6 and x['end'] > r['start']+1e-6]
        r['touches_window_edge'] = r['first_frame'] == window['first_frame'] or r['end_frame'] == window['end_frame']
        r['proposal'] = ('merge_candidate' if len(r['overlapping_line_ids']) > 1 else 'wording_or_timing_review')
        r['approved'] = False
    return {'window': window, 'old_lines': old, 'observed_runs': runs,
            'unmatched_line_ids': [x['id'] for x in old if not any(x['id'] in r['overlapping_line_ids'] for r in runs)],
            'note': 'Direct OCR evidence only. No gap bridging or fuzzy word replacement. '
                    'Review scene cuts, repeated speech and boundaries before applying any merge.'}


def validate_result(result, plan, window):
    return (result.get('plan_hash') == f.digest(plan) and result.get('window') == window
            and [r.get('frame') for r in result.get('frames', [])]
            == list(range(window['first_frame'], window['end_frame'])))


def write_review(folder, plan):
    reports = []
    for w in plan['windows']:
        result = f.read_json(folder/(w['id']+'.json'))
        if not validate_result(result, plan, w):
            raise ValueError('Window evidence is incomplete or belongs to another plan.')
        reports.append(summarize_window(plan, w, result['frames']))
    f.atomic_json(folder/'review.json', {'type': VERSION+'-review', 'plan_hash': f.digest(plan),
        'source': plan['source'], 'script': plan['script'], 'windows': reports,
        'human_review_required': True, 'applied': False})
    sections = []
    for report in reports:
        wid = report['window']['id']
        old = '\n'.join(f"{r['id']} {r['start']:.3f}-{r['end']:.3f}: {r['original']}" for r in report['old_lines'])
        new = '\n'.join(f"{r['start']:.3f}-{r['end']:.3f}: {r['text']} ({r['evidence_frames']} frames)"
                        for r in report['observed_runs'])
        pictures = ''.join(f'<img loading="lazy" src="{html.escape(p.name, quote=True)}">'
                           for p in sorted(folder.glob(wid+'.*.jpg')))
        sections.append(f'<section><h2>{wid}</h2><h3>Current dialogue</h3><pre>{html.escape(old)}</pre>'
                        f'<h3>Direct OCR runs</h3><pre>{html.escape(new)}</pre>{pictures}</section>')
    (folder/'review.html').write_text('<!doctype html><meta charset="utf-8"><title>Film OCR recheck</title>'
        '<style>body{font:16px sans-serif;margin:24px}pre{white-space:pre-wrap}img{max-width:100%}'
        'section{border-top:1px solid #999;margin-top:24px}</style><h1>OCR recheck: proposals only</h1>'
        '<p>Nothing applied to dialogue or takes. Inspect source images and timestamps.</p>'
        +''.join(sections), encoding='utf-8')


def worker(plan_path):
    # Load Paddle once for all windows in its already installed environment.
    import cv2
    from paddleocr import PaddleOCR
    plan_path = Path(plan_path).resolve()
    folder, plan = plan_path.parent, f.read_json(plan_path)
    validate_plan(plan)
    if f.file_hash(plan['source']['path']) != plan['source']['sha256']:
        raise ValueError('Source changed since the recheck was planned.')
    pending = []
    for w in plan['windows']:
        result_path = folder/(w['id']+'.json')
        if result_path.exists():
            if not validate_result(f.read_json(result_path), plan, w):
                raise ValueError('Existing evidence belongs to another plan; create a new plan directory.')
            f.log('Reusing completed '+w['id'])
        else:
            pending.append(w)
    if not pending:
        write_review(folder, plan)
        return
    models = {}
    for kind, relative in [('det', 'det/ch/ch_PP-OCRv4_det_infer'),
                           ('rec', 'rec/ch/ch_PP-OCRv4_rec_infer'),
                           ('cls', 'cls/ch_ppocr_mobile_v2.0_cls_infer')]:
        installed = Path.home()/'.paddleocr/whl'/relative
        ready = all((installed/n).is_file() for n in ('inference.pdmodel', 'inference.pdiparams'))
        models[kind+'_model_dir'] = str(installed if ready else f.ROOT/'models/paddleocr'/relative)
    engine = PaddleOCR(lang='ch', use_angle_cls=True, use_gpu=True, show_log=False,
                       det_limit_side_len=2560, ocr_version='PP-OCRv4', **models)
    cap = cv2.VideoCapture(plan['source']['path'])
    x, y, width, height = plan['roi']
    scale = plan['settings']['ocr_scale']
    try:
        for wi, w in enumerate(pending, 1):
            f.log(f"Recheck {wi}/{len(pending)} {w['id']}: frames {w['first_frame']}-{w['end_frame']-1}")
            cap.set(cv2.CAP_PROP_POS_FRAMES, w['first_frame'])
            if abs(cap.get(cv2.CAP_PROP_POS_FRAMES)-w['first_frame']) > .5:
                raise ValueError('Decoder did not seek to the requested source frame.')
            frames = []
            preview_frames = {round(w['first_frame']+i*(w['end_frame']-w['first_frame']-1)/4) for i in range(5)}
            for frame in range(w['first_frame'], w['end_frame']):
                ok, image = cap.read()
                if not ok or image.shape[:2] != (plan['source']['height'], plan['source']['width']):
                    raise ValueError(f'Cannot decode source frame {frame} at original geometry.')
                crop = image[y:y+height, x:x+width]
                resized = cv2.resize(crop, (round(width*scale), round(height*scale)))
                result = engine.ocr(resized, cls=True)
                detections = []
                for points, (text, confidence) in (result[0] or []) if result else []:
                    xs = [max(x, min(x+width, float(p[0])/scale+x)) for p in points]
                    ys = [max(y, min(y+height, float(p[1])/scale+y)) for p in points]
                    if max(xs) <= min(xs) or max(ys) <= min(ys):
                        continue
                    detections.append({'text': text, 'confidence': float(confidence),
                        'bbox': dict(x=min(xs), y=min(ys), width=max(xs)-min(xs), height=max(ys)-min(ys))})
                frames.append({'frame': frame, 'detections': detections})
                if frame in preview_frames:
                    ok, encoded = cv2.imencode('.jpg', crop, [cv2.IMWRITE_JPEG_QUALITY, 92])
                    if not ok:
                        raise ValueError('Cannot save source preview.')
                    (folder/f"{w['id']}.{frame:08d}.jpg").write_bytes(encoded.tobytes())
                if (frame-w['first_frame']+1) % 60 == 0:
                    f.log(f"{w['id']}: {frame-w['first_frame']+1}/{w['end_frame']-w['first_frame']} frames")
            f.atomic_json(folder/(w['id']+'.json'), {'plan_hash': f.digest(plan), 'window': w, 'frames': frames})
    finally:
        cap.release()
    write_review(folder, plan)
    f.log(f'Recheck ready: {folder / "review.html"}. No dialogue/take was modified.')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    prepare = sub.add_parser('plan')
    prepare.add_argument('--job', required=True)
    prepare.add_argument('--roi', type=int, nargs=4)
    prepare.add_argument('--line', action='append', dest='lines')
    prepare.add_argument('--padding', type=float, default=.6)
    audit_parser = sub.add_parser('audit-plan')
    audit_parser.add_argument('--job', required=True)
    audit_parser.add_argument('--audit-dir', required=True, type=Path)
    audit_parser.add_argument('--roi', required=True, type=int, nargs=4)
    audit_parser.add_argument('--start', required=True, type=float)
    audit_parser.add_argument('--end', required=True, type=float)
    audit_parser.add_argument('--run', action='store_true')
    audit_parser.add_argument('--ocr-python', default=str(DEFAULT_PYTHON))
    audit_parser.add_argument('--cuda-path', default='C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA/v11.8')
    for name in ('run', 'worker'):
        child = sub.add_parser(name)
        child.add_argument('--plan', required=True, type=Path)
        if name == 'run':
            child.add_argument('--ocr-python', default=str(DEFAULT_PYTHON))
            child.add_argument('--cuda-path', default='C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA/v11.8')
    args = p.parse_args()
    try:
        if args.command == 'audit-plan':
            root, data = f.load_job(args.job)
            if not args.audit_dir.resolve().is_relative_to(root.resolve()):
                raise ValueError('Audit must belong to this source job.')
            plan = make_audit_plan(data, args.audit_dir, args.roi, args.start, args.end)
            plan['job'] = args.job
            folder = root/('caption-recheck-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
            folder.mkdir()
            f.atomic_json(folder/'plan.json', plan)
            f.log(f"Audit recheck: {plan['total_frames_to_check']} frames. Plan: {folder/'plan.json'}")
            if args.run:
                run_paddle([args.ocr_python, '-B', '-X', 'utf8', str(Path(__file__).resolve()),
                            'worker', '--plan', str(folder/'plan.json')], args.cuda_path)
        elif args.command == 'plan':
            root, data = f.load_job(args.job)
            report = f.read_json(root/'render-timing-issues.json')
            plan = make_plan(data, report, roi=args.roi, line_ids=args.lines, padding=args.padding)
            plan['job'] = args.job
            folder = root/('ocr-recheck-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
            folder.mkdir()
            f.atomic_json(folder/'plan.json', plan)
            f.log(f"{len(plan['requested_line_ids'])} requested lines, {len(plan['windows'])} windows, "
                  f"{plan['total_frames_to_check']} frames ({plan['total_frames_to_check']/float(Fraction(data['source']['fps'])):.1f}s of video).")
            f.log(f'Plan: {folder / "plan.json"}')
        elif args.command == 'worker':
            worker(args.plan)
        else:
            plan = f.read_json(args.plan)
            validate_plan(plan)
            _, data = f.load_job(plan['job'])
            if plan.get('audit_evidence'):
                evidence = plan['audit_evidence']
                directory = Path(evidence['directory']).resolve()
                if not directory.is_relative_to(f.JOBS/plan['job']):
                    raise ValueError('Audit no longer belongs to this source job.')
                valid_revision = all(f.file_hash(directory/name) == digest
                    for name, digest in evidence['hashes'].items())
            else:
                valid_revision = f.script_signature(data) == plan['script']
            if data['source'] != plan['source'] or not valid_revision:
                raise ValueError('Dialogue/source changed since this plan. Create a new plan.')
            if not Path(args.ocr_python).is_file():
                raise ValueError('Paddle Python missing; supply --ocr-python.')
            run_paddle([args.ocr_python, '-B', '-X', 'utf8', str(Path(__file__).resolve()),
                        'worker', '--plan', str(args.plan.resolve())], args.cuda_path)
    except KeyboardInterrupt:
        p.exit(130, 'Recheck interrupted. Completed windows retained; rerun the same plan to resume.\n')
    except (OSError, ValueError, KeyError, TypeError) as exc:
        p.exit(2, f'Film OCR recheck failed: {exc}\n')


if __name__ == '__main__':
    main()
