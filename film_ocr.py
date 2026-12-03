"""Chinese subtitle ROI OCR using the existing Paddle pipeline read-only."""
import argparse
import copy
from fractions import Fraction
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

import filmdub as f

DEFAULT_TOOLS = Path(os.environ.get(
    'FILMDUB_PADDLE_TOOLS', Path(__file__).resolve().parent/'paddle_tools'))
DEFAULT_PYTHON = Path(os.environ.get(
    'FILMDUB_PADDLE_PYTHON',
    Path(__file__).resolve().parent/'.venvs'/'paddle'/'Scripts'/'python.exe'))
HAN = re.compile(r'[\u3400-\u9fff]')
JAPANESE = re.compile(r'[\u3040-\u30ff\uff66-\uff9f]')


def roi_checked(values, source):
    x, y, w, h = values
    if any(not isinstance(v, int) for v in values) or min(x, y) < 0 or min(w, h) <= 0:
        raise ValueError('ROI must be integer x y width height.')
    if x+w > source['width'] or y+h > source['height']:
        raise ValueError('Chinese ROI extends outside the source frame.')
    if any(v % 2 for v in values):
        raise ValueError('Use even ROI coordinates/sizes to avoid chroma crop rounding.')
    return list(values)


def source_bbox(box, roi):
    x, y, w, h = [float(box[k]) for k in ('x', 'y', 'width', 'height')]
    if not all(math.isfinite(v) for v in (x, y, w, h)) or min(w, h) <= 0:
        raise ValueError('Invalid OCR bbox.')
    if x < 0 or y < 0 or x+w > roi[2]+1 or y+h > roi[3]+1:
        raise ValueError('OCR bbox outside the crop; check coordinate mapping.')
    return {'x': x+roi[0], 'y': y+roi[1], 'width': w, 'height': h}


def normalized_text(text):
    # Chinese OCR often inserts artificial spaces between widely spaced glyphs.
    text = str(text).strip()
    return re.sub(r'(?<=[\u3400-\u9fff])[^\S\n]+(?=[\u3400-\u9fff])', '', text)


def union_bbox(a, b):
    x, y = min(a['x'], b['x']), min(a['y'], b['y'])
    return {'x': x, 'y': y, 'width': max(a['x']+a['width'], b['x']+b['width'])-x,
            'height': max(a['y']+a['height'], b['y']+b['height'])-y}


def intersects(a, b):
    return max(a['x'], b['x']) < min(a['x']+a['width'], b['x']+b['width']) and \
        max(a['y'], b['y']) < min(a['y']+a['height'], b['y']+b['height'])


def caption_key(text):
    return ''.join(c for c in text if c.isalnum())


def same_lane(a, b):
    overlap = min(a['y']+a['height'], b['y']+b['height'])-max(a['y'], b['y'])
    return overlap >= .65*min(a['height'], b['height'])


def merge_caption_rows(target, other):
    target['start'] = target['caption_start'] = min(target['start'], other['start'])
    target['end'] = target['caption_end'] = max(target['end'], other['end'])
    target['caption_bbox'] = union_bbox(target['caption_bbox'], other['caption_bbox'])
    target['ocr_segment_ids'].extend(other['ocr_segment_ids'])
    target['ocr_raw_texts'].extend(other['ocr_raw_texts'])
    if other.get('source_review'):
        if not target.get('source_review'):
            target['source_review'] = copy.deepcopy(other['source_review'])
        elif other['source_review'] != target['source_review']:
            target['source_review'].setdefault('additional_reviews', []).append(copy.deepcopy(other['source_review']))
            if other['source_review'].get('status') == 'needs_review':
                target['source_review']['status'] = 'needs_review'


