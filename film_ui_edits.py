"""Reviewed UI edits. Raw OCR and existing CLI defaults remain untouched."""
import copy
import math
from fractions import Fraction

import filmdub as f

EDIT_FIELDS = {'original', 'spoken_vi', 'subtitle_vi', 'start', 'end', 'dub', 'kind'}


def overlaps(data):
    rows = sorted(f.spoken_rows(data), key=lambda r: (r['start'], r['end']))
    return [[a['id'], b['id']] for i, b in enumerate(rows) for a in rows[:i]
            if a['end'] > b['start'] + .001]


def invalidate(data):
    data['approved_script'] = data['approved_audition'] = None
    if data.get('ai_review'):
        data['ai_review']['final_approval'] = None
    for row in data['lines']:
        for key in ('take_auto_selection', 'take_review_approval', 'take_approval', 'hybrid_review'):
            row.pop(key, None)
    if 'translation_import' in data:
        data.setdefault('translation_import_history', []).append(data.pop('translation_import'))


def edit_dialogue(before, operation, *, allow_remaining_overlaps=False):
    """Apply one explicit operation to a copy; caller previews then commits."""
    if not isinstance(operation.get('reason'), str) or not operation['reason'].strip():
        raise ValueError('Enter a review reason after checking the source.')
    after = copy.deepcopy(before)
    ids = operation.get('ids', [])
    if not ids or len(set(ids)) != len(ids):
        raise ValueError('Choose valid, distinct line IDs.')
    members = sorted([r for r in after['lines'] if r['id'] in ids], key=lambda r: (r['start'], r['end'], r['id']))
    if len(members) != len(ids):
        raise ValueError('Line IDs are no longer present. Reload the job.')
    values = operation.get('values', {})
    if not isinstance(values, dict) or set(values)-EDIT_FIELDS:
        raise ValueError('Unsupported editable field.')
    merge = operation.get('kind') == 'merge'
    if not merge and (operation.get('kind') != 'edit' or len(ids) != 1):
        raise ValueError('Edit one line or merge consecutive lines.')
    if merge:
        if any(r.get('kind', 'speech') not in ('speech', 'narration') or not r.get('dub', True) for r in members):
            raise ValueError('Merge speech lines only; leave screen text and other subtitles unselected.')
        ordered = sorted(f.spoken_rows(after), key=lambda r: (r['start'], r['end'], r['id']))
        positions = [i for i, r in enumerate(ordered) if r['id'] in ids]
        if len(ids) < 2 or positions != list(range(positions[0], positions[-1]+1)):
            raise ValueError('Merge requires at least two consecutive lines.')
        if len({r['speaker'] for r in members}) != 1:
            raise ValueError('Different speakers cannot be merged.')
        for field in ('original', 'spoken_vi', 'subtitle_vi'):
            if len({r.get(field, '') for r in members}) > 1 and not values.get(field, '').strip():
                raise ValueError('Confirm the merged '+field+' explicitly.')
    row = copy.deepcopy(members[0])
    if merge:
        from film_ocr import union_bbox
        row.update(start=min(r['start'] for r in members), end=max(r['end'] for r in members))
        for field in ('ocr_segment_ids', 'ocr_raw_texts'):
            row[field] = list(dict.fromkeys(v for r in members for v in r.get(field, [])))
        for r in members[1:]:
            if r.get('caption_bbox'):
                row['caption_bbox'] = union_bbox(row['caption_bbox'], r['caption_bbox']) if row.get('caption_bbox') else r['caption_bbox']
    for key, value in values.items():
        if key in ('start', 'end'):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError('Timing must be finite seconds.')
        elif key == 'dub':
            if type(value) is not bool:
                raise ValueError('dub must be boolean.')
        elif key == 'kind':
            if value not in ('speech', 'narration', 'screen-text', 'other-subtitle'):
                raise ValueError('Invalid caption classification.')
        elif not isinstance(value, str) or (key == 'original' and not value.strip()):
            raise ValueError('Invalid text: '+key)
        row[key] = value
    if row.get('kind') in ('screen-text', 'other-subtitle'):
        row['dub'] = False
        row['chosen_take'] = None
    if merge or set(values) & {'start', 'end'}:
        row['caption_start'], row['caption_end'] = row['start'], row['end']
    if not 0 <= row['start'] < row['end'] <= after['source']['duration']:
        raise ValueError('Timing must remain inside the video.')
    row['source_review'] = {'status': 'manually_reviewed', 'reason': operation['reason'], 'previous_ids': ids}
    if before.get('ai_review'):
        row.setdefault('ai_review', {}).update(needs_review=True, reason='Caption edited; review the final WAV before render.')
        row['ai_review'].pop('resolved_revision', None)
    after['lines'] = sorted([r for r in after['lines'] if r['id'] not in ids]+[row], key=lambda r: (r['start'], r['end'], r['id']))
    invalidate(after)
    after.setdefault('ui_edit_history', []).append(copy.deepcopy(operation))
    f.validate_dialogue(after)
    remaining = overlaps(after)
    # Audits can be repaired one conflict at a time, but never introduce new ones.
    if remaining:
        previous = {frozenset(pair) for pair in overlaps(before)}
        if not allow_remaining_overlaps or any(frozenset(p) not in previous for p in remaining):
            raise ValueError('Edited timing overlaps another line: '+str(remaining[:5]))
    return after, {'kept_id': row['id'], 'before': members, 'after': row, 'overlaps': remaining}


