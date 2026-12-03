"""Offline ChatGPT OCR review exchange. Never executes model text or edits raw OCR."""
import argparse
import copy
from datetime import datetime
from difflib import SequenceMatcher
from fractions import Fraction
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile

import filmdub as f

VERSION = 1
KINDS = {'subtitle', 'screen-text', 'other-subtitle', 'uncertain'}


def stamp():
    return datetime.now().strftime('%Y%m%d-%H%M%S-%f')


def context(config_path, audit):
    from film_workflow import Workflow
    from film_subtitle_style import report_signature
    config_path, audit = Path(config_path).resolve(), Path(audit).resolve()
    config = f.read_json(config_path)
    w = Workflow(config, argparse.Namespace(dry_run=True))
    source_root = f.inside(f.JOBS, w.source_job)
    if audit.parent != source_root.resolve():
        raise ValueError('Choose an OCR audit inside the selected source job.')
    parent = f.read_json(source_root/'dialogue.json')
    manifest = f.read_json(audit/'manifest.json')
    raw = f.read_json(audit/'paddle.timeline.json')
    if (manifest['source'] != parent['source'] or manifest.get('probe_only')
            or Path(parent['source']['path']).resolve() != w.video
            or raw.get('analysis', {}).get('partial')):
        raise ValueError('Audit is partial or belongs to another video.')
    from film_ocr import roi_checked
    roi_checked(manifest['roi'], parent['source'])
    video = raw.get('video', {})
    if (raw.get('type') != 'chinese-ocr-localization-timeline-v1'
            or manifest.get('expected_frames') != parent['source']['frames']
            or video.get('total_frames') != parent['source']['frames']
            or (video.get('width'), video.get('height')) != tuple(manifest['roi'][2:])
            or abs(float(video.get('frame_rate', 0))-float(Fraction(parent['source']['fps']))) > .001):
        raise ValueError('OCR geometry/FPS/frame count does not match the source audit.')
    evidence = None
    if config.get('subtitle_language_filter') == 'confirmed-lane':
        from film_confirmed_lane import context as lane_context
        evidence = lane_context(w.path(config['subtitle_lane_confirmation']), parent['source'])
        if evidence['lane']['id'] != config.get('subtitle_lane'):
            raise ValueError('Selected lane changed; confirm the Chinese lane before review export.')
    style_dir = audit/('subtitle-style-'+report_signature(raw, parent['source'], manifest['roi'], evidence)[:16])
    report = f.read_json(style_dir/'report.json')
    decisions = style_dir/'decisions.reviewed.json'
    files = [source_root/'dialogue.json', audit/'manifest.json', audit/'paddle.timeline.json',
             style_dir/'report.json', decisions, audit/'caption-edits.ui.json', w.root/'dialogue.json', w.root/'takes.json']
    revisions = {str(p): f.file_hash(p) if p.is_file() else None for p in files}
    identity = f.digest({'version': VERSION, 'config': config, 'files': revisions, 'lane': evidence})
    protected, previous_rows = [], []
    if (w.root/'dialogue.json').is_file():
        job_data = f.read_json(w.root/'dialogue.json')
        if job_data['source'] != parent['source']:
            raise ValueError('Current OCR job belongs to a different source.')
        protected = [r for r in job_data['lines']
                     if r.get('source_review', {}).get('status') == 'manually_reviewed']
        previous_rows = job_data['lines']
        if not {i for r in protected for i in r.get('ocr_segment_ids', [])} <= {s['id'] for s in raw['segments']}:
            raise ValueError('Edited job uses another OCR audit. Select its original audit.')
    elif (audit/'caption-edits.ui.json').is_file():
        # Reuse existing patch replay, not a second implementation of legacy revisions.
        from film_ui import Application
        app = object.__new__(Application)
        app.root, app.config_path, app.audit_name = f.ROOT, config_path, audit.name
        data, _, _ = app.load_rows(config)
        protected = [r for r in data['lines'] if r.get('source_review', {}).get('status') == 'manually_reviewed']
    return {'config_path': str(config_path), 'config': config, 'audit': str(audit),
            'source_root': str(source_root), 'parent': parent, 'raw': raw,
            'manifest': manifest, 'report': report, 'style_dir': str(style_dir),
            'protected': protected, 'previous_rows': previous_rows, 'identity': identity, 'lane': evidence,
            'decisions': f.read_json(decisions).get('decisions', {}) if decisions.is_file() else {}}