def bracketed_caption_fragments(candidates, fps):
    """Recover asynchronous parts only between two identical full OCR witnesses."""
    rows = copy.deepcopy(candidates)
    repairs = []
    for left in sorted(list(rows), key=lambda r: r['start']):
        if left not in rows:
            continue
        text = caption_key(left['original'])
        if len(text) < 8 or left.get('ocr_confidence') != 'high':
            continue
        box = left['caption_bbox']
        tolerance = max(8, .25*box['height'])
        witnesses = sorted((r for r in rows if r is not left
            and caption_key(r['original']) == text and r.get('ocr_confidence') == 'high'
            and 0 <= r['start']-left['end'] <= 2
            and same_lane(box, r['caption_bbox'])
            and abs(box['x']-r['caption_bbox']['x']) <= tolerance
            and abs(box['x']+box['width']-r['caption_bbox']['x']-r['caption_bbox']['width']) <= tolerance),
            key=lambda r: r['start'])
        if not witnesses:
            continue
        right = witnesses[0]
        parts = [r for r in rows if r is not left and r is not right
                 and r['start'] < right['start']-1e-6 and r['end'] > left['end']+1e-6]
        if len(parts) < 2:
            continue
        matches, valid = {}, True
        for part in parts:
            pb = part['caption_bbox']
            key = caption_key(part['original'])
            if (part['start'] < left['end']-1e-6 or part['end'] > right['start']+1e-6
                    or not same_lane(box, pb) or pb['width'] > .8*box['width']
                    or pb['x'] < box['x']-tolerance
                    or pb['x']+pb['width'] > box['x']+box['width']+tolerance):
                valid = False
                break
            if len(key) >= 3 and text.count(key) == 1:
                pos = text.index(key)
                matches[id(part)] = (pos, pos+len(key))
            elif (len(key) >= 8 and text.startswith(key[:-1]) and key[-1] not in text
                  and abs(pb['x']-box['x']) <= tolerance):
                # A detector may include an incomplete next glyph at a split edge.
                matches[id(part)] = (0, len(key)-1)
            else:
                valid = False
                break
        if not valid:
            continue
        edges = sorted({left['end'], right['start']} |
                       {r[k] for r in parts for k in ('start', 'end')})
        for start, end in zip(edges, edges[1:]):
            active = [r for r in parts if r['start'] <= start+1e-6 and r['end'] >= end-1e-6]
            if len(active) < 2:
                valid = False
                break
            active.sort(key=lambda r: r['caption_bbox']['x'])
            spans = [matches[id(r)] for r in active]
            covered = set().union(*(set(range(a, b)) for a, b in spans))
            ab = active[0]['caption_bbox']
            for r in active[1:]:
                ab = union_bbox(ab, r['caption_bbox'])
            if (spans != sorted(spans) or min(covered) != 0 or max(covered) != len(text)-1
                    or len(covered)/len(text) < .8
                    or abs(ab['x']-box['x']) > tolerance
                    or abs(ab['x']+ab['width']-box['x']-box['width']) > tolerance):
                valid = False
                break
        if not valid:
            continue
        merged = copy.deepcopy(left)
        for part in sorted(parts+[right], key=lambda r: (r['start'], r['caption_bbox']['x'])):
            merge_caption_rows(merged, part)
        merged['caption_witness_ids'] = (left.get('caption_witness_ids', left['ocr_segment_ids'])
                                         + right.get('caption_witness_ids', right['ocr_segment_ids']))
        merged['source_review'] = {'status': 'needs_review',
            'reason': 'Asynchronous OCR fragments restored using identical full captions before/after. Verify the source image.'}
        repairs.append({'reason': 'bracketed_full_caption_witnesses',
            'ocr_segment_ids': list(merged['ocr_segment_ids']),
            'witness_ids': list(merged['caption_witness_ids']),
            'original': merged['original'], 'start': merged['start'], 'end': merged['end']})
        consumed = {id(r) for r in [left, right]+parts}
        rows = [r for r in rows if id(r) not in consumed]+[merged]
    # A merged run can itself be the left witness for the next split interval.
    if repairs:
        rows, more = bracketed_caption_fragments(rows, fps)
        repairs.extend(more)
    return rows, repairs


