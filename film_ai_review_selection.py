"""Select warnings without discarding the unreviewed, deterministic captions."""
import copy
from fractions import Fraction

import filmdub as f


def select(ctx, items, groups):
    from film_ai_review import raw_row
    from film_ocr import convert_timeline, HAN, JAPANESE
    from film_subtitle_style import apply_decisions
    from film_caption_review import warnings
    from film_caption_fragments import find_fragments

    source = ctx['parent']['source']
    filtered, _, _ = apply_decisions(ctx['raw'], ctx['report'],
        {'signature': ctx['report']['signature'], 'decisions': ctx['decisions']})
    rows, review = [], {}
    if any(HAN.search(s['text']) and not JAPANESE.search(s['text']) for s in filtered['segments']):
        rows, review = convert_timeline(filtered, ctx['parent'], ctx['manifest']['roi'], source['frames'],
            caption_layout=ctx['config'].get('caption_layout', 'legacy'),
            asr_assist=ctx['config'].get('asr_assist', 'off'))
    represented = {sid for row in rows for sid in row['ocr_segment_ids']}
    reasons = {}

    def flag(ids, reason):
        for sid in ids:
            reasons.setdefault(sid, set()).add(reason)

    for item in items:
        sid = item['id']
        if item['classification'] in ('review', 'uncertain'):
            flag([sid], 'classification_review')
        if item.get('confidence') in ('low', 'medium'):
            flag([sid], 'ocr_confidence')
        if sid not in represented:
            rows.append(raw_row(item, source))
            if item['classification'] == 'subtitle':
                flag([sid], 'not_retained_by_caption_converter')
    for i, row in enumerate(rows):
        row['id'] = 'candidate_'+str(i)
    data = {'source': source, 'lines': rows}
    by_id = {r['id']: r for r in rows}
    issues, speech_status = warnings(data, ctx['parent'])
    for issue in issues:
        flag(by_id[issue['id']]['ocr_segment_ids'], issue['code'])
    for pair in find_fragments(data):
        flag([sid for rid in pair['ids'] for sid in by_id[rid]['ocr_segment_ids']], 'repeated_caption')
    spoken = sorted(f.spoken_rows(data), key=lambda r: r['start'])
    for i, row in enumerate(spoken):
        for following in spoken[i+1:]:
            if following['start'] >= row['end']-.001:
                break
            flag(row['ocr_segment_ids']+following['ocr_segment_ids'], 'caption_overlap')
        if row['end']-row['start'] < max(.12, 2/float(Fraction(source['fps']))):
            flag(row['ocr_segment_ids'], 'short_caption')
    # Never cut a canonical caption or a protected manual edit in half.
    units = [[r['id'] for r in g] for g in groups]
    units += [r['ocr_segment_ids'] for r in rows+ctx['protected']]
    selected = set(reasons)
    while True:
        expanded = selected | {sid for unit in units if selected.intersection(unit) for sid in unit}
        if expanded == selected:
            break
        selected = expanded
    inherited = []
    for row in rows:
        if selected.intersection(row['ocr_segment_ids']):
            continue
        row = copy.deepcopy(row)
        row.pop('id', None)
        row['ai_review_passthrough'] = True
        inherited.append(row)
    return selected, inherited, {
        'scope': 'warnings', 'total_ids': len(items), 'selected_ids': len(selected),
        'warning_ids': len(reasons), 'related_ids': len(selected-set(reasons)),
        'inherited_ids': len(items)-len(selected), 'inherited_captions': len(inherited),
        'reasons': {sid: sorted(value) for sid, value in reasons.items()},
        'speech_reference': speech_status,
        'caption_repairs': review.get('caption_repairs', []),
    }