def nearby_groups(items, fps):
    def related(a, b):
        aa, bb = a['bbox'], b['bbox']
        h = min(aa['height'], bb['height'])
        if h <= 0 or abs(aa['y']+aa['height']/2-bb['y']-bb['height']/2) > 1.5*h:
            return False
        gap = max(a['first_frame'], b['first_frame'])-min(a['last_frame'], b['last_frame'])-1
        if gap > .4*fps:
            return False
        ta, tb = re.sub(r'\W', '', a['source_text']), re.sub(r'\W', '', b['source_text'])
        similar = bool(ta and tb and (ta in tb or tb in ta or SequenceMatcher(None, ta, tb).ratio() >= .7))
        return similar or (gap < 0 and abs(aa['x']-bb['x']) < aa['width']+bb['width']+2*h)
    groups = []
    for item in sorted(items, key=lambda r: (r['first_frame'], r['id'])):
        matches = [g for g in groups if any(related(item, other) for other in g)]
        merged = [item]
        for group in matches:
            merged.extend(group)
            groups.remove(group)
        groups.append(merged)
    return sorted([sorted(g, key=lambda r: (r['first_frame'], r['bbox']['x'], r['id'])) for g in groups],
                  key=lambda g: min(r['first_frame'] for r in g))


def batches(groups, limit=20):
    result, current = [], []
    for group in groups:
        if current and sum(len(g) for g in current)+len(group) > limit:
            result.append(current)
            current = []
        current.append(group)
    if current:
        result.append(current)
    return result


