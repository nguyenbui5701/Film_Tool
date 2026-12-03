"""Preview and apply explicitly reviewed OCR repairs, retaining reusable TTS.

Repair decisions are data, not fuzzy automatic merges. Preview never modifies a job.
"""
import argparse
import copy
from datetime import datetime
from fractions import Fraction
import html
import math
from pathlib import Path
import shutil
import statistics

import filmdub as f


def repaired_dialogue(data, patch, review):
    if patch.get('type') != 'filmdub-ocr-repairs-v1':
        raise ValueError('Unsupported repair patch.')
    if patch['dialogue_digest'] != f.digest(data) or patch['review_digest'] != f.digest(review):
        raise ValueError('Dialogue/recheck changed. Review a new patch; nothing applied.')
    if review['source'] != data['source'] or review['script'] != f.script_signature(data):
        raise ValueError('Recheck evidence belongs to a different source/script.')
    old = {r['id']: r for r in data['lines']}
    windows = {w['window']['id']: w for w in review['windows']}
    fps, offset = float(Fraction(data['source']['fps'])), data['source'].get('video_start', 0)
    used, replacements, donors, changes = set(), {}, {}, []
    for op in patch['operations']:
        ids = op['ids']
        if not ids or len(ids) != len(set(ids)) or not set(ids) <= old.keys() or used.intersection(ids):
            raise ValueError('Missing, duplicate or reused line IDs in repair patch.')
        members = [old[i] for i in ids]
        if any(not r.get('dub', True) for r in members):
            raise ValueError('Repairs are for spoken subtitle rows only.')
        keep = op.get('keep_id', ids[0])
        if keep not in ids:
            raise ValueError('Keep an existing member ID; do not renumber unrelated lines.')
        window = windows[op['window_id']]['window']
        if not set(ids) <= set(window['line_ids']):
            raise ValueError('Every repaired line must occur in the referenced recheck window.')
        first, end = op['first_frame'], op['end_frame']
        if type(first) is not int or type(end) is not int or not 0 <= first < end <= data['source']['frames']:
            raise ValueError('Invalid repair frame interval.')
        start, stop = offset+first/fps, min(data['source']['duration'], offset+end/fps)
        lower = min(min(r['start'] for r in members), offset+window['first_frame']/fps)
        upper = max(max(r['end'] for r in members), offset+window['end_frame']/fps)
        if start < lower-1e-6 or stop > upper+1e-6:
            raise ValueError('Repair exceeds observed/original exposure; obtain a wider recheck.')
        if not op.get('reason') or not isinstance(op.get('original'), str) or not op['original'].strip():
            raise ValueError('Each repair needs observed wording and a review reason.')
        donor = op.get('translation_from', keep)
        if donor not in ids:
            raise ValueError('Translation donor must belong to this repaired group.')
        row = copy.deepcopy(old[keep])
        for key in ('spoken_vi', 'subtitle_vi', 'direction', 'speaker'):
            if key in old[donor]:
                row[key] = old[donor][key]
        if 'spoken_vi' in op:
            if not isinstance(op['spoken_vi'], str) or not op['spoken_vi'].strip():
                raise ValueError('Revised Vietnamese wording must be nonempty.')
            row['spoken_vi'] = row['subtitle_vi'] = op['spoken_vi']
        row.update(original=op['original'], start=start, end=stop, caption_start=start, caption_end=stop)
        observed = [r for r in windows[op['window_id']]['observed_runs']
                    if r['start'] < stop and r['end'] > start]
        matching = [r for r in observed if r['text'] == op['original']]
        boxes = [r['bbox'] for r in matching or observed if r.get('bbox')]
        if boxes:
            row['caption_bbox'] = {k: statistics.median(b[k] for b in boxes)
                                   for k in ('x', 'y', 'width', 'height')}
        for field in ('ocr_segment_ids', 'ocr_raw_texts'):
            row[field] = list(dict.fromkeys(v for member in members for v in member.get(field, [])))
        row['ocr_repair'] = {'previous_ids': ids, 'window_id': window['id'], 'reason': op['reason'],
                             'translation_from': donor, 'timing_note': op.get('timing_note', '')}
        row['source_review'] = {'status': 'needs_review', 'reason': op['reason'],
                                'timing_note': op.get('timing_note', '')}
        if row['spoken_vi'] != old[keep]['spoken_vi']:
            row['translation_review'] = {'needs_review': True, 'note': 'Revised wording after source-image review.'}
        row['chosen_take'] = None
        row.pop('hybrid_review', None)  # The old comparison describes pre-repair wording/timing.
        donors[keep] = donor
        replacements[keep] = row
        used.update(ids)
        changes.append({'id': keep, 'old_ids': ids, 'original': row['original'], 'spoken_vi': row['spoken_vi'],
                        'start': start, 'end': stop, 'old_slots': [r['end']-r['start'] for r in members],
                        'slot': stop-start, 'reason': op['reason'], 'timing_note': op.get('timing_note', '')})
    result = copy.deepcopy(data)
    result['lines'] = sorted([copy.deepcopy(r) for r in data['lines'] if r['id'] not in used]
                             +list(replacements.values()), key=lambda r: (r['start'], r['end']))
    active = sorted(f.spoken_rows(result), key=lambda r: r['start'])
    for a, b in zip(active, active[1:]):
        if a['end'] > b['start']+1e-6:
            raise ValueError(f"Repair overlaps another line: {a['id']}, {b['id']}")
    result['approved_script'] = result['approved_audition'] = None
    for r in result['lines']:
        for key in ('take_auto_selection', 'take_approval', 'take_review_approval'):
            r.pop(key, None)
    if 'translation_import' in result:
        result.setdefault('translation_import_history', []).append(result.pop('translation_import'))
    result.setdefault('ocr_repair_history', []).append({'patch_digest': f.digest(patch),
        'previous_script': f.script_signature(data), 'removed_ids': sorted(used-set(replacements)),
        'human_review_required': True})
    f.validate_dialogue(result)
    return result, donors, changes


