"""Create reversible per-caption pacing previews from selected original WAVs."""
import argparse
import html
import math
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.parse import quote

import filmdub as f


def log_review_summary(entries, ceiling):
    failed = [e for e in entries if e['status'] == 'needs_review']
    if not failed:
        return
    f.log(f'PACING BLOCKED: {len(failed)} line(s); current --max-tempo {ceiling:g}x')
    for entry in failed:
        f.log(f"{entry['id']} [{entry['start']:.3f}-{entry['end']:.3f}s]: "
              f"WAV={entry['original_duration']:.3f}s; slot={entry['slot_seconds']:.3f}s; "
              f"minimum required={entry['required_tempo']:.6f}x; text={entry['text']!r}")
        f.log('  Reason: '+entry.get('issue', 'Review this take.'))
    required = max(e['required_tempo'] for e in failed)
    if required > ceiling:
        f.log(f'Duration-ratio lower bound for these lines: {required:.6f}x. '
              'Actual fitted WAV may need a slightly higher ceiling. '
              'Increasing the ceiling is not a listening-quality approval.')
    else:
        f.log('These failures are already within the duration-ratio ceiling; '
              'inspect the reasons above instead of assuming a higher tempo fixes them.')
    f.log('Retry with a NEW pacing name and your chosen --max-tempo; '
          'use the same ceiling and pacing name when rendering. Original WAVs are preserved.')


def load_plan(root, data, name, ceiling, profile='legacy', window_policy='following-gap'):
    folder = f.inside(root, 'pacing/' + f.safe_id(name))
    plan = f.read_json(folder/'pacing.json')
    expected_type = 'filmdub-pacing-v2' if profile == 'clear' else 'filmdub-pacing-v1'
    if plan.get('profile', 'legacy') != profile:
        raise ValueError('Pacing profile mismatch; create a new matching plan.')
    if profile == 'clear' and (window_policy != 'following-gap' or plan.get('timing_window') != window_policy
                               or plan.get('max_tempo') != ceiling):
        raise ValueError('Clear pacing window/ceiling mismatch; recreate the plan with matching settings.')
    if (plan.get('type') != expected_type or plan.get('script') != f.script_signature(data)
            or plan.get('source') != data['source']):
        raise ValueError('Pacing plan is stale; create a new pacing preview.')
    entries = plan['lines']
    rows = {r['id']: r for r in f.spoken_rows(data)}
    ordered = sorted(rows.values(), key=lambda r: (r['start'], r['end']))
    next_starts = {r['id']: ordered[i+1]['start'] if i+1 < len(ordered) else data['source']['duration']
                   for i, r in enumerate(ordered)}
    if len(entries) != len(rows) or {e['id'] for e in entries} != set(rows):
        raise ValueError('Pacing plan must cover every spoken ID exactly once.')
    result = {}
    for entry in entries:
        row = rows[entry['id']]
        if entry['take'] != row.get('chosen_take'):
            raise ValueError(f"{row['id']}: selected take changed after pacing.")
        record, path = f.checked_take(root, data, row, entry['take'])
        if record['sha256'] != entry['original_sha256']:
            raise ValueError(f"{row['id']}: original WAV changed after pacing.")
        if profile == 'clear':
            actual = f.duration(path)
            end = f.fitting_window_end(row, actual, next_starts[row['id']], 'following-gap')
            expected = {'start': row['start'], 'end': row['end'], 'window_end': end,
                        'next_start': next_starts[row['id']], 'original_duration': actual,
                        'slot_seconds': end-row['start']}
            if any(not math.isclose(entry.get(k, float('nan')), v, abs_tol=1/48000, rel_tol=0)
                   for k, v in expected.items()):
                raise ValueError(f"{row['id']}: clear pacing window/duration changed.")
        if entry['status'] not in ('unchanged', 'paced'):
            raise ValueError(f"{row['id']}: unresolved pacing issue; review pacing.json before render.")
        tempo = entry['tempo']
        if type(tempo) not in (int, float) or not math.isfinite(tempo) or not 1 <= tempo <= ceiling:
            raise ValueError(f"{row['id']}: pacing exceeds total render ceiling {ceiling}.")
        if entry['status'] == 'paced':
            preview = f.inside(folder, entry['preview'])
            if f.file_hash(preview) != entry['preview_sha256']:
                raise ValueError(f"{row['id']}: pacing preview changed.")
        result[row['id']] = tempo
    return result