def export_review(config_path, audit, *, scope='warnings', uploads=2, reuse_evidence=True):
    from film_ocr import source_bbox
    from film_ai_review_images import evidence_pages
    ctx = context(config_path, audit)
    source = ctx['parent']['source']
    if f.file_hash(source['path']) != source['sha256']:
        raise ValueError('Source video changed.')
    items = []
    by_id = {r['id']: r for r in ctx['report']['items']}
    for seg in ctx['raw']['segments']:
        f.safe_id(seg['id'])
        first, last = seg['first_visible_frame'], seg['last_visible_frame']
        if type(first) is not int or type(last) is not int or not 0 <= first <= last < source['frames']:
            raise ValueError('Invalid OCR frame interval: '+seg['id'])
        row = by_id[seg['id']]
        items.append({'id': seg['id'], 'source_text': seg['text'], 'first_frame': first,
            'last_frame': last, 'bbox': source_bbox(seg.get('text_bbox') or seg['cover_bbox'], ctx['manifest']['roi']),
            'classification': ctx['decisions'].get(seg['id'], row['status']),
            'manual_classification': ctx['decisions'].get(seg['id']),
            'warning': row.get('reason', ''), 'confidence': seg.get('ocr_confidence', 'unknown')})
    if not items or len({r['id'] for r in items}) != len(items):
        raise ValueError('Empty or duplicate OCR IDs.')
    all_groups = nearby_groups(items, float(Fraction(source['fps'])))
    inherited, selection = [], {'scope': 'all', 'total_ids': len(items), 'selected_ids': len(items)}
    if scope == 'warnings':
        from film_ai_review_selection import select
        selected, inherited, selection = select(ctx, items, all_groups)
        groups = [g for g in all_groups if any(r['id'] in selected for r in g)]
        for row in items:
            if row['id'] in selected:
                row['review_reasons'] = selection['reasons'].get(row['id'], ['related_caption'])
    elif scope == 'all':
        groups = all_groups
    else:
        raise ValueError('Unknown review scope.')
    from film_ai_review_bundles import reusable_export, reuse_pages, write_bundles
    previous = list(reusable_export(ctx['audit'], ctx['identity'])) if reuse_evidence else []
    parts = batches(groups)
    f.log(f"AI review selection: {selection['selected_ids']}/{len(items)} OCR IDs; scope={scope}")
    final = Path(ctx['audit'])/('ai-review-'+stamp())
    prompt = f.ROOT/'Prompt_film_ocr_review_v1.txt'
    with tempfile.TemporaryDirectory(dir=ctx['audit'], prefix='.ai-review-') as temp:
        staging = Path(temp)
        shutil.copy2(prompt, staging/prompt.name)
        manifest = {'type': 'filmdub-ai-review-manifest-v1', 'identity': ctx['identity'],
            'config_path': str(Path(config_path).resolve()), 'audit': ctx['audit'],
            'video': source, 'items': items, 'protected': ctx['protected'],
            'previous_rows': ctx['previous_rows'], 'batches': [],
            'selection': selection, 'inherited_rows': inherited,
            'prompt_sha256': f.file_hash(prompt)}
        for i, part in enumerate(parts):
            bid = f'batch_{i+1:03}'
            directory = staging/bid
            directory.mkdir()
            evidence = reuse_pages(previous, part, directory)
            if evidence is None:
                evidence = evidence_pages(source, part, directory, ctx)
            targets = [r for g in part for r in g]
            group_index = all_groups.index(part[0])
            neighbors = [r for g in all_groups[max(0, group_index-2):group_index] for r in g]
            end_index = all_groups.index(part[-1])+1
            neighbors += [r for g in all_groups[end_index:end_index+2] for r in g]
            fps = float(Fraction(source['fps']))
            lo, hi = min(r['first_frame'] for r in targets)/fps, (max(r['last_frame'] for r in targets)+1)/fps
            refs = [r for r in ctx['parent'].get('lines', []) if r['start'] < hi+1 and r['end'] > lo-1]
            request = {'type': 'filmdub-ai-review-request-v1', 'batch_id': bid,
                'video': {k: source[k] for k in ('sha256', 'frames', 'fps', 'width', 'height')},
                'audit_revision': ctx['identity'], 'items': targets, 'context_only': neighbors,
                'evidence': evidence, 'confirmed_lane': ctx['lane'],
                'protected_rows': [r for r in ctx['protected'] if set(r.get('ocr_segment_ids', [])) & {x['id'] for x in targets}],
                'asr_reference': {'language': ctx['parent'].get('language'),
                    'provenance': ctx['parent'].get('asr_provenance'), 'lines': refs},
                'prompt_sha256': manifest['prompt_sha256']}
            request['request_id'] = f.digest(request)
            f.atomic_json(directory/'request.json', request)
            manifest['batches'].append({'id': bid, 'request_id': request['request_id'],
                'request': bid+'/request.json', 'files': [bid+'/'+name for name in sorted({e['file'] for e in evidence})]})
            f.log(f'AI review export {i+1}/{len(parts)}: {len(targets)} OCR IDs')
        write_bundles(staging, manifest, uploads)
        manifest['request_id'] = f.digest(manifest)
        f.atomic_json(staging/'manifest.json', manifest)
        if context(config_path, audit)['identity'] != ctx['identity']:
            raise ValueError('Audit/config changed while exporting; export again.')
        with zipfile.ZipFile(staging/'review-package.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(staging.rglob('*')):
                if path.is_file() and path.suffix != '.zip':
                    archive.write(path, path.relative_to(staging))
        os.rename(staging, final)
    f.log('AI review package: '+str(final))
    return final


def read_export(directory, *, check_current=True, image_batch=None):
    directory = Path(directory).resolve()
    manifest = f.read_json(directory/'manifest.json')
    expected = {k: v for k, v in manifest.items() if k != 'request_id'}
    if manifest.get('type') != 'filmdub-ai-review-manifest-v1' or manifest.get('request_id') != f.digest(expected):
        raise ValueError('Review manifest changed.')
    if f.file_hash(directory/'Prompt_film_ocr_review_v1.txt') != manifest['prompt_sha256']:
        raise ValueError('Review prompt changed.')
    if check_current and context(manifest['config_path'], manifest['audit'])['identity'] != manifest['identity']:
        raise ValueError('Review is stale: audit, config or job changed. Export again.')
    requests = []
    checked_images = {}
    for batch in manifest['batches']:
        request = f.read_json(f.inside(directory, batch['request']))
        unsigned = {k: v for k, v in request.items() if k != 'request_id'}
        if request['request_id'] != batch['request_id'] or f.digest(unsigned) != batch['request_id']:
            raise ValueError('Batch request changed.')
        for evidence in request['evidence']:
            if image_batch is not None and request['batch_id'] != image_batch:
                continue
            path = f.inside(directory/batch['id'], evidence['file'])
            if path not in checked_images:
                checked_images[path] = f.file_hash(path) if path.is_file() else None
            if checked_images[path] != evidence['sha256']:
                raise ValueError('Evidence image missing or changed.')
        requests.append(request)
    return manifest, requests


def validate_response(request, response):
    if not isinstance(response, dict):
        raise ValueError('Review response must be a JSON object.')
    if (response.get('type') != 'filmdub-ai-review-response-v1'
            or response.get('request_id') != request['request_id']
            or response.get('batch_id') != request['batch_id']):
        raise ValueError('Response belongs to another batch/revision.')
    items = {r['id']: r for r in request['items']}
    evidence = {e['id']: e for e in request['evidence']}
    groups, seen = response.get('groups'), []
    if not isinstance(groups, list) or not groups:
        raise ValueError('Response needs a nonempty groups list.')
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError('Every review group must be a JSON object.')
        ids = group.get('ids')
        if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or i not in items for i in ids):
            raise ValueError('Unknown/empty group IDs; context-only IDs cannot be changed.')
        seen.extend(ids)
        if group.get('source_texts') != {i: items[i]['source_text'] for i in ids}:
            raise ValueError('Response source_texts do not match the request.')
        if group.get('classification') not in KINDS or group.get('confidence') not in ('high', 'medium', 'low'):
            raise ValueError('Invalid classification/confidence.')
        if (not isinstance(group.get('text'), str) or not group['text'].strip()
                or not isinstance(group.get('reason'), str) or not group['reason'].strip()
                or type(group.get('continuous')) is not bool):
            raise ValueError('Each group needs text, reason and boolean continuous.')
        a, b = group.get('first_frame'), group.get('last_frame')
        lo, hi = min(items[i]['first_frame'] for i in ids), max(items[i]['last_frame'] for i in ids)
        if type(a) is not int or type(b) is not int or not lo <= a <= b <= hi:
            raise ValueError('Proposed timing must stay within observed source frames.')
        refs = group.get('evidence_ids')
        if not isinstance(refs, list) or any(not isinstance(i, str) or i not in evidence for i in refs):
            raise ValueError('Unknown evidence IDs.')
    if len(seen) != len(set(seen)) or set(seen) != set(items):
        raise ValueError('Every target OCR ID must occur exactly once in the response.')
    return groups