def audit_patch_identity(raw, source, roi, rows):
    return f.digest({'raw': raw, 'source': source, 'roi': roi, 'rows': rows})


def apply_audit_patch(rows, source, roi, raw, patch):
    if (patch.get('type') != 'filmdub-caption-edits-v1'
            or patch.get('revision') != audit_patch_identity(raw, source, roi, rows)):
        raise ValueError('Caption edits belong to another OCR/candidate revision; preview again.')
    data = {'source': source, 'lines': copy.deepcopy(rows), 'language': 'zh', 'cast': {}}
    for operation in patch['operations']:
        data, _ = edit_dialogue(data, operation, allow_remaining_overlaps=True)
    return data['lines']


def legacy_candidate_patch(patch):
    return bool(patch and (patch.get('caption_recovery_version') is None or patch.get('legacy_patch')))


def candidate_edit_base(rows, source, roi, raw, patch):
    """Replay a revision-checked old patch BEFORE recovery; never remap its IDs."""
    legacy = patch if patch and patch.get('caption_recovery_version') is None else (patch or {}).get('legacy_patch')
    if not legacy:
        return rows
    reviewed = apply_audit_patch(rows, source, roi, raw, legacy)
    from film_caption_witness import recover
    recovered, _ = recover(reviewed, float(Fraction(source['fps'])))
    return recovered


def apply_candidate_edits(rows, source, roi, raw, patch):
    base = candidate_edit_base(rows, source, roi, raw, patch)
    if not patch or patch.get('caption_recovery_version') is None:
        return base
    return apply_audit_patch(base, source, roi, raw, patch)


def append_candidate_edit(rows, source, roi, raw, patch, operation):
    base = candidate_edit_base(rows, source, roi, raw, patch)
    if patch and patch.get('caption_recovery_version') is None:
        value = {'type': 'filmdub-caption-edits-v1', 'caption_recovery_version': 1,
                 'legacy_patch': copy.deepcopy(patch),
                 'revision': audit_patch_identity(raw, source, roi, base), 'operations': []}
    else:
        value = copy.deepcopy(patch) if patch else {
            'type': 'filmdub-caption-edits-v1', 'caption_recovery_version': 1,
            'revision': audit_patch_identity(raw, source, roi, base), 'operations': []}
    value['operations'].append(copy.deepcopy(operation))
    apply_candidate_edits(rows, source, roi, raw, value)
    return value
