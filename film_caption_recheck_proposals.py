"""Suggestions from bounded direct OCR evidence, always requiring UI approval."""
from fractions import Fraction
from pathlib import Path

import filmdub as f
from film_ocr import caption_key, same_lane
from film_ocr_recheck import summarize_window, validate_plan, validate_result


def from_evidence(data, plan, results):
    validate_plan(plan)
    if len(results) != len(plan['windows']):
        raise ValueError('Incomplete caption recheck windows.')
    if data['source'] != plan['source']:
        return []
    fps = float(Fraction(data['source']['fps']))
    proposals = []
    for window, result in zip(plan['windows'], results):
        if not validate_result(result, plan, window):
            raise ValueError('Incomplete or stale caption recheck evidence.')
        runs = summarize_window(plan, window, result['frames'])['observed_runs']
        keys = {caption_key(r['text']) for r in runs if len(caption_key(r['text'])) >= 6}
        for key in sorted(keys):
            matched = [r for r in runs if caption_key(r['text']) == key and r['confidence'] >= .9]
            groups = []
            for run in matched:
                if not groups or run['start'] - groups[-1][-1]['end'] > 2/fps + 1e-6:
                    groups.append([])
                groups[-1].append(run)
            for group in groups:
                start, end = group[0]['start'], group[-1]['end']
                count = sum(r['evidence_frames'] for r in group)
                if end-start < .4 or count < .9 * (end-start)*fps:
                    continue
                members = [r for r in f.spoken_rows(data) if r['start'] < end-1e-6 and r['end'] > start+1e-6]
                if len(members) < 2 or any(r['start'] < start-2/fps-1e-6 or r['end'] > end+2/fps+1e-6
                                         for r in members):
                    continue
                if any(r.get('source_review', {}).get('status') == 'manually_reviewed' for r in members):
                    continue
                if not all(r.get('caption_bbox') and same_lane(r['caption_bbox'], group[0]['bbox']) for r in members):
                    continue
                if not any(caption_key(r['original']) == key for r in members):
                    continue
                witness = max(group, key=lambda r: r['evidence_frames'])
                proposals.append({'ids': [r['id'] for r in members], 'original': witness['text'],
                    'start': start, 'end': end, 'evidence_frames': count,
                    'sampled_frames': round((end-start)*fps),
                    'reason': f'Direct narrow-crop OCR supports {count}/{round((end-start)*fps)} frames. '
                              'Review source text and exposure before merging.',
                    'recheck_proposal': True})
    return proposals


def audit_proposals(source_root, audit, data):
    result, seen = [], set()
    # Bounded scan; JSON only. Never launch inference from a UI state request.
    for path in sorted(source_root.glob('caption-recheck-*/plan.json'), reverse=True)[:5]:
        plan = f.read_json(path)
        evidence = plan.get('audit_evidence', {})
        if Path(evidence.get('directory', '')).resolve() != audit.resolve() or plan.get('source') != data['source']:
            continue
        if any(name not in ('manifest.json', 'paddle.timeline.json', 'dialogue.candidates.json')
               or not (audit/name).is_file() or f.file_hash(audit/name) != digest
               for name, digest in evidence.get('hashes', {}).items()):
            continue
        if len(evidence.get('hashes', {})) != 3:
            continue
        try:
            validate_plan(plan)
        except (ValueError, KeyError, TypeError):
            continue
        outputs = [path.parent/(w['id']+'.json') for w in plan['windows']]
        if not outputs or not all(p.is_file() for p in outputs):
            continue
        try:
            proposals = from_evidence(data, plan, [f.read_json(p) for p in outputs])
        except (ValueError, KeyError, TypeError):
            continue
        for proposal in proposals:
            key = tuple(proposal['ids'])
            if key not in seen:
                seen.add(key)
                result.append({**proposal, 'evidence_path': str(path.parent/'review.html')})
    return result