def canonical_captions(candidates, fps, *, recover_fragments=True):
    """Repair split/whole detections only with a nearby full-caption witness."""
    candidates, repairs = bracketed_caption_fragments(candidates, fps)
    groups = {}
    for row in candidates:
        interval = (round(row['start']*fps), round(row['end']*fps))
        groups.setdefault(interval, []).append(row)
    consolidated = []
    for group in groups.values():
        parts = sorted(group, key=lambda r: r['caption_bbox']['x'])
        joined = ''.join(caption_key(r['original']) for r in parts)
        adjacent = all(
            same_lane(a['caption_bbox'], b['caption_bbox'])
            and -.25*min(a['caption_bbox']['width'], b['caption_bbox']['width'])
            <= b['caption_bbox']['x']-a['caption_bbox']['x']-a['caption_bbox']['width']
            <= 2*max(a['caption_bbox']['height'], b['caption_bbox']['height'])
            for a, b in zip(parts, parts[1:]))
        box = copy.deepcopy(parts[0]['caption_bbox'])
        for part in parts[1:]:
            box = union_bbox(box, part['caption_bbox'])
        witnesses = []
        if len(parts) > 1 and adjacent:
            for full in candidates:
                fb = full['caption_bbox']
                if (full not in group and caption_key(full['original']) == joined
                        and max(full['start'], parts[0]['start'])
                        <= min(full['end'], parts[0]['end'])+2/fps+1e-6
                        and same_lane(box, fb)
                        and abs(box['x']-fb['x']) <= max(8, .25*fb['height'])
                        and abs(box['x']+box['width']-fb['x']-fb['width']) <= max(8, .25*fb['height'])):
                    witnesses.append(full)
        if witnesses:
            row = copy.deepcopy(parts[0])
            for part in parts[1:]:
                merge_caption_rows(row, part)
            witness = max(witnesses, key=lambda r: (r['end']-r['start'], len(r['original'])))
            row['original'] = witness['original']
            repairs.append({'reason': 'split_caption_with_full_witness',
                            'ocr_segment_ids': list(row['ocr_segment_ids']),
                            'witness_ids': list(witness['ocr_segment_ids'])})
            consolidated.append(row)
        else:
            consolidated.extend(copy.deepcopy(group))
    rows = []
    for row in sorted(consolidated, key=lambda r: (r['start'], r['end'])):
        prev = rows[-1] if rows else None
        if (prev and caption_key(row['original']) == caption_key(prev['original'])
                and row['start'] <= prev['end']+2/fps+1e-6
                and same_lane(row['caption_bbox'], prev['caption_bbox'])
                and intersects(row['caption_bbox'], prev['caption_bbox'])):
            if row['original'] != prev['original']:
                repairs.append({'reason': 'punctuation_variant',
                                'ocr_segment_ids': prev['ocr_segment_ids']+row['ocr_segment_ids']})
                # Retain observed punctuation (ellipsis/exclamation), never invent words.
                prev['original'] = max((prev['original'], row['original']), key=len)
            merge_caption_rows(prev, row)
        else:
            rows.append(row)
    if recover_fragments:
        from film_caption_witness import recover
        rows, continuous_repairs = recover(rows, fps)
        repairs.extend(continuous_repairs)
    return rows, repairs


