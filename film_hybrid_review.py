"""OCR-led, opt-in ASR cross-check. All text/timing edits require human review."""
import argparse
import copy
from difflib import SequenceMatcher
from fractions import Fraction
import html
import math
from pathlib import Path
import unicodedata

import filmdub as f


def key(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text) if c.isalnum())


def similarity(a, b):
    return SequenceMatcher(None, key(a), key(b), autojunk=False).ratio()


def overlap(a, b):
    return max(0, min(a['end'], b['end'])-max(a['start'], b['start']))


def quality(row):
    q = row.get('asr_quality', {})
    return (isinstance(q.get('avg_logprob'), (int, float)) and q['avg_logprob'] >= -1
            and isinstance(q.get('no_speech_prob'), (int, float)) and q['no_speech_prob'] <= .6
            and isinstance(q.get('compression_ratio'), (int, float)) and q['compression_ratio'] <= 2.4)


def excerpt(asr, text):
    """Use a unique exact word-span when OCR is only part of an ASR sentence."""
    target, full = key(text), key(asr['original'])
    result = {'text': asr['original'], 'start': asr['start'], 'end': asr['end'], 'scope': 'segment'}
    words = asr.get('asr_words', [])
    tokens = ''.join(key(w['word']) for w in words)
    if len(target) < 4 or target == full or tokens != full or tokens.count(target) != 1:
        return result
    begin = tokens.index(target)
    stop, offset, chosen = begin+len(target), 0, []
    exact_start = exact_end = False
    for word in words:
        size = len(key(word['word']))
        if size and offset < stop and offset+size > begin:
            chosen.append(word)
            exact_start |= offset == begin
            exact_end |= offset+size == stop
        offset += size
    if (chosen and exact_start and exact_end
            and all(w.get('probability', 0) >= .65 and math.isfinite(w['start'])
                    and math.isfinite(w['end']) and asr['start'] <= w['start'] < w['end'] <= asr['end']+.05
                    for w in chosen)):
        result.update(text=''.join(w['word'] for w in chosen).strip(), start=chosen[0]['start'],
                      end=chosen[-1]['end'], scope='words')
    return result


def same_geometry(a, b):
    aa, bb = a.get('caption_bbox'), b.get('caption_bbox')
    if not aa or not bb:
        return False
    h = min(aa['height'], bb['height'])
    return (h > 0 and abs(aa['y']+aa['height']/2-bb['y']-bb['height']/2) <= .3*h
            and abs(aa['x']+aa['width']/2-bb['x']-bb['width']/2) <= .5*h
            and max(aa['height'], bb['height']) <= 1.5*h)