def safe_automatic(group, items, evidence):
    if group['confidence'] != 'high' or group['classification'] == 'uncertain':
        return False
    refs = [evidence[i] for i in group['evidence_ids']]
    if not all(any(i in e['ocr_ids'] for e in refs) for i in group['ids']):
        return False
    members = [items[i] for i in group['ids']]
    if any(r.get('manual_classification') not in (None, 'review', group['classification']) for r in members):
        return False
    lo, hi = min(r['first_frame'] for r in members), max(r['last_frame'] for r in members)
    if group['first_frame'] != lo or group['last_frame'] != hi:
        return False  # Trimming observed timing is deferred, never silently applied.
    if len(members) > 1:
        if not group['continuous'] or group['classification'] != 'subtitle':
            return False
        end = -1
        for row in sorted(members, key=lambda r: r['first_frame']):
            if end >= 0 and row['first_frame'] > end+3:
                return False
            end = max(end, row['last_frame'])
        h = min(r['bbox']['height'] for r in members)
        centers = [r['bbox']['y']+r['bbox']['height']/2 for r in members]
        if h <= 0 or max(centers)-min(centers) > 1.5*h:
            return False
    return True


def raw_row(item, source):
    fps = float(Fraction(source['fps']))
    start = source.get('video_start', 0)+item['first_frame']/fps
    end = min(source['duration'], source.get('video_start', 0)+(item['last_frame']+1)/fps)
    kind = {'screen-text': 'screen-text', 'other-subtitle': 'other-subtitle'}.get(item['classification'], 'speech')
    return {'start': start, 'end': end, 'caption_start': start, 'caption_end': end,
        'speaker': 'narrator', 'original': item['source_text'], 'spoken_vi': '', 'subtitle_vi': '',
        'direction': '', 'kind': kind, 'dub': kind == 'speech', 'chosen_take': None,
        'caption_bbox': copy.deepcopy(item['bbox']), 'ocr_segment_ids': [item['id']],
        'ocr_raw_texts': [item['source_text']], 'transcript_source': 'paddle-chinese-roi',
        'ocr_confidence': item.get('confidence', 'unknown')}