def convert_timeline(raw, data, roi, expected_frames, *, asr_fallback=False, caption_layout='legacy', asr_assist='off', recover_fragments=True):
    """Keep caption intervals independent from ASR; never pretend OCR verifies speech."""
    source = data['source']
    roi_checked(roi, source)
    fps = float(Fraction(source['fps']))
    video = raw.get('video', {})
    if raw.get('type') != 'chinese-ocr-localization-timeline-v1' or raw.get('analysis', {}).get('partial'):
        raise ValueError('A complete Paddle timeline is required.')
    if ((video.get('width'), video.get('height')) != tuple(roi[2:])
            or video.get('total_frames') != expected_frames
            or abs(float(video.get('frame_rate', 0))-fps) > .001):
        raise ValueError('OCR video geometry/FPS/frame count does not match this crop.')
    candidates, rejected, boundary = [], [], []
    ids = set()
    for seg in raw.get('segments', []):
        sid = seg['id']
        if sid in ids:
            raise ValueError('Duplicate OCR segment ID.')
        ids.add(sid)
        text = normalized_text(seg['text'])
        if JAPANESE.search(text) or not HAN.search(text):
            rejected.append({'id': sid, 'text': text, 'reason': 'kana_or_no_chinese_characters'})
            continue
        first, last = seg['first_visible_frame'], seg['last_visible_frame']
        if not isinstance(first, int) or not isinstance(last, int) or not 0 <= first <= last < expected_frames:
            raise ValueError(f'{sid}: invalid absolute frame interval.')
        offset = source.get('video_start', 0)
        start, end = offset+first/fps, min(source['duration'], offset+(last+1)/fps)
        if not 0 <= start < end:
            raise ValueError(f'{sid}: invalid source time mapping.')
        box = source_bbox(seg.get('cover_bbox') or seg['text_bbox'], roi)
        candidates.append({'start': start, 'end': end, 'speaker': 'narrator',
            'original': text, 'spoken_vi': '', 'direction': '', 'kind': 'speech', 'dub': True,
            'chosen_take': None, 'transcript_source': 'paddle-chinese-roi',
            'caption_bbox': box, 'caption_start': start, 'caption_end': end,
            'ocr_segment_ids': [sid], 'ocr_raw_texts': [seg['text']],
            'ocr_confidence': seg.get('ocr_confidence', 'unknown'),
            'review_note': 'Chinese subtitle ROI, not verified audio alignment. Check wording and timing.'})
        text_box = seg.get('text_bbox')
        if text_box and (text_box['y'] <= 1 or text_box['y']+text_box['height'] >= roi[3]-1):
            boundary.append({'ocr_id': sid, 'start': start, 'end': end, 'text': text,
                             'reason': 'Text bbox touches crop boundary; check the uncropped source.'})
            candidates[-1]['source_review'] = {'status': 'needs_review',
                'reason': 'Possible vertically clipped subtitle. Check the full source before translating.'}
    from film_confirmed_lane import merge_rows
    candidates, lane_repairs = merge_rows(candidates, raw.get('_confirmed_caption_groups', []))
    layout_excluded, layout_repairs, layout_model = [], [], None
    if caption_layout == 'centered':
        from film_caption_cleanup import clean_centered_captions
        candidates, layout_excluded, layout_repairs, layout_model = clean_centered_captions(candidates, fps, source['width'])
    elif caption_layout != 'legacy':
        raise ValueError('Invalid caption layout.')
    rows, repairs = canonical_captions(candidates, fps, recover_fragments=recover_fragments)
    repairs = lane_repairs+layout_repairs+repairs
    if not rows:
        raise ValueError('No Chinese subtitle detected in this ROI. Review the crop/probe before proceeding.')
    unmatched, partial = [], []
    analysis_start = source.get('video_start', 0)
    analysis_end = min(source['duration'], analysis_start+expected_frames/fps)
    for asr in f.spoken_rows(data):
        start, end = max(asr['start'], analysis_start), min(asr['end'], analysis_end)
        if start >= end:
            continue
        overlaps = [(row, max(0, min(row['end'], asr['end'])-max(row['start'], asr['start']))) for row in rows]
        matched = [(row, seconds) for row, seconds in overlaps if seconds > 1/float(Fraction(source['fps']))]
        reference = {'id': asr['id'], 'start': asr['start'], 'end': asr['end'], 'text': asr['original']}
        if start != asr['start'] or end != asr['end']:
            reference['evaluated_interval'] = [start, end]
        for row, _ in matched:
            row.setdefault('asr_references', []).append(reference)
        if not matched:
            unmatched.append(reference)
        elif sum(seconds for _, seconds in matched) < .7*(end-start):
            partial.append(reference)
    if asr_fallback:
        for asr in unmatched:
            start, end = asr.get('evaluated_interval', [asr['start'], asr['end']])
            rows.append({'start': start, 'end': end, 'speaker': 'narrator',
                'original': asr['text'], 'spoken_vi': '', 'direction': '', 'kind': 'speech',
                'dub': True, 'chosen_take': None, 'transcript_source': 'asr-fallback',
                'asr_references': [asr],
                'review_note': 'No Chinese OCR match. Verify audio language and transcript before dubbing.'})
    rows.sort(key=lambda r: (r['start'], r['end']))
    overlaps = []
    for i, row in enumerate(rows, 1):
        row['id'] = f'line_{i:03}'
        if caption_layout == 'centered' and row['end']-row['start'] < .12:
            row.setdefault('source_review', {'status': 'needs_review',
                'reason': 'Very short subtitle exposure; verify wording and turn timing.'})
        for prev in rows[:i-1]:
            if row['start'] < prev['end']-.001:
                overlaps.append([prev['id'], row['id']])
    review = {'type': 'filmdub-ocr-review-v1', 'source_sha256': source['sha256'], 'roi': roi,
              'caption_count': len(rows), 'rejected': rejected, 'asr_unmatched': unmatched,
              'asr_reference_available': bool(f.spoken_rows(data)),
              'asr_partial_coverage': partial, 'overlapping_lines': overlaps,
              'caption_repairs': repairs, 'evaluated_interval': [analysis_start, analysis_end],
              'caption_layout': caption_layout, 'layout_model': layout_model,
              'excluded_from_dialogue': layout_excluded,
              'crop_boundary_candidates': boundary,
              'asr_fallback': asr_fallback, 'human_review_required': True,
              'note': 'ROI is the language boundary. Kanji-only Japanese cannot be excluded by Unicode alone. '
                      'Unmatched ASR is retained here, not silently assumed to be Chinese dialogue.'}
    if asr_assist == 'review':
        from film_hybrid_review import require_asr, analyze
        if asr_fallback:
            raise ValueError('Hybrid review never adds ASR-only dialogue; do not use --asr-fallback')
        require_asr(data)
        rows, review['hybrid'] = analyze(rows, data, source, [analysis_start, analysis_end])
    elif asr_assist != 'off':
        raise ValueError('Invalid ASR assist mode')
    from film_caption_review import warnings as caption_warnings
    review['caption_warnings'], review['speech_reference'] = caption_warnings(
        {'source': source, 'lines': rows}, data)
    return rows, review


