"""Separate AI draft auditions from human approval for rendering."""
import copy
from datetime import datetime

import filmdub as f


def row_revision(row):
    return f.digest({k: row.get(k) for k in ('id', 'original', 'spoken_vi', 'subtitle_vi',
        'start', 'end', 'caption_start', 'caption_end', 'caption_bbox', 'kind', 'dub',
        'speaker', 'direction', 'chosen_take')})


def pending(data):
    return [r['id'] for r in data['lines'] if r.get('ai_review', {}).get('needs_review')
            and r['ai_review'].get('resolved_revision') != row_revision(r)]


def final_revision(data, catalog):
    return f.digest({'source': data['source'], 'rows': [row_revision(r) for r in data['lines']],
        'cast': data.get('cast'), 'background': data.get('background'),
        'takes': {r['id']: catalog.get(r.get('chosen_take')) for r in f.spoken_rows(data)},
        'ai_review': {k: v for k, v in data.get('ai_review', {}).items() if k != 'final_approval'}})


def require_final(data, root=None):
    if not data.get('ai_review'):
        return
    from film_ui_edits import overlaps
    if pending(data) or overlaps(data):
        raise ValueError('AI draft has unresolved decisions/overlaps. Complete final review before rendering.')
    if root is None or data['ai_review'].get('final_approval') != final_revision(data, f.records(root)):
        raise ValueError('AI draft needs final listening review for the current text/takes/background.')


def save_edit(root, before, after, action):
    if f.read_json(root/'dialogue.json') != before:
        raise ValueError('Job changed; reload before applying review.')
    backup = root/('ai-review-backup-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.json')
    f.atomic_json(backup, before)
    after.setdefault('ai_review_history', []).append(action)
    f.atomic_json(root/'dialogue.json', after)


def resolve_rows(root, data, ids):
    if not data.get('ai_review') or not ids or len(set(ids)) != len(ids):
        raise ValueError('Select distinct lines from an AI review draft.')
    if not set(ids) <= {r['id'] for r in data['lines']}:
        raise ValueError('Unknown line IDs.')
    after = copy.deepcopy(data)
    after['ai_review']['final_approval'] = None
    for row in after['lines']:
        if row['id'] in ids:
            row.setdefault('ai_review', {})['resolved_revision'] = row_revision(row)
    save_edit(root, data, after, {'action': 'resolve', 'ids': ids})


def approve_final(root, data):
    from film_ui_edits import overlaps
    if not data.get('ai_review'):
        raise ValueError('Not an AI review draft.')
    if pending(data) or overlaps(data):
        raise ValueError('Resolve flagged rows and all overlaps before final approval.')
    for row in f.spoken_rows(data):
        f.validate_spoken(row)
        f.checked_take(root, data, row, row.get('chosen_take'))
    for row in data['lines']:
        if row.get('kind') == 'screen-text':
            f.validate_spoken({**row, 'spoken_vi': row.get('subtitle_vi', '')})
    bg = data.get('background') or {}
    if (not bg.get('no_source_speech') or not bg.get('effects_ok') or not bg.get('sha256')
            or f.file_hash(f.inside(root, bg['path'])) != bg['sha256']):
        raise ValueError('Listen to and approve the separated background first.')
    after = copy.deepcopy(data)
    after['approved_audition'] = f.script_signature(after)
    for row in f.spoken_rows(after):
        row['take_review_approval'] = {'script': after['approved_audition'], 'take': row['chosen_take']}
    after['ai_review']['final_approval'] = final_revision(after, f.records(root))
    save_edit(root, data, after, {'action': 'final_listening_approval'})


def restore_group(root, data, group_id):
    from film_ui_edits import invalidate
    group = next((g for g in data.get('ai_review', {}).get('groups', []) if g['id'] == group_id), None)
    if not group or group.get('restored') or not group['before_rows']:
        raise ValueError('Group has no restorable source rows.')
    members = [r for r in data['lines'] if r.get('ai_review', {}).get('group_id') == group_id]
    if {r['id'] for r in members} != set(group['after_ids']):
        raise ValueError('Group membership changed manually; edit the current lines instead.')
    after = copy.deepcopy(data)
    after['lines'] = [r for r in after['lines'] if r['id'] not in group['after_ids']]
    used = {r['id'] for r in data['lines']}
    n = 1
    restored_ids = []
    for index, source in enumerate(group['before_rows']):
        row = copy.deepcopy(source)
        if index == 0:
            row['id'] = group['after_ids'][0]
        else:
            while f'line_{n:03}' in used:
                n += 1
            row['id'] = f'line_{n:03}'
            used.add(row['id'])
        row.update(chosen_take=None, ai_review={'group_id': group_id, 'needs_review': True,
                                               'reason': 'Restored raw OCR; review wording/classification/timing.'})
        restored_ids.append(row['id'])
        after['lines'].append(row)
    after['lines'].sort(key=lambda r: (r['start'], r['end'], r['id']))
    entry = next(g for g in after['ai_review']['groups'] if g['id'] == group_id)
    entry.update(restored=True, after_ids=restored_ids)
    invalidate(after)
    f.validate_dialogue(after)
    save_edit(root, data, after, {'action': 'restore', 'group': group_id})