def compile_review(manifest, requests, responses):
    from film_ocr import union_bbox
    source = manifest['video']
    items = {r['id']: r for r in manifest['items']}
    protected = manifest.get('protected', [])
    locked = {i for r in protected for i in r.get('ocr_segment_ids', [])}
    rows, history = [], []
    reviewed_ids = {r['id'] for req in requests for r in req['items']}
    for inherited in manifest.get('inherited_rows', []):
        ids = set(inherited['ocr_segment_ids'])
        if ids & reviewed_ids:
            raise ValueError('Inherited caption overlaps AI review targets.')
        if ids & locked:
            if not ids <= locked:
                raise ValueError('Inherited caption partially overlaps a protected edit.')
            continue
        rows.append(copy.deepcopy(inherited))
    for request in requests:
        response = responses[request['batch_id']]
        evidence = {e['id']: e for e in request['evidence']}
        for proposal in validate_response(request, response):
            ids = proposal['ids']
            untouched = [raw_row(items[i], source) for i in ids if i not in locked]
            auto = safe_automatic(proposal, items, evidence) and not (set(ids) & locked)
            gid = 'group_'+f.digest([request['request_id'], ids])[:16]
            current = copy.deepcopy(untouched)
            if auto:
                row = raw_row({**items[ids[0]], 'first_frame': proposal['first_frame'],
                    'last_frame': proposal['last_frame'], 'source_text': proposal['text'],
                    'classification': proposal['classification']}, source)
                row['ocr_segment_ids'] = ids[:]
                row['ocr_raw_texts'] = [items[i]['source_text'] for i in ids]
                for i in ids[1:]:
                    row['caption_bbox'] = union_bbox(row['caption_bbox'], items[i]['bbox'])
                current = [row]
            for row in current:
                row['ai_review'] = {'group_id': gid, 'needs_review': not auto, 'reason': proposal['reason']}
                row['source_review'] = {'status': 'ai_proposed' if auto else 'needs_review',
                                        'reason': proposal['reason']}
            rows.extend(current)
            history.append({'id': gid, 'proposal': copy.deepcopy(proposal), 'auto_applied': auto,
                            'protected': bool(set(ids) & locked), 'before_rows': untouched})
    for original in protected:
        row = copy.deepcopy(original)
        row['chosen_take'] = None
        for key in ('take_approval', 'take_review_approval', 'take_auto_selection'):
            row.pop(key, None)
        rows.append(row)
    # Preserve stable IDs and translated wording only for an exactly unchanged caption.
    for row in rows:
        if row.get('id'):
            continue
        previous = next((r for r in manifest.get('previous_rows', [])
            if set(r.get('ocr_segment_ids', [])) == set(row['ocr_segment_ids'])
            and all(r.get(k) == row.get(k) for k in ('original', 'kind', 'dub', 'start', 'end'))), None)
        if previous and previous['id'] not in {r.get('id') for r in rows}:
            row.update({k: copy.deepcopy(previous[k]) for k in ('id', 'spoken_vi', 'subtitle_vi', 'direction') if k in previous})
    reserved = {r['id'] for r in rows if r.get('id')}
    counter = 1
    for row in sorted(rows, key=lambda r: (r['start'], r['end'], r['original'])):
        if 'id' not in row:
            while f'line_{counter:03}' in reserved:
                counter += 1
            row['id'] = f'line_{counter:03}'
            reserved.add(row['id'])
            counter += 1
    rows.sort(key=lambda r: (r['start'], r['end'], r['id']))
    represented = [sid for r in rows for sid in r.get('ocr_segment_ids', [])]
    if set(represented) != set(items) or len(represented) != len(set(represented)):
        raise ValueError('Reviewed rows must preserve every raw OCR ID exactly once; inspect prior manual edits.')
    for group in history:
        group['after_ids'] = [r['id'] for r in rows if r.get('ai_review', {}).get('group_id') == group['id']]
    return rows, history


def store_response(directory, response):
    if not isinstance(response, dict):
        raise ValueError('Review response must be a JSON object.')
    if response.get('type') == 'filmdub-ai-review-bundle-response-v1':
        return store_bundle_response(directory, response)
    manifest, requests = read_export(directory, image_batch=response.get('batch_id'))
    request = next((r for r in requests if r['batch_id'] == response.get('batch_id')), None)
    if request is None:
        raise ValueError('Unknown batch.')
    validate_response(request, response)
    path = Path(directory)/'responses'/(request['batch_id']+'.json')
    if path.exists():
        if f.read_json(path) != response:
            raise ValueError('This batch already has another response. Export a new review to replace it.')
        return
    f.atomic_json(path, response)


