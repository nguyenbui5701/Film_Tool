"""Warn about possible OCR splits; preview/apply human-reviewed manual merges."""
import argparse
import copy
from datetime import datetime
import math
from pathlib import Path
import re
import unicodedata

import filmdub as f


def text_key(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text or ''))


def warning_key(text):
    text = text_key(text)
    result = []
    for i, char in enumerate(text):
        if char in '.,' and (
                (i and text[i-1].isdigit()) or (i+1 < len(text) and text[i+1].isdigit())):
            result.append(char)
        elif char not in '\u3002\u3001\u2026!?.,;:\u201c\u201d\u2018\u2019':
            result.append(char)
    return ''.join(result)


def find_fragments(data):
    rows = sorted(f.spoken_rows(data), key=lambda r: (r['start'], r['end']))
    suggestions = []
    for a, b in zip(rows, rows[1:]):
        gap = b['start']-a['end']
        if (not warning_key(a['original']) or warning_key(a['original']) != warning_key(b['original'])
                or a['speaker'] != b['speaker'] or gap > .35):
            continue
        aa, bb = a.get('caption_bbox'), b.get('caption_bbox')
        if not aa or not bb:
            continue
        h = min(aa['height'], bb['height'])
        if h <= 0:
            continue
        if (abs(aa['x']+aa['width']/2-bb['x']-bb['width']/2) > max(12, .35*h)
                or abs(aa['y']+aa['height']/2-bb['y']-bb['height']/2) > .3*h
                or max(aa['height'], bb['height'])/h > 1.5):
            continue
        suggestions.append({'ids': [a['id'], b['id']], 'source_text': a['original'],
            'start': a['start'], 'end': b['end'], 'gap_seconds': max(0, gap),
            'slot_seconds': [a['end']-a['start'], b['end']-b['start']],
            'same_translation': a.get('spoken_vi') == b.get('spoken_vi'),
            'reason': 'Nearby repeated text with similar geometry (ignoring spacing and sentence punctuation); '
                      'inspect the video for one continuous subtitle versus repeated speech.'})
    return suggestions


def write_warnings(root, data):
    items = find_fragments(data)
    path = Path(root)/'caption-fragments.json'
    f.atomic_json(path, {'type': 'filmdub-caption-fragments-v1', 'script': f.script_signature(data),
                        'human_review_required': True, 'suggestions': items})
    from film_caption_review import warnings, load_asr_reference
    issues, speech_status = warnings(data, load_asr_reference(data))
    f.atomic_json(Path(root)/'caption-review.json', {'type': 'filmdub-caption-review-v1',
        'script': f.script_signature(data), 'issues': issues, 'speech_reference': speech_status})
    audio_ids = [r['id'] for r in issues if r['code'] == 'ocr_without_speech_reference']
    if audio_ids:
        f.log(f'WARNING: {len(audio_ids)} OCR caption(s) have no nearby ASR speech reference: '
              + ', '.join(audio_ids[:12])+'. Listen before classifying; ASR can miss speech.')
    if items:
        f.log(f'WARNING: {len(items)} possible split-caption pair(s): '
              + '; '.join('/'.join(r['ids']) for r in items[:10]))
        f.log(f'Review {path}. Do not merge repeated speech automatically. '
              'Use run_caption_fragments.cmd preview to prepare a manual merge.')
    return items