def log_review(review):
    f.log(f"Captions: {review['caption_count']}; overlaps: {len(review['overlapping_lines'])}; "
          f"excluded for review: {len(review['excluded_from_dialogue'])}")
    recovered = sum(r.get('reason') == 'continuous_full_caption_witness'
                    for r in review.get('caption_repairs', []))
    if recovered:
        f.log(f'Recovered {recovered} continuous caption(s) from whole-text OCR witnesses; verify before translation.')
    if review.get('crop_boundary_candidates'):
        f.log(f"WARNING: {len(review['crop_boundary_candidates'])} raw text boxes touch the crop boundary. "
              'Inspect the uncropped source; merging cannot restore missing pixels/words.')


def write_hybrid_audit(audit, rows, data, review):
    if review.get('hybrid'):
        from film_hybrid_review import write_report
        draft = {**data, 'language': 'zh', 'lines': rows}
        write_report(audit/'hybrid-review.json', draft, review['hybrid'])


def paddle_command(python, script, video, output):
    return [str(python), '-B', str(script), str(video), '--output', str(output),
            '--tracking-mode', 'static', '--language', 'ch', '--sample-step-frames', '1',
            '--ocr-scale', '1.5', '--det-limit-side-len', '2560',
            '--max-line-width-ratio', '1.0', '--max-block-width-ratio', '1.0',
            '--no-small-text-roi-pass', '--no-suppress-composite-label-detections',
            '--no-suppress-tiny-ui-text', '--no-rotated-label-recovery',
            '--max-gap-frames', '2']


def run_paddle(command, cuda_path):
    env = os.environ.copy()
    env.update(PYTHONUTF8='1', PYTHONIOENCODING='utf-8', PYTHONDONTWRITEBYTECODE='1',
               PYTHONNOUSERSITE='1', CUDA_VISIBLE_DEVICES='0')
    env.pop('PYTHONPATH', None)
    env['PATH'] = str(Path(cuda_path)/'bin')+os.pathsep+env.get('PATH', '')
    env['CUDA_PATH'] = str(cuda_path)
    f.log('Paddle (read-only code): ' + subprocess.list2cmdline(command))
    process = subprocess.Popen(command, env=env, cwd=f.ROOT)
    start = time.monotonic()
    try:
        while True:
            try:
                code = process.wait(timeout=30)
                break
            except subprocess.TimeoutExpired:
                f.log(f'OCR still running: {time.monotonic()-start:.0f}s')
        if code:
            raise ValueError(f'Paddle failed ({code}); original ASR job unchanged.')
    except BaseException:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        raise


def publish_job(name, old_root, old_data, rows, review, audit):
    final = f.inside(f.JOBS, f.safe_id(name))
    if final.exists():
        raise ValueError('New job already exists; no overwrite allowed.')
    if review['overlapping_lines']:
        raise ValueError(f"OCR captions overlap: {review['overlapping_lines'][:5]}. Review {audit}; no new job published.")
    data = {'type': 'filmdub-dialogue-v1', 'source': copy.deepcopy(old_data['source']),
            'language': 'zh', 'source_mode': 'chinese-subtitle-ocr',
            'audio_language_reference': old_data.get('language'),
            'approved_script': None, 'approved_audition': None,
            'lines': rows, 'cast': {}, 'background': None,
            'ocr_provenance': {'audit_path': str(audit), 'roi': review['roi'],
                               'parent_job': old_root.name, 'human_review_required': True},
            'translation_context': {'note': 'All speaker IDs mean one narration voice, not detected character identity. '
                                           'Translate Chinese subtitles; ASR references may be wrong or another language.'}}
    f.use_single_narrator(data)
    f.validate_dialogue(data)
    with tempfile.TemporaryDirectory(dir=f.JOBS, prefix='ocr-job-') as temp:
        staging = Path(temp)
        shutil.copy2(old_root/'original.wav', staging/'original.wav')
        bg = old_data.get('background')
        if bg and bg.get('sha256'):
            bg_path = f.inside(old_root, bg['path'])
            if f.file_hash(bg_path) != bg['sha256']:
                raise ValueError('Parent background changed; cannot reuse its listening review.')
            shutil.copy2(bg_path, staging/'background.from-asr.wav')
            data['background'] = {**copy.deepcopy(bg), 'path': 'background.from-asr.wav'}
        if (old_root/'source_probe.json').exists():
            shutil.copy2(old_root/'source_probe.json', staging/'source_probe.json')
        f.atomic_json(staging/'dialogue.json', data)
        f.atomic_json(staging/'asr.reference.json', old_data)
        f.atomic_json(staging/'ocr-review.json', review)
        if review.get('hybrid'):
            from film_hybrid_review import write_report
            write_report(staging/'hybrid-review.json', data, review['hybrid'])
        f.review(staging, data)
        os.rename(staging, final)
    f.log(f'New OCR job: {final}. Review dialogue/ocr-review, then export a NEW translation request.')
    f.log('Old ASR job, translations, takes and renders are unchanged. Do not reuse old translations by ID.')