def store_bundle_response(directory, response):
    manifest, requests = read_export(directory)
    bundle = next((b for b in manifest.get('uploads', []) if b['bundle_id'] == response.get('bundle_id')), None)
    if bundle is None:
        raise ValueError('Unknown upload bundle/revision.')
    values = response.get('responses')
    if not isinstance(values, list) or not values or any(not isinstance(v, dict) for v in values):
        raise ValueError('Bundle needs a nonempty responses list.')
    ids = [v.get('batch_id') for v in values]
    if any(not isinstance(b, str) for b in ids) or len(set(ids)) != len(ids) or not set(ids) <= set(bundle['batch_ids']):
        raise ValueError('Duplicate or foreign batch in upload response.')
    by_id = {r['batch_id']: r for r in requests}
    # Validate the entire import before writing anything. Interrupted writes can
    # be retried idempotently; publication still requires every batch.
    for value in values:
        validate_response(by_id[value['batch_id']], value)
        path = Path(directory)/'responses'/(value['batch_id']+'.json')
        if path.exists() and f.read_json(path) != value:
            raise ValueError('This batch already has another response. Export a new review to replace it.')
    for value in values:
        path = Path(directory)/'responses'/(value['batch_id']+'.json')
        if not path.exists():
            f.atomic_json(path, value)