def prepare_reuse(root, before, after, donors, catalog):
    """Reuse only an unchanged synthesis spec with a verified source WAV hash."""
    root = Path(root).resolve()
    catalog = copy.deepcopy(catalog)
    old_rows = {r['id']: r for r in before['lines']}
    transfers, pending = [], []
    for row in f.spoken_rows(after):
        donor = old_rows[donors.get(row['id'], row['id'])]
        record = catalog.get(donor.get('chosen_take'))
        cast = after['cast'].get(row['speaker'], {})
        spec = f.synthesis_spec(row, cast.get('engine', 'vieneu'), cast.get('voice', ''), 1)
        if not record or record.get('line_id') != donor['id'] or record['spec'] != spec:
            row['chosen_take'] = None
            pending.append(row['id'])
            continue
        source = f.inside(root, record['path'])
        if not source.is_file() or f.file_hash(source) != record['sha256']:
            raise ValueError(f"Missing or modified donor WAV: {donor['id']}")
        key = row['id']+'-'+f.digest(spec)[:20]
        target = f.inside(root, 'takes/'+key+'.wav')
        if target.exists() and f.file_hash(target) != record['sha256']:
            raise ValueError(f'Existing WAV differs; refusing overwrite: {key}')
        catalog[key] = {**copy.deepcopy(record), 'key': key, 'line_id': row['id'],
                        'path': str(target.relative_to(root)), 'reused_from': donor['id']}
        row['chosen_take'] = key
        if source != target and not target.exists():
            transfers.append((source, target))
    return catalog, transfers, pending


def estimate_timing(data, catalog, max_tempo):
    rows = sorted(f.spoken_rows(data), key=lambda r: r['start'])
    issues, pending = [], []
    for i, row in enumerate(rows):
        record = catalog.get(row.get('chosen_take'))
        if not record:
            pending.append(row['id'])
            continue
        actual = float(record['duration'])
        if not math.isfinite(actual) or actual <= 0:
            raise ValueError('Invalid cached take duration.')
        following = rows[i+1]['start'] if i+1 < len(rows) else data['source']['duration']
        end = f.fitting_window_end(row, actual, following, 'following-gap')
        issue = f.take_timing_issue(row, actual, following, window_end=end, max_tempo=max_tempo)
        if issue:
            issues.append(issue)
    return {'max_tempo': max_tempo, 'pending_tts': pending, 'remaining_estimated_issues': issues,
            'note': 'Estimates from verified cached WAV metadata; actual rendering must remeasure audio.'}