def crop_codec_options(storage='compact'):
    if storage == 'legacy':
        return ['-c:v', 'ffv1']
    if storage == 'compact':
        # Still lossless; no resize, FPS/pixel-format change or quantization.
        return ['-c:v', 'ffv1', '-level', '3', '-coder', '2', '-context', '1']
    raise ValueError('Unknown crop storage mode.')


def finish_crop_storage(audit, *, keep=False):
    """Called only after successful publication, never on OCR/convert failure."""
    audit = Path(audit).resolve()
    crop = audit/'chinese-roi.mkv'
    if crop.is_symlink() or crop.resolve().parent != audit:
        raise ValueError('Refusing to clean a crop outside its audit folder.')
    if not crop.is_file():
        return
    for name in ('paddle.timeline.json', 'dialogue.candidates.json', 'ocr-review.json'):
        if not (audit/name).is_file():
            raise ValueError('Crop cleanup requires completed OCR/review JSON; keeping the crop.')
    manifest = f.read_json(audit/'manifest.json')
    if manifest.get('probe_only'):
        return
    size = crop.stat().st_size
    if keep:
        f.log(f'Keeping lossless crop: {crop} ({size/1024**3:.2f} GiB).')
        return
    # Persist completion before deletion. Failure to remove a temporary video
    # must not turn an already published, valid OCR job into a failed run.
    manifest['crop_artifact'] = {'path': crop.name, 'bytes': size, 'status': 'cleanup_pending',
        'regenerable_from_source': True}
    try:
        f.atomic_json(audit/'manifest.json', manifest)
        crop.unlink()
        manifest['crop_artifact']['status'] = 'removed_after_success'
        f.atomic_json(audit/'manifest.json', manifest)
        f.log(f'Released {size/1024**3:.2f} GiB of temporary crop video. OCR JSON and source video retained.')
    except OSError as exc:
        f.log(f'Job is complete, but crop cleanup needs attention: {exc}')