def analyze(rows, asr_data, source, interval=None):
    if asr_data['source'] != source:
        raise ValueError('ASR and OCR belong to different source videos')
    rows = copy.deepcopy(sorted(rows, key=lambda r: (r['start'], r['end'])))
    refs = f.spoken_rows(asr_data)
    if interval is not None:
        refs = [r for r in refs if r['start'] < interval[1] and r['end'] > interval[0]]
    language_ok = (asr_data.get('language') == 'zh' and
                   (asr_data.get('language_mode') == 'specified'
                    or (asr_data.get('language_probability') or 0) >= .65))
    entries, matches, used = [], {}, set()
    for row in rows:
        candidates = []
        for ref in refs:
            span = excerpt(ref, row['original'])
            gap = max(0, span['start']-row['end'], row['start']-span['end'])
            if gap > 1:
                continue
            score = similarity(row['original'], span['text'])
            if score < .45 and overlap(row, span) == 0:
                continue
            candidates.append({'asr_id': ref['id'], **span, 'similarity': score,
                               'quality_ok': quality(ref), 'gap_seconds': gap})
        candidates.sort(key=lambda x: (-x['similarity'], x['gap_seconds']))
        selected = candidates[0] if candidates else None
        unique = bool(selected and (len(candidates) == 1 or
                                   selected['similarity']-candidates[1]['similarity'] >= .15))
        strong = bool(language_ok and unique and selected['quality_ok']
                      and selected['similarity'] >= .8 and len(key(row['original'])) >= 4)
        flags = []
        if not language_ok:
            flags.append('asr_language_not_confirmed_chinese')
        if not selected:
            flags.append('no_asr_match')
        elif not strong:
            flags.append('ambiguous_or_weak_asr_match')
        if strong:
            used.add(selected['asr_id'])
            matches[row['id']] = selected
            if key(row['original']) != key(selected['text']):
                flags.append('text_disagreement')
            if max(abs(row['start']-selected['start']), abs(row['end']-selected['end'])) > .12:
                flags.append('timing_disagreement')
        entry = {'id': row['id'], 'ocr_text': row['original'], 'start': row['start'], 'end': row['end'],
                 'status': 'agreement' if strong and not flags else 'needs_review',
                 'flags': flags, 'candidates': candidates[:3]}
        entries.append(entry)
        row['hybrid_review'] = copy.deepcopy(entry)
    proposals = []
    # A shared ASR utterance can explain adjacent OCR variants, but this is
    # never sufficient permission to merge repeated speech automatically.
    groups = []
    for row in rows:
        match = matches.get(row['id'])
        prev = groups[-1][-1] if groups else None
        if (match and prev and matches.get(prev['id'], {}).get('asr_id') == match['asr_id']
                and matches[prev['id']]['start'] == match['start']
                and matches[prev['id']]['end'] == match['end']
                and -.001 <= row['start']-prev['end'] <= .5
                and similarity(prev['original'], row['original']) >= .75
                and same_geometry(prev, row)):
            groups[-1].append(row)
        else:
            groups.append([row])
    fps = float(Fraction(source['fps']))
    offset = source.get('video_start', 0)
    for group in groups:
        head, tail = group[0], group[-1]
        match = matches.get(head['id'])
        if not match:
            continue
        related = [r for r in rows if r['id'] not in {x['id'] for x in group}
                   and overlap(r, match) > 1/fps]
        shared = [r for r in rows if r['id'] not in {x['id'] for x in group}
                  and matches.get(r['id'], {}).get('asr_id') == match['asr_id']
                  and matches[r['id']]['start'] == match['start']]
        if related or shared:
            continue
        start, end = min(head['start'], match['start']), max(tail['end'], match['end'])
        if head['start']-start > 1 or end-tail['end'] > 1:
            continue  # A large offset needs a wider manual audio/image audit.
        # Keep all observed subtitle exposure; proposals may extend but never
        # trim it just because ASR estimated shorter speech.
        first = max(0, math.floor((start-offset)*fps+1e-6))
        last = min(source['frames'], math.ceil((end-offset)*fps-1e-6))
        start, end = offset+first/fps, min(source['duration'], offset+last/fps)
        before = next((r for r in reversed(rows) if r['end'] <= head['start'] and r not in group), None)
        after = next((r for r in rows if r['start'] >= tail['end'] and r not in group), None)
        if ((before and start < before['end']-1e-6) or (after and end > after['start']+1e-6)):
            continue
        changed_text = key(head['original']) != key(match['text'])
        changed_time = max(abs(start-head['start']), abs(end-tail['end'])) > .12
        if len(group) == 1 and not changed_text and not changed_time:
            continue
        proposals.append({'id': f'p{len(proposals)+1:03}', 'line_ids': [r['id'] for r in group],
            'suggested_original': match['text'] if changed_text else head['original'],
            'first_frame': first, 'end_frame': last, 'start': start, 'end': end,
            'asr_match': match, 'reason': 'ASR text/word timing supports a possible OCR repair; '
            'verify original audio AND subtitle images before applying.', 'human_review_required': True})
    partial = []
    for ref in refs:
        spans = sorted((m['start'], m['end']) for m in matches.values() if m['asr_id'] == ref['id'])
        covered, last = 0, ref['start']
        for start, end in spans:
            covered += max(0, min(end, ref['end'])-max(start, last, ref['start']))
            last = max(last, end)
        if spans and covered < .75*(ref['end']-ref['start']):
            partial.append({'id': ref['id'], 'text': ref['original'], 'start': ref['start'],
                            'end': ref['end'], 'matched_seconds': covered})
    report = {'type': 'filmdub-hybrid-review-v1', 'source': source, 'language_ok': language_ok,
              'asr_language': asr_data.get('language'), 'items': entries, 'proposals': proposals,
              'asr_partial_matches': partial,
              'asr_without_strong_ocr_match': [{'id': r['id'], 'text': r['original'],
                  'start': r['start'], 'end': r['end']} for r in refs if r['id'] not in used],
              'human_review_required': True, 'note': 'ASR is evidence, not ground truth. '
              'No ASR-only dialogue, source correction or timing edit was applied.'}
    return rows, report


def write_report(path, data, report):
    report = copy.deepcopy(report)
    report['script'] = f.script_signature(data)
    report['dialogue_digest'] = f.digest(data)
    f.atomic_json(path, report)
    esc = lambda x: html.escape(str(x))
    sections = []
    for row in report['items']:
        sections.append('<section><h2>'+esc(row['id'])+' | '+esc(row['status'])+'</h2><p>'
            +esc(row['ocr_text'])+f" | {row['start']:.3f}-{row['end']:.3f}s</p><p>"
            +esc(', '.join(row['flags']))+'</p>'+''.join('<p>ASR '+esc(c['asr_id'])+': '
            +esc(c['text'])+f" | {c['start']:.3f}-{c['end']:.3f}s | {c['scope']}"
            +f" | similarity {c['similarity']:.2f} | quality {c['quality_ok']}</p>" for c in row['candidates'])+'</section>')
    sections += ['<section><h2>'+esc(p['id'])+' | '+esc(', '.join(p['line_ids']))+'</h2><p>'
        +esc(p['suggested_original'])+f" | proposed {p['start']:.3f}-{p['end']:.3f}s</p><p>"
        +esc(p['reason'])+'</p></section>' for p in report['proposals']]
    sections += ['<p>ASR without strong OCR match (NOT added to speech): '+esc(r)+'</p>'
                 for r in report['asr_without_strong_ocr_match']]
    sections += ['<p>Partially matched ASR; review missing content (NOT added to speech): '+esc(r)+'</p>'
                 for r in report.get('asr_partial_matches', [])]
    path.with_suffix('.html').write_text('<!doctype html><meta charset="utf-8"><title>OCR + ASR review</title>'
        '<style>body{font:16px sans-serif;max-width:1100px;margin:24px auto}section{border-top:1px solid #aaa}</style>'
        '<h1>OCR + ASR: proposals only</h1><p>'+esc(report['note'])+'</p>'+''.join(sections), encoding='utf-8')
    f.log(f'Hybrid review: {path.with_suffix(".html")} | proposals={len(report["proposals"])}; '
          f'ASR without strong OCR match={len(report["asr_without_strong_ocr_match"])}')