def merged_dialogue(data, patch):
    if patch.get('type') != 'filmdub-manual-caption-merge-v1' or patch.get('dialogue_digest') != f.digest(data):
        raise ValueError('Unsupported or stale merge patch; preview again after dialogue changes')
    ids = patch['ids']
    rows = sorted(f.spoken_rows(data), key=lambda r: (r['start'], r['end']))
    positions = [i for i, r in enumerate(rows) if r['id'] in ids]
    if (len(ids) < 2 or len(ids) != len(set(ids)) or len(positions) != len(ids)
            or positions != list(range(positions[0], positions[-1]+1))):
        raise ValueError('Choose at least two consecutive spoken line IDs, without duplicates')
    members = [rows[i] for i in positions]
    keep = members[0]['id']
    if len({r['speaker'] for r in members}) != 1:
        raise ValueError('Cannot merge different speakers')
    if len({text_key(r['original']) for r in members}) != 1:
        raise ValueError('This tool merges repeated source text only; use reviewed OCR repairs for changed wording')
    if len({r.get('spoken_vi', '') for r in members}) != 1 and not patch.get('spoken_vi'):
        raise ValueError('Translations differ: supply --spoken-vi for the merged sentence')
    start, end = patch['start'], patch['end']
    if (isinstance(start, bool) or isinstance(end, bool) or not math.isfinite(start)
            or not math.isfinite(end) or not 0 <= start < end <= data['source']['duration']):
        raise ValueError('Invalid merged start/end in seconds')
    if not isinstance(patch.get('reason'), str) or not patch['reason'].strip():
        raise ValueError('A manual review reason is required')
    merged = copy.deepcopy(members[0])
    merged.update(start=start, end=end, caption_start=start, caption_end=end)
    if patch.get('spoken_vi') is not None:
        if not isinstance(patch['spoken_vi'], str) or not patch['spoken_vi'].strip():
            raise ValueError('Merged Vietnamese wording must not be empty')
        merged['spoken_vi'] = merged['subtitle_vi'] = patch['spoken_vi']
    for key in ('ocr_segment_ids', 'ocr_raw_texts'):
        merged[key] = list(dict.fromkeys(v for row in members for v in row.get(key, [])))
    merged['source_review'] = {'status': 'manual_merge', 'reason': patch['reason'],
                              'previous_ids': [r['id'] for r in members]}
    after = copy.deepcopy(data)
    after['lines'] = sorted([r for r in after['lines'] if r['id'] not in ids]+[merged],
                            key=lambda r: (r['start'], r['end']))
    active = sorted(f.spoken_rows(after), key=lambda r: r['start'])
    for a, b in zip(active, active[1:]):
        if a['end'] > b['start']+1e-6:
            raise ValueError(f"Merged interval overlaps {a['id']} / {b['id']}")
    after['approved_script'] = after['approved_audition'] = None
    for row in after['lines']:
        for key in ('take_auto_selection', 'take_review_approval', 'take_approval'):
            row.pop(key, None)
    if 'translation_import' in after:
        after.setdefault('translation_import_history', []).append(after.pop('translation_import'))
    after.setdefault('manual_caption_merge_history', []).append(copy.deepcopy(patch))
    f.validate_dialogue(after)
    change = {'id': keep, 'old_ids': [r['id'] for r in members], 'original': merged['original'],
              'spoken_vi': merged['spoken_vi'], 'start': start, 'end': end, 'slot': end-start,
              'reason': patch['reason'], 'timing_note': 'Manual proposal; watch the source before applying.'}
    return after, {keep: keep}, [change]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command', choices=('scan', 'preview', 'apply'))
    p.add_argument('--job', required=True)
    p.add_argument('--line', action='append', default=[])
    p.add_argument('--start', type=float, help='Absolute seconds, after video review')
    p.add_argument('--end', type=float, help='Absolute exclusive end in seconds, after video review')
    p.add_argument('--spoken-vi')
    p.add_argument('--reason', default='Manual review of adjacent repeated subtitle fragments')
    p.add_argument('--patch', type=Path)
    p.add_argument('--reviewed', action='store_true')
    p.add_argument('--max-tempo', type=float, default=f.DEFAULT_MAX_TEMPO)
    args = p.parse_args()
    try:
        root, data = f.load_job(args.job)
        if args.command == 'scan':
            write_warnings(root, data)
            return
        f.validate_max_tempo(args.max_tempo)
        if args.command == 'apply':
            if not args.reviewed or not args.patch:
                raise ValueError('Apply requires --patch and --reviewed after previewing source/timing')
            if args.line or args.start is not None or args.end is not None or args.spoken_vi is not None:
                raise ValueError('Apply uses the reviewed patch; use preview to change its values')
            path = args.patch
            patch = f.read_json(path)
        else:
            members = [f.line(data, i) for i in args.line]
            if len(members) < 2:
                raise ValueError('Supply --line at least twice')
            directory = root/('caption-merge-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
            directory.mkdir()
            path = directory/'merge.json'
            patch = {'type': 'filmdub-manual-caption-merge-v1', 'dialogue_digest': f.digest(data),
                     'ids': args.line, 'reason': args.reason,
                     'start': args.start if args.start is not None else min(r['start'] for r in members),
                     'end': args.end if args.end is not None else max(r['end'] for r in members)}
            if args.spoken_vi is not None:
                patch['spoken_vi'] = args.spoken_vi
        after, donors, changes = merged_dialogue(data, patch)
        from film_ocr_repairs import prepare_reuse, estimate_timing, write_preview, commit
        old_catalog = f.records(root)
        catalog, transfers, pending = prepare_reuse(root, data, after, donors, old_catalog)
        summary = {**estimate_timing(after, catalog, args.max_tempo), 'changes': changes,
                   'lines_before': len(f.spoken_rows(data)), 'lines_after': len(f.spoken_rows(after)),
                   'pending_tts': pending, 'wav_copies': len(transfers)}
        if args.command == 'preview':
            f.atomic_json(path, patch)
            write_preview(path, after, summary)
            f.log(f'Merge preview (not applied): {path.with_suffix(".html")}')
            f.log(f'Patch for apply: {path}')
        else:
            backup = commit(root, data, after, old_catalog, catalog, transfers, patch)
            f.log(f'Merge applied; backup: {backup}')
            f.log('Run approve-audition and generate --for-review to refresh selections; unchanged takes are cached.')
        f.log(f'{summary["lines_before"]} -> {summary["lines_after"]} lines; new TTS: {pending}')
        f.log('Remaining timing issues: '+str([x['id'] for x in summary['remaining_estimated_issues']]))
    except (OSError, ValueError, KeyError, TypeError, StopIteration) as exc:
        p.exit(2, f'Caption merge failed: {exc}\n')


if __name__ == '__main__':
    main()