def process(args):
    if getattr(args, 'review_only', False) and args.command != 'import':
        raise ValueError('--review-only is for reanalysis of an existing audit.')
    if getattr(args, 'caption_edits', None) and args.command != 'import':
        raise ValueError('--caption-edits is only valid for import of a reviewed audit.')
    old_root, data = f.load_job(args.job)
    from film_subtitle_style import lane_evidence
    confirmed_lane = lane_evidence(args, data['source'])
    roi = roi_checked(args.roi, data['source'])
    if getattr(args, 'asr_assist', 'off') == 'review':
        from film_hybrid_review import require_asr
        require_asr(data)
        if args.asr_fallback:
            raise ValueError('Hybrid review does not allow --asr-fallback')
    if args.command in ('run', 'import'):
        if not args.new_job or f.inside(f.JOBS, f.safe_id(args.new_job)).exists():
            raise ValueError('Supply an unused --new-job name, different from the ASR job.')
    if args.command == 'import':
        if not args.audit_dir:
            raise ValueError('Supply --audit-dir from a completed full OCR run.')
        audit = Path(args.audit_dir).resolve()
        if not audit.is_relative_to(old_root.resolve()):
            raise ValueError('Audit folder must belong to the source job.')
        manifest = f.read_json(audit/'manifest.json')
        if (manifest['source'] != data['source'] or manifest['roi'] != roi
                or manifest['probe_only'] or manifest['expected_frames'] != data['source']['frames']):
            raise ValueError('Audit belongs to another source/ROI or is only a probe.')
        from film_subtitle_style import filter_timeline
        raw, style = filter_timeline(f.read_json(audit/'paddle.timeline.json'), data, roi, audit, args)
        if getattr(args, 'review_only', False):
            f.log('Audit reanalysis complete. Review decisions before import; no job published.')
            return
        from film_ui_edits import legacy_candidate_patch, apply_candidate_edits, overlaps
        patch = f.read_json(args.caption_edits) if getattr(args, 'caption_edits', None) else None
        rows, review = convert_timeline(raw, data, roi,
                                       data['source']['frames'], asr_fallback=args.asr_fallback,
                                       caption_layout=getattr(args, 'caption_layout', 'legacy'),
                                       asr_assist=getattr(args, 'asr_assist', 'off'),
                                       recover_fragments=not legacy_candidate_patch(patch))
        if style:
            review['subtitle_style'] = style
        if getattr(args, 'caption_edits', None):
            rows = apply_candidate_edits(rows, data['source'], roi, raw, patch)
            review['overlapping_lines'] = overlaps({'lines': rows})
            review['caption_count'] = len(rows)
            review['manual_caption_edits'] = patch
            if legacy_candidate_patch(patch):
                review['caption_repairs'].extend({
                    'reason': 'continuous_full_caption_witness',
                    'ocr_segment_ids': row['ocr_segment_ids'],
                    'witness_ids': row['caption_witness_ids'], 'original': row['original'],
                    'start': row['start'], 'end': row['end'],
                    'observations': row['caption_observations']}
                    for row in rows if row.get('caption_observations'))
            if review.get('hybrid'):
                from film_hybrid_review import analyze
                rows, review['hybrid'] = analyze(rows, data, data['source'], review['evaluated_interval'])
            from film_caption_review import warnings as caption_warnings
            review['caption_warnings'], review['speech_reference'] = caption_warnings(
                {'source': data['source'], 'lines': rows}, data)
        f.atomic_json(audit/'dialogue.candidates.json', {'lines': rows})
        f.atomic_json(audit/'ocr-review.json', review)
        log_review(review)
        write_hybrid_audit(audit, rows, data, review)
        publish_job(args.new_job, old_root, data, rows, review, audit)
        finish_crop_storage(audit, keep=getattr(args, 'keep_crop_video', False))
        return
    python, script = Path(args.ocr_python), Path(args.ocr_tools)/'video_ocr_timeline_v4_smooth_fix3_no_flicker.py'
    if not python.is_file() or not script.is_file():
        raise ValueError('Paddle Python/script missing. Set --ocr-python/--ocr-tools; no installation is performed.')
    probe = f.probe(data['source']['path'])
    stream = next(s for s in probe['streams'] if s['codec_type'] == 'video')
    rotation = int(stream.get('tags', {}).get('rotate', 0)) or next(
        (int(s.get('rotation', 0)) for s in stream.get('side_data_list', []) if s.get('rotation')), 0)
    if rotation or Fraction(stream['avg_frame_rate']) != Fraction(stream['r_frame_rate']):
        raise ValueError('Rotated/VFR source needs explicit coordinate/timing review before ROI OCR.')
    fps = float(Fraction(data['source']['fps']))
    if not data['source'].get('frames'):
        raise ValueError('Source frame count is missing.')
    expected = data['source']['frames']
    if args.command == 'probe':
        if not math.isfinite(args.seconds) or args.seconds <= 0:
            raise ValueError('Probe seconds must be positive.')
        expected = min(expected, max(1, round(args.seconds*fps)))
    audit = Path(tempfile.mkdtemp(prefix='ocr-'+args.command+'-', dir=old_root))
    crop = audit/'chinese-roi.mkv'
    temporal = (confirmed_lane or {}).get('temporal_roi')
    if temporal and temporal['roi'] != roi:
        temporal = None  # An explicit manual ROI remains authoritative.
    temporal_path = None
    if temporal and temporal['windows']:
        from film_temporal_roi import filters
        temporal_path = audit/'temporal-roi-filter.txt'
        temporal_path.write_text(filters(temporal, expected), encoding='utf-8')
        f.atomic_json(audit/'temporal-roi.json', temporal)
        f.log(f"Temporal ROI: {len(temporal['windows'])} witnessed padding windows; "
              'uncovered frames keep the original ROI. Source video is unchanged.')
    f.atomic_json(audit/'manifest.json', {'source': data['source'], 'roi': roi,
        'expected_frames': expected, 'probe_only': args.command == 'probe',
        'crop_storage': getattr(args, 'crop_storage', 'compact'),
        'script_path': str(script), 'script_sha256': f.file_hash(script),
        'temporal_roi': temporal if temporal_path else None})
    f.log(f'Chinese-only ROI: {roi}; audit: {audit}')
    crop_filter = (['-filter_script:v', str(temporal_path)] if temporal_path else
                   ['-vf', f"crop={roi[2]}:{roi[3]}:{roi[0]}:{roi[1]},setpts=PTS-STARTPTS"])
    f.ffmpeg('-i', data['source']['path'], '-map', '0:v:0', '-an',
             *crop_filter,
             '-frames:v', str(expected), '-fps_mode', 'passthrough',
             *crop_codec_options(getattr(args, 'crop_storage', 'compact')), crop)
    raw_path = audit/'paddle.timeline.json'
    run_paddle(paddle_command(python, script, crop, raw_path), args.cuda_path)
    from film_subtitle_style import filter_timeline
    raw, style = filter_timeline(f.read_json(raw_path), data, roi, audit, args)
    rows, review = convert_timeline(raw, data, roi, expected, asr_fallback=args.asr_fallback,
                                   caption_layout=getattr(args, 'caption_layout', 'legacy'),
                                   asr_assist=getattr(args, 'asr_assist', 'off'))
    if style:
        review['subtitle_style'] = style
    if args.command == 'probe':
        # A short probe must not report the remainder of a full film as missing subtitles.
        stop = data['source'].get('video_start', 0)+expected/fps
        for key in ('asr_unmatched', 'asr_partial_coverage'):
            review[key] = [r for r in review[key] if r['start'] < stop]
        rows = [r for r in rows if r['start'] < stop]
        review['caption_count'] = len(rows)
    f.atomic_json(audit/'dialogue.candidates.json', {'lines': rows})
    f.atomic_json(audit/'ocr-review.json', review)
    log_review(review)
    write_hybrid_audit(audit, rows, data, review)
    f.log(f"Captions: {len(rows)}; rejected: {len(review['rejected'])}; unmatched ASR: {len(review['asr_unmatched'])}")
    if args.command == 'run':
        publish_job(args.new_job, old_root, data, rows, review, audit)
        finish_crop_storage(audit, keep=getattr(args, 'keep_crop_video', False))
    else:
        f.log(f'Probe ready: {audit}. No job/translation/render was replaced.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('probe', 'run', 'import'))
    parser.add_argument('--job', required=True)
    parser.add_argument('--new-job')
    parser.add_argument('--audit-dir', help='Import an existing full audit without running Paddle again.')
    parser.add_argument('--caption-edits', help='Reviewed, revision-bound candidate edits for import only.')
    parser.add_argument('--roi', type=int, nargs=4, required=True, metavar=('X', 'Y', 'W', 'H'))
    parser.add_argument('--seconds', type=float, default=45, help='Probe only: initial clip duration.')
    parser.add_argument('--crop-storage', choices=('compact', 'legacy'), default='compact',
                        help='Lossless FFV1 storage only; compact uses range coding/context 1.')
    parser.add_argument('--keep-crop-video', action='store_true',
                        help='Retain full lossless crop after success. Probe and failed runs always keep it.')
    parser.add_argument('--asr-fallback', action='store_true', help='Include unmatched ASR as flagged dialogue; off by default.')
    parser.add_argument('--asr-assist', choices=('off', 'review'), default='off',
                        help='OCR-led ASR comparison and reviewed repair proposals; no automatic edits.')
    parser.add_argument('--subtitle-filter', choices=('off', 'white-outline'), default='off',
                        help='Check source pixels and learned subtitle geometry; uncertain items require review.')
    parser.add_argument('--subtitle-decisions', help='Reviewed visual-filter decisions JSON for this exact OCR revision.')
    parser.add_argument('--subtitle-language-filter', choices=('off', 'confirmed-lane'), default='off')
    parser.add_argument('--subtitle-lane-confirmation', help='Reviewed lane confirmation beside subtitle-lanes.json.')
    parser.add_argument('--review-only', action='store_true', help='Regenerate audit review only; never publish a job.')
    parser.add_argument('--caption-layout', choices=('legacy', 'centered'), default='legacy',
                        help='Opt-in cleanup of strongly centered film subtitle rows; exclusions remain in review JSON.')
    parser.add_argument('--ocr-python', default=str(DEFAULT_PYTHON))
    parser.add_argument('--ocr-tools', default=str(DEFAULT_TOOLS))
    parser.add_argument('--cuda-path', default='C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA/v11.8')
    try:
        process(parser.parse_args())
    except KeyboardInterrupt:
        parser.exit(130, 'Film OCR interrupted; old job unchanged. Audit files retained.\n')
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f'Film OCR failed: {exc}\n')


if __name__ == '__main__':
    main()