def make_patch(data, report, proposal_id, review_path, spoken_vi=None):
    if (report.get('type') != 'filmdub-hybrid-review-v1' or report.get('source') != data['source']
            or report.get('dialogue_digest') != f.digest(data) or report.get('script') != f.script_signature(data)):
        raise ValueError('Hybrid review is stale or belongs to another job; analyze again')
    proposal = next((p for p in report['proposals'] if p['id'] == proposal_id), None)
    if not proposal:
        raise ValueError('Unknown proposal ID')
    translations = {f.line(data, i).get('spoken_vi', '') for i in proposal['line_ids']}
    if len(translations) > 1 and not spoken_vi:
        raise ValueError('Translations differ; supply --spoken-vi with the reviewed merged translation')
    # Compatible with the existing reviewed repair engine. There are NO new
    # OCR observations; the evidence is explicitly the ASR match in this report.
    evidence = copy.deepcopy(report)
    evidence['windows'] = [{'window': {'id': proposal_id, 'line_ids': proposal['line_ids'],
        'first_frame': proposal['first_frame'], 'end_frame': proposal['end_frame']},
        'observed_runs': [], 'asr_evidence': proposal['asr_match']}]
    patch = {'type': 'filmdub-ocr-repairs-v1', 'dialogue_digest': f.digest(data),
        'review_path': review_path, 'review_digest': f.digest(evidence), 'operations': [{
        'ids': proposal['line_ids'], 'window_id': proposal_id,
        'first_frame': proposal['first_frame'], 'end_frame': proposal['end_frame'],
        'original': proposal['suggested_original'], 'reason': proposal['reason'],
        'timing_note': 'ASR-derived proposal, not pixel-confirmed timing; manual audio/image review required.'}]}
    if spoken_vi is not None:
        if not spoken_vi.strip():
            raise ValueError('Reviewed translation must not be empty')
        patch['operations'][0]['spoken_vi'] = spoken_vi
    return evidence, patch


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command', choices=('analyze', 'propose'))
    p.add_argument('--job', required=True)
    p.add_argument('--asr-job')
    p.add_argument('--proposal')
    p.add_argument('--spoken-vi', help='Reviewed merged translation when existing lines differ')
    args = p.parse_args()
    try:
        root, data = f.load_job(args.job)
        path = root/'hybrid-review.json'
        if args.command == 'analyze':
            if not args.asr_job:
                raise ValueError('Supply --asr-job with a completed ASR source job')
            _, reference = f.load_job(args.asr_job)
            require_asr(reference)
            _, report = analyze(f.spoken_rows(data), reference, data['source'])
            write_report(path, data, report)
        else:
            report = f.read_json(path)
            pid = f.safe_id(args.proposal or '')
            relative = f'hybrid-{pid}.evidence.json'
            evidence, patch = make_patch(data, report, pid, relative, args.spoken_vi)
            target = root/f'hybrid-{pid}.patch.json'
            if target.exists() or (root/relative).exists():
                raise ValueError('Proposal files exist; preserve them and choose a new copy/job for another revision')
            f.atomic_json(root/relative, evidence)
            f.atomic_json(target, patch)
            f.log(f'Proposal only, not applied: {target}. Use run_film_ocr_repairs.cmd preview/apply.')
    except (ValueError, OSError, KeyError, TypeError) as exc:
        p.exit(2, f'Hybrid review failed: {exc}\n')


def require_asr(data):
    provenance = data.get('asr_provenance', {})
    if provenance and (not provenance.get('complete') or
                       provenance.get('source_sha256') != data['source']['sha256']):
        raise ValueError('ASR provenance is incomplete or belongs to another source')
    if not f.spoken_rows(data) and not provenance.get('complete'):
        raise ValueError('ASR reference is missing. Run the asr workflow stage or run.cmd transcribe on the source job first.')
    if data.get('source_mode') == 'chinese-subtitle-ocr':
        raise ValueError('ASR reference must be the source ASR job, not the OCR dialogue job')


if __name__ == '__main__':
    main()