def write_preview(path, after, summary):
    f.atomic_json(path.with_name(path.stem+'.candidate.json'), after)
    f.atomic_json(path.with_name(path.stem+'.summary.json'), summary)
    esc = lambda value: html.escape(str(value))
    items = []
    for c in summary['changes']:
        items.append('<tr><td>'+esc(', '.join(c['old_ids']))+'<br>Keep: '+esc(c['id'])+'</td><td>'
                     +esc(c['original'])+'<br><strong>'+esc(c['spoken_vi'])+'</strong></td><td>'
                     +f"{c['start']:.3f} - {c['end']:.3f}<br>{c['slot']:.3f}s"+'</td><td>'
                     +esc(c['reason'])+'<br><strong>'+esc(c['timing_note'])+'</strong></td></tr>')
    path.with_suffix('.html').write_text('<!doctype html><meta charset="utf-8"><title>OCR repair preview</title>'
        '<style>body{font:16px sans-serif;margin:24px}table{border-collapse:collapse;width:100%}'
        'td,th{border:1px solid #bbb;padding:10px;text-align:left;vertical-align:top}</style>'
        '<h1>OCR repair preview: not applied</h1><p>Review wording, translation donor and timing before --reviewed. '
        'Existing WAVs are reused only when voice/text/direction match. Approvals will be cleared.</p>'
        +f"<p>Spoken lines: {summary['lines_before']} to {summary['lines_after']}. "
        +f"New TTS: {esc(', '.join(summary['pending_tts']))}. "
        +f"Timing estimate limit: {summary['max_tempo']}x. Pending TTS is not yet measured.</p>"
        +'<table><tr><th>Old / retained IDs</th><th>Source / Vietnamese</th><th>Timing</th><th>Evidence / caveat</th></tr>'
        +''.join(items)+'</table>', encoding='utf-8')


def commit(root, before, after, old_catalog, catalog, transfers, patch):
    # Check again immediately before publication; never overwrite concurrent edits.
    root = Path(root).resolve()
    if f.read_json(root/'dialogue.json') != before or f.records(root) != old_catalog:
        raise ValueError('Job changed during repair; nothing applied.')
    backup = root/('ocr-repair-backup-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    backup.mkdir()
    f.atomic_json(backup/'dialogue.json', before)
    f.atomic_json(backup/'takes.json', old_catalog)
    f.atomic_json(backup/'patch.json', patch)
    for source, target in transfers:
        target.parent.mkdir(exist_ok=True)
        # Exclusive creation: a new take may have appeared since preview.
        with source.open('rb') as src, target.open('xb') as dst:
            shutil.copyfileobj(src, dst)
        if f.file_hash(target) != catalog[target.stem]['sha256']:
            raise ValueError('WAV copy failed verification; job JSON unchanged.')
    try:
        f.atomic_json(root/'takes.json', catalog)
        f.atomic_json(root/'dialogue.json', after)
    except BaseException:
        f.atomic_json(root/'takes.json', old_catalog)
        f.atomic_json(root/'dialogue.json', before)
        raise
    return backup


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command', choices=('preview', 'apply'))
    p.add_argument('--job', required=True)
    p.add_argument('--patch', type=Path, required=True)
    p.add_argument('--reviewed', action='store_true', help='Confirm repair wording, donor choice and timing review.')
    p.add_argument('--max-tempo', type=float, default=1.6, help='Prediction only; never changes rendering settings.')
    args = p.parse_args()
    try:
        if args.command == 'apply' and not args.reviewed:
            raise ValueError('Inspect the preview first, then use --reviewed to apply.')
        f.validate_max_tempo(args.max_tempo)
        root, before = f.load_job(args.job)
        patch = f.read_json(args.patch)
        evidence = f.inside(root, patch['review_path'])
        after, donors, changes = repaired_dialogue(before, patch, f.read_json(evidence))
        old_catalog = f.records(root)
        catalog, transfers, pending = prepare_reuse(root, before, after, donors, old_catalog)
        prediction = estimate_timing(after, catalog, args.max_tempo)
        summary = {'type': 'filmdub-ocr-repair-preview-v1', 'changes': changes, **prediction,
                   'lines_before': len(f.spoken_rows(before)), 'lines_after': len(f.spoken_rows(after)),
                   'wav_copies': len(transfers), 'human_review_required': True}
        if args.command == 'preview':
            write_preview(args.patch, after, summary)
        else:
            backup = commit(root, before, after, old_catalog, catalog, transfers, patch)
            f.log(f'Applied with backup: {backup}')
            f.log('Approvals cleared. Review wording, then approve-audition and generate --for-review; unchanged WAVs remain cached.')
        f.log(f"{summary['lines_before']} -> {summary['lines_after']} spoken lines; "
              f"pending TTS: {pending}; estimated remaining issues: "
              f"{[x['id'] for x in prediction['remaining_estimated_issues']]}")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        p.exit(2, f'Film OCR repair failed: {exc}\n')


if __name__ == '__main__':
    main()