def publish_review(directory, new_job):
    manifest, requests = read_export(directory)
    ctx = context(manifest['config_path'], manifest['audit'])
    if f.file_hash(manifest['video']['path']) != manifest['video']['sha256']:
        raise ValueError('Source video changed.')
    responses = {}
    for request in requests:
        path = Path(directory)/'responses'/(request['batch_id']+'.json')
        if not path.is_file():
            raise ValueError('Missing review response: '+request['batch_id'])
        responses[request['batch_id']] = f.read_json(path)
    rows, history = compile_review(manifest, requests, responses)
    final = f.inside(f.JOBS, f.safe_id(new_job))
    output_config = f.ROOT/'configs'/('ai-review-'+f.safe_id(new_job)+'.json')
    receipt = Path(directory)/'published.json'
    response_digest = f.digest(responses)
    config = {**ctx['config'], 'ocr_job': new_job, 'project_name': new_job+'-localized',
              'render_name': new_job+'_review_v1', 'request_file': 'translation-request.json',
              'translations_file': 'translations.vi.json', 'package_file': 'capcut-input.review_v1.json'}
    if receipt.is_file():
        old = f.read_json(receipt)
        if old['job'] == new_job and old['responses'] == response_digest and (final/'dialogue.json').is_file():
            return Path(old['config'])
        raise ValueError('Review already published; use its existing job.')
    if final.exists() or output_config.exists():
        if (final/'dialogue.json').is_file():
            saved = f.read_json(final/'dialogue.json').get('ai_review', {})
            if (saved.get('request_id') == manifest['request_id'] and saved.get('responses') == response_digest
                    and (not output_config.exists() or f.read_json(output_config) == config)):
                if not output_config.exists():
                    f.atomic_json(output_config, config)
                f.atomic_json(receipt, {'job': new_job, 'config': str(output_config), 'responses': response_digest})
                return output_config
        raise ValueError('Target job/config exists. Choose a new name; no overwrite.')
    parent = ctx['parent']
    data = {'type': 'filmdub-dialogue-v1', 'source': copy.deepcopy(parent['source']),
        'language': 'zh', 'source_mode': 'chinese-subtitle-ocr', 'lines': rows, 'cast': {},
        'approved_script': None, 'approved_audition': None, 'background': None,
        'ocr_provenance': {'parent_job': Path(ctx['source_root']).name, 'audit_path': ctx['audit'],
                           'roi': ctx['manifest']['roi'], 'human_review_required': True},
        'ai_review': {'type': 'filmdub-ai-review-draft-v1', 'request_id': manifest['request_id'],
            'responses': response_digest, 'groups': history, 'final_approval': None,
            'note': 'AI proposals, not human approval. Review before render.'}}
    f.use_single_narrator(data)
    f.validate_dialogue(data)
    from film_caption_review import warnings
    warnings_found, _ = warnings(data, parent)
    for issue in warnings_found:
        if issue['code'] in ('ocr_without_speech_reference', 'weak_speech_reference'):
            row = f.line(data, issue['id'])
            row.setdefault('ai_review', {}).update(needs_review=True, reason=issue['issue'])
    f.JOBS.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=f.JOBS, prefix='.ai-job-') as temp:
        staging = Path(temp)
        old_root = Path(ctx['source_root'])
        shutil.copy2(old_root/'original.wav', staging/'original.wav')
        if (old_root/'source_probe.json').is_file():
            shutil.copy2(old_root/'source_probe.json', staging/'source_probe.json')
        existing = f.inside(f.JOBS, ctx['config']['ocr_job'])
        existing_data = f.read_json(existing/'dialogue.json') if (existing/'dialogue.json').is_file() else {}
        bg_root = existing if existing_data.get('background') else old_root
        bg = existing_data.get('background') or parent.get('background')
        if bg and bg.get('sha256'):
            bg_path = f.inside(bg_root, bg['path'])
            if f.file_hash(bg_path) != bg['sha256']:
                raise ValueError('Parent background changed.')
            shutil.copy2(bg_path, staging/'background.from-asr.wav')
            data['background'] = {**copy.deepcopy(bg), 'path': 'background.from-asr.wav'}
        # Carry only identical synthesis specs with verified WAVs; never carry listening approval.
        old_catalog = f.records(existing)
        catalog = {}
        for row in f.spoken_rows(data):
            cast = data['cast'][row['speaker']]
            spec = f.synthesis_spec(row, cast['engine'], cast['voice'], 1)
            if not row.get('spoken_vi', '').strip():
                continue
            match = next((r for r in old_catalog.values() if r['spec'] == spec), None)
            if not match:
                continue
            wave = f.inside(existing, match['path'])
            if not wave.is_file() or f.file_hash(wave) != match['sha256']:
                continue
            key = row['id']+'-'+f.digest(spec)[:20]
            target = staging/'takes'/(key+'.wav')
            target.parent.mkdir(exist_ok=True)
            shutil.copy2(wave, target)
            catalog[key] = {**copy.deepcopy(match), 'key': key, 'line_id': row['id'], 'path': 'takes/'+target.name}
            row['chosen_take'] = key
        if catalog:
            f.atomic_json(staging/'takes.json', catalog)
        f.atomic_json(staging/'dialogue.json', data)
        f.atomic_json(staging/'asr.reference.json', parent)
        f.atomic_json(staging/'ai-review-input.json', {'manifest': manifest, 'responses': responses})
        if context(manifest['config_path'], manifest['audit'])['identity'] != manifest['identity']:
            raise ValueError('Data changed during publication.')
        os.rename(staging, final)
    f.atomic_json(output_config, config)
    f.atomic_json(receipt, {'job': new_job, 'config': str(output_config), 'responses': response_digest})
    f.log('AI draft created. Open config: '+str(output_config))
    return output_config


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    ex = sub.add_parser('export')
    ex.add_argument('--config', required=True, type=Path)
    ex.add_argument('--audit-dir', required=True, type=Path)
    ex.add_argument('--scope', choices=('warnings', 'all'), default='warnings')
    ex.add_argument('--uploads', choices=(1, 2), type=int, default=2)
    ex.add_argument('--no-reuse-evidence', action='store_true')
    imp = sub.add_parser('import')
    imp.add_argument('--request-dir', required=True, type=Path)
    imp.add_argument('--response', type=Path, action='append', default=[])
    imp.add_argument('--new-job')
    for name in ('resolve', 'restore', 'approve'):
        command = sub.add_parser(name)
        command.add_argument('--job', required=True)
        command.add_argument('--reviewed', action='store_true')
        if name == 'resolve':
            command.add_argument('--line', action='append', required=True)
        elif name == 'restore':
            command.add_argument('--group', required=True)
    args = p.parse_args()
    try:
        if args.command == 'export':
            export_review(args.config, args.audit_dir, scope=args.scope, uploads=args.uploads,
                          reuse_evidence=not args.no_reuse_evidence)
        elif args.command == 'import':
            for response in args.response:
                store_response(args.request_dir, f.read_json(response))
            if args.new_job:
                publish_review(args.request_dir, args.new_job)
        else:
            if not args.reviewed:
                raise ValueError('Review source/WAV before supplying --reviewed.')
            from film_ai_review_gate import resolve_rows, restore_group, approve_final
            root, data = f.load_job(args.job)
            if args.command == 'resolve':
                resolve_rows(root, data, args.line)
            elif args.command == 'restore':
                restore_group(root, data, args.group)
            else:
                approve_final(root, data)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        p.exit(2, 'AI review failed: '+str(exc)+'\n')


if __name__ == '__main__':
    main()