def create(args):
    profile = getattr(args, 'pacing_profile', 'legacy')
    ceiling = f.pacing_ceiling(profile, args.max_tempo)
    root, data = f.load_job(args.job)
    f.audition_approved(data)
    final = f.inside(root, 'pacing/' + f.safe_id(args.name))
    if final.exists():
        raise ValueError('Pacing output exists; choose a new --name.')
    rows = sorted(f.spoken_rows(data), key=lambda r: (r['start'], r['end']))
    selected = []
    for i, row in enumerate(rows):
        if i and row['start'] < rows[i-1]['end']:
            raise ValueError('Overlapping turns need timing review before pacing.')
        record, path = f.checked_take(root, data, row, row.get('chosen_take'))
        selected.append((row, record, path))
    if not selected:
        raise ValueError('No selected spoken takes.')
    final.parent.mkdir(exist_ok=True)
    entries = []
    page = ['<!doctype html><meta charset="utf-8"><title>Pacing review</title>',
            '<style>body{font:16px system-ui;max-width:900px;margin:24px auto;padding:16px}'
            'section{border-top:1px solid #ccc;padding:12px 0}audio{width:100%}</style>',
            '<h1>Pacing review</h1>']
    with tempfile.TemporaryDirectory(dir=final.parent, prefix='pending-') as temp:
        out = Path(temp)
        for i, (row, record, path) in enumerate(selected):
            actual = f.duration(path)
            next_start = rows[i+1]['start'] if i+1 < len(rows) else data['source']['duration']
            window_end = f.fitting_window_end(row, actual, next_start, 'following-gap') if profile == 'clear' else row['end']
            slot = window_end-row['start']
            entry = {'id': row['id'], 'take': row['chosen_take'], 'start': row['start'],
                     'end': row['end'], 'text': row['spoken_vi'], 'slot_seconds': slot,
                     'original_sha256': record['sha256'], 'original_duration': actual,
                     'required_tempo': max(1.0, actual/slot), 'tempo': 1.0, 'duration': actual,
                     'status': 'unchanged'}
            if profile == 'clear':
                entry.update(window_end=window_end, next_start=next_start,
                             original_slot_seconds=row['end']-row['start'])
            if actual > slot + 1/48000:
                target = out/(row['id']+'.wav')
                try:
                    fitted = f.fit_audio(path, target, slot, 0, 'natural', ceiling)
                    entry.update(status='paced', tempo=fitted['tempo'], duration=fitted['duration'],
                                 preview=target.name, preview_sha256=f.file_hash(target))
                except ValueError as exc:
                    target.unlink(missing_ok=True)
                    entry.update(status='needs_review', issue=str(exc))
            entries.append(entry)
            page.append('<section><h2>'+html.escape(row['id'])+'</h2><p>'+html.escape(row['spoken_vi'])+'</p>')
            page.append('<p>'+html.escape(f"{actual:.3f}s / {slot:.3f}s; {entry['status']}; tempo {entry['tempo']:.3f}x")+'</p>')
            page.append('<p>Original</p><audio controls preload="none" src="'+
                        quote(os.path.relpath(path, final).replace('\\', '/'))+'"></audio>')
            if entry.get('preview'):
                page.append('<p>Paced</p><audio controls preload="none" src="'+quote(entry['preview'])+'"></audio>')
            if entry.get('issue'):
                page.append('<p>'+html.escape(entry['issue'])+'</p>')
            page.append('</section>')
            f.log(f"{row['id']}: {entry['status']} ({entry['required_tempo']:.3f}x required)")
        plan = {'type': 'filmdub-pacing-v1', 'source': data['source'],
                'script': f.script_signature(data), 'max_tempo': ceiling,
                'target': 'caption-slot-not-measured-source-speech', 'lines': entries}
        if profile == 'clear':
            plan.update(type='filmdub-pacing-v2', profile='clear', timing_window='following-gap',
                        target='following-gap-clear-from-original-wav')
        f.atomic_json(out/'pacing.json', plan)
        (out/'listen.html').write_text('\n'.join(page), encoding='utf-8')
        os.rename(out, final)
    f.log(f'Listen before rendering: {final / "listen.html"}')
    f.log('Original WAVs, selected takes and dialogue are unchanged. No OCR/ASR/TTS was run.')
    failures = sum(e['status'] == 'needs_review' for e in entries)
    f.log(f"Paced: {sum(e['status'] == 'paced' for e in entries)}; needs review: {failures}. "
          'Render uses this plan only with --pacing ' + args.name)
    log_review_summary(entries, ceiling)
    return failures


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--job', required=True)
    p.add_argument('--name', default='pace_v1')
    p.add_argument('--max-tempo', type=float, default=None)
    p.add_argument('--pacing-profile', choices=('legacy', 'clear'), default='legacy')
    args = p.parse_args()
    try:
        return 3 if create(args) else 0
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        p.exit(2, f'Pacing failed: {exc}\n')


if __name__ == '__main__':
    raise SystemExit(main())
