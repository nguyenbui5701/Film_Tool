"""Join asynchronous caption pieces using observed whole-text witnesses only."""
import copy


def recover(rows, fps):
    from film_ocr import caption_key, merge_caption_rows, same_lane

    rows = copy.deepcopy(rows)
    repairs = []
    slack = 2 / fps + 1e-6
    # Prefer a wide, long-lived whole observation over a detector's clipped box.
    seeds = sorted(rows, key=lambda r: (len(caption_key(r['original'])),
        r['caption_bbox']['width'], r['end'] - r['start']), reverse=True)
    for seed in seeds:
        if not any(seed is row for row in rows):
            continue
        text = caption_key(seed['original'])
        if len(text) < 6 or seed.get('ocr_confidence') != 'high':
            continue
        box = seed['caption_bbox']
        tolerance = max(8, .3 * box['height'])

        def spatial(row):
            b = row['caption_bbox']
            return (same_lane(box, b)
                and max(b['height'], box['height']) <= 1.5 * min(b['height'], box['height'])
                and b['x'] >= box['x'] - tolerance
                and b['x'] + b['width'] <= box['x'] + box['width'] + tolerance)

        matches = {}
        compatible = []
        for row in rows:
            key = caption_key(row['original'])
            if (not key or text.count(key) != 1 or not spatial(row)
                    or row.get('source_review', {}).get('status') == 'manually_reviewed'):
                continue
            pos = text.index(key)
            # A common name in another part of the image is not a caption part.
            b = row['caption_bbox']
            glyph = box['width'] / len(text)
            expected = box['x'] + (pos + len(key) / 2) * glyph
            if key != text and abs(b['x'] + b['width'] / 2 - expected) > max(2 * glyph, tolerance):
                continue
            matches[id(row)] = (pos, pos + len(key))
            compatible.append(row)

        episodes = []
        for row in sorted(compatible, key=lambda r: (r['start'], r['end'])):
            if not episodes or row['start'] > max(r['end'] for r in episodes[-1]) + slack:
                episodes.append([])
            episodes[-1].append(row)
        group = next((g for g in episodes if any(r is seed for r in g)), [])
        if len(group) < 2:
            continue
        start, end = min(r['start'] for r in group), max(r['end'] for r in group)
        member_ids = {id(r) for r in group}
        # Changed wording on the same row must remain a review, not be erased.
        if any(id(r) not in member_ids and spatial(r)
               and r['start'] < end - 1e-6 and r['end'] > start + 1e-6
               for r in rows):
            continue
        edges = sorted({r[k] for r in group for k in ('start', 'end')})
        covered_seconds, hole, valid = 0., 0., True
        for i, (a, b) in enumerate(zip(edges, edges[1:])):
            active = sorted((r for r in group if r['start'] <= a + 1e-6
                             and r['end'] >= b - 1e-6), key=lambda r: r['caption_bbox']['x'])
            spans = [matches[id(r)] for r in active]
            full = (0, len(text)) in spans
            if not full and spans:
                covered = set().union(*(set(range(x, y)) for x, y in spans))
                full = spans == sorted(spans) and len(covered) == len(text)
            if full:
                covered_seconds += b - a
                hole = 0.
            else:
                hole += b - a
                # Short internal detector dropouts are bounded; no extrapolated tail.
                if i in (0, len(edges) - 2) or hole > .3 + 1e-6 or (not active and b - a > slack):
                    valid = False
                    break
        if not valid or covered_seconds < .85 * (end - start):
            continue
        witnesses = [r for r in group if caption_key(r['original']) == text
                     and r.get('ocr_confidence') == 'high']
        witness = max(witnesses, key=lambda r: (r['end'] - r['start'], len(r['original'])))
        ordered = sorted(group, key=lambda r: (r['start'], r['caption_bbox']['x'], r['end']))
        merged = copy.deepcopy(ordered[0])
        for row in ordered[1:]:
            merge_caption_rows(merged, row)
        if all('id' in r for r in group):
            merged['id'] = min(group, key=lambda r: (r['start'], r['end'], r['id']))['id']
        merged['original'] = witness['original']
        merged['ocr_confidence'] = witness['ocr_confidence']
        merged['caption_witness_ids'] = list(dict.fromkeys(
            sid for r in witnesses for sid in r['ocr_segment_ids']))
        merged['caption_observations'] = [copy.deepcopy({k: r[k] for k in (
            'original', 'start', 'end', 'caption_bbox', 'ocr_segment_ids', 'ocr_raw_texts',
            'ocr_confidence', 'source_review') if k in r}) for r in ordered]
        merged.pop('hybrid_review', None)
        references = []
        for row in group:
            for reference in row.get('asr_references', []):
                if reference not in references:
                    references.append(copy.deepcopy(reference))
        if references:
            merged['asr_references'] = references
        merged['source_review'] = {'status': 'needs_review',
            'reason': 'Continuous caption recovered from exact OCR pieces and a whole-text witness. Check the source.'}
        repairs.append({'reason': 'continuous_full_caption_witness',
            'ocr_segment_ids': list(merged['ocr_segment_ids']),
            'witness_ids': merged['caption_witness_ids'], 'original': merged['original'],
            'start': start, 'end': end, 'observations': merged['caption_observations']})
        rows = [r for r in rows if id(r) not in member_ids] + [merged]
    return sorted(rows, key=lambda r: (r['start'], r['end'])), repairs
