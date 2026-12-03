"""Local-only review console for the existing FilmDubLab command pipeline."""
import argparse
import atexit
import copy
from datetime import datetime
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import socket
import sys
import threading
import time
from urllib.parse import urlparse, unquote, quote
import webbrowser

import filmdub as f
from film_ui_edits import edit_dialogue, overlaps
from film_ui_edits import legacy_candidate_patch, apply_candidate_edits, append_candidate_edit
from film_ui_tasks import TaskRunner
from film_workflow import Workflow


def optional(path, default=None):
    return f.read_json(path) if path.is_file() else default


def stamp():
    return datetime.now().strftime('%Y%m%d-%H%M%S-%f')


def workflow(config):
    return Workflow(config, argparse.Namespace(dry_run=True))


def runtime_code(root):
    return {p.name: f.file_hash(p) for p in root.glob('*.py')
            if not p.name.startswith(('test_', 'check_'))}


RESTART_MESSAGE = ('Server code changed since startup. Stop the Film UI server and run '
                   'run_film_ui.cmd again, then reload the browser. Existing OCR reports '
                   'are preserved; do not rerun OCR.')


class Application:
    def __init__(self, root=None):
        self.root = Path(root or f.ROOT).resolve()
        self.directory = self.root/'.film-ui'
        self.directory.mkdir(exist_ok=True)
        self.lock = threading.RLock()
        self.tasks = TaskRunner(self.directory/'tasks', self.lock)
        self.config_path = None
        self.audit_name = None
        self.assets = {}
        self.previews = {}
        self.loaded_code = runtime_code(self.root)

    def restart_required(self):
        return self.loaded_code != runtime_code(self.root)

    def require_idle(self):
        if self.tasks.busy():
            raise ValueError('Task is running; wait or stop before changing data.')
        if self.restart_required():
            raise ValueError(RESTART_MESSAGE)

    def config(self):
        if self.config_path is None:
            raise ValueError('Open or create a workflow config first.')
        value = f.read_json(self.config_path)
        self.validate_config(value)
        return value

    def validate_config(self, value):
        w = workflow(value)
        for root in self.roots(value):
            existing = optional(root/'dialogue.json')
            if existing and Path(existing['source']['path']).resolve() != w.video:
                raise ValueError(root.name+' belongs to another video. Use new job names.')

    def roots(self, config):
        return (f.inside(self.root/'jobs', f.safe_id(config['source_job'])),
                f.inside(self.root/'jobs', f.safe_id(config['ocr_job'])))

    def audits(self, config):
        source, _ = self.roots(config)
        parent = optional(source/'dialogue.json', {})
        found = []
        for path in sorted(source.glob('ocr-*/manifest.json'), reverse=True):
            m = f.read_json(path)
            if (m.get('source') == parent.get('source') and not m.get('probe_only')
                    and (path.parent/'paddle.timeline.json').is_file()):
                found.append(path.parent)
        return found

    def audit(self, config):
        found = self.audits(config)
        if self.audit_name:
            match = next((p for p in found if p.name == self.audit_name), None)
            if match is None:
                raise ValueError('Selected audit no longer matches this source job.')
            return match
        return found[0] if found else None

    def style(self, audit):
        if not audit:
            return None, None
        from film_subtitle_style import report_signature
        raw, manifest = f.read_json(audit/'paddle.timeline.json'), f.read_json(audit/'manifest.json')
        evidence = None
        if self.config().get('subtitle_language_filter') == 'confirmed-lane':
            try:
                evidence = self.confirmed_lane(self.config())
            except (ValueError, OSError, KeyError):
                return None, None
        signature = report_signature(raw, manifest['source'], manifest['roi'], evidence)
        path = audit/('subtitle-style-'+signature[:16])/'report.json'
        return path, optional(path)

    def revision(self, config):
        source, job = self.roots(config)
        audit = self.audit(config)
        paths = [self.config_path, source/'dialogue.json', job/'dialogue.json', job/'takes.json']
        paths += [source/'subtitle-lanes.json']
        if config.get('subtitle_lane_confirmation'):
            paths.append(workflow(config).path(config['subtitle_lane_confirmation']))
        if audit:
            report_path, report = self.style(audit)
            paths += [audit/name for name in ('paddle.timeline.json', 'dialogue.candidates.json', 'caption-edits.ui.json')]
            if report:
                paths += [report_path, report_path.parent/'decisions.reviewed.json']
            for directory in sorted(source.glob('caption-recheck-*'), reverse=True)[:5]:
                paths += list(directory.glob('*.json'))
        return f.digest({'config': str(self.config_path), 'audit': str(audit),
            'files': {str(p): f.file_hash(p) if p.is_file() else None for p in paths}})

    def check(self, body):
        self.require_idle()
        config = self.config()
        if body.get('revision') != self.revision(config):
            raise ValueError('Data changed in another tab or editor. Reload and review again.')
        return config

    def asset(self, path, *, report=False):
        path = Path(path).resolve()
        if not path.is_file():
            return None
        key = f.digest([str(self.config_path), str(path), report])[:32]
        self.assets[key] = (path, report)
        return ('/report/' if report else '/media/')+key+('/'+path.name if report else '')

    def config_options(self):
        return sorted(str(p.relative_to(self.root)).replace('\\', '/') for p in
                      list(self.root.glob('film_workflow*.json'))+list((self.root/'configs').glob('*.json')))

    def load_rows(self, config):
        source, job = self.roots(config)
        if (job/'dialogue.json').is_file():
            return f.read_json(job/'dialogue.json'), 'job', job
        audit = self.audit(config)
        if not audit or not (audit/'dialogue.candidates.json').is_file():
            return None, None, None
        data = copy.deepcopy(f.read_json(source/'dialogue.json'))
        raw = self.filtered_raw(config, audit)
        base_rows = self.audit_rows(config, audit, raw)
        data.update(lines=base_rows, language='zh', cast={})
        patch = optional(audit/'caption-edits.ui.json')
        if patch:
            data['lines'] = apply_candidate_edits(base_rows, data['source'], f.read_json(audit/'manifest.json')['roi'], raw, patch)
        return data, 'audit', audit

    def filtered_raw(self, config, audit):
        raw = f.read_json(audit/'paddle.timeline.json')
        if config.get('subtitle_filter', 'off') == 'off' and config.get('subtitle_language_filter', 'off') == 'off':
            return raw
        from film_subtitle_style import apply_decisions
        path, report = self.style(audit)
        if not report:
            raise ValueError('Run OCR import once to generate the subtitle style review.')
        raw, _, pending = apply_decisions(raw, report, optional(path.parent/'decisions.reviewed.json'))
        if pending:
            raise ValueError('Finish subtitle/screen-text decisions before editing caption lines.')
        return raw

    def audit_rows(self, config, audit, raw):
        from film_ocr import convert_timeline
        source, _ = self.roots(config)
        parent = f.read_json(source/'dialogue.json')
        m = f.read_json(audit/'manifest.json')
        if parent['source'] != m['source']:
            raise ValueError('Audit source changed.')
        rows, _ = convert_timeline(raw, parent, m['roi'], m['expected_frames'],
            caption_layout=config.get('caption_layout', 'legacy'), asr_assist=config.get('asr_assist', 'off'),
            recover_fragments=not legacy_candidate_patch(optional(audit/'caption-edits.ui.json')))
        return rows

    def state(self):
        result = {'configs': self.config_options(), 'task': self.tasks.status(),
                  'history': [f.read_json(p) for p in sorted((self.directory/'tasks').glob('*.json'),
                    key=lambda p: p.stat().st_mtime, reverse=True)[:12]]}
        if self.restart_required():
            result.update(restart_required=True, warning=RESTART_MESSAGE,
                          config_path=str(self.config_path) if self.config_path else None,
                          config=optional(self.config_path) if self.config_path else None)
            return result
        if self.config_path is None:
            return result
        config = self.config()
        source, job = self.roots(config)
        result.update(config=config, config_path=str(self.config_path), revision=self.revision(config))
        video = workflow(config).video
        result['video'] = self.asset(video)
        result['audits'] = [p.name for p in self.audits(config)]
        audit = self.audit(config)
        result['audit'] = audit.name if audit else None
        result['job_exists'] = (job/'dialogue.json').exists()
        lanes = optional(source/'subtitle-lanes.json', {})
        result['lanes'] = lanes.get('candidates', [])
        result['lanes_revision'] = f.digest(lanes)
        result['lane_images'] = {}
        lane_dir = Path(lanes.get('audit_path', source))
        if lane_dir.resolve().is_relative_to(source.resolve()):
            for lane in result['lanes']:
                result['lane_images'][lane['id']] = [self.asset(p) for p in sorted(lane_dir.glob(f.safe_id(lane['id'])+'.*.jpg'))]
        result['lane_confirmed'] = False
        if config.get('subtitle_language_filter') == 'confirmed-lane':
            try:
                self.confirmed_lane(config)
                result['lane_confirmed'] = True
            except (ValueError, OSError, KeyError) as exc:
                result['warning'] = str(exc)
        result['lane_report'] = self.asset(source/'subtitle-lanes.html', report=True)
        result['style'] = []
        sp, sr = self.style(audit)
        if sr:
            choices = optional(sp.parent/'decisions.reviewed.json', {})
            if choices and choices.get('signature') != sr['signature']:
                result['warning'] = 'Reviewed decisions are stale; select again.'
                choices = {}
            result['style_signature'] = sr['signature']
            result['caption_groups'] = sr.get('caption_groups', [])
            result['merge_proposals'] = sr.get('merge_proposals', [])
            for item in sr['items']:
                result['style'].append({**{k: item[k] for k in ('id', 'text', 'status', 'reason')},
                    'decision': choices.get('decisions', {}).get(item['id'], item['status']),
                    'start': item['segment']['start_time'], 'end': item['segment']['end_time'],
                    'images': [self.asset(f.inside(sp.parent, sample.get('full_preview', sample['preview']))) for sample in item['samples'] if sample.get('preview')]})
        try:
            data, mode, location = self.load_rows(config)
        except ValueError as exc:
            data, mode, location = None, None, None
            result['warning'] = str(exc)
        result.update(mode=mode, lines=[], reports=[], issues=[])
        if data:
            from film_caption_review import warnings as caption_warnings
            result['issues'], result['speech_reference'] = caption_warnings(
                data, optional(source/'dialogue.json'))
            catalog = f.records(job) if mode == 'job' else {}
            result['cast'] = data.get('cast', {})
            for row in data['lines']:
                take = catalog.get(row.get('chosen_take'), {})
                result['lines'].append({**row, 'audio_url': self.asset(f.inside(job, take['path'])) if take else None,
                                      'take_duration': take.get('duration')})
            result['overlaps'] = overlaps(data)
            result['background'] = self.asset(f.inside(job, data['background']['path'])) if data.get('background') and mode == 'job' else None
            from film_caption_fragments import find_fragments
            result['fragments'] = find_fragments(data)
            from film_caption_groups import proposals
            result['caption_merge_suggestions'] = proposals(data)
            if mode == 'audit':
                from film_caption_recheck_proposals import audit_proposals
                for proposal in audit_proposals(source, location, data):
                    proposal['evidence_url'] = self.asset(proposal.pop('evidence_path'), report=True)
                    result['caption_merge_suggestions'].append(proposal)
            for name in ('timing-review.json', 'render-timing-issues.json'):
                report = optional(location/name)
                if report:
                    report['stale'] = report.get('script') != f.script_signature(data)
                    result['reports'].append({'name': name, 'stale': report['stale'], 'url': self.asset(location/name)})
                    if not report['stale']:
                        if name.startswith('render'):
                            result['issues'].extend(report.get('issues', []))
                        else:
                            for line in report.get('lines', []):
                                for take in line['takes']:
                                    if take.get('selected') and take.get('status') not in ('fits_naturally',):
                                        result['issues'].append({'id': line['id'], **take})
            for p in sorted(location.glob('ocr-recheck-*/review.html'))[-5:]:
                result['reports'].append({'name': p.parent.name, 'url': self.asset(p, report=True)})
            for name in ('hybrid-review.html', 'ocr-review.json', 'caption-review.json'):
                if (location/name).exists():
                    result['reports'].append({'name': name, 'url': self.asset(location/name, report=name.endswith('.html'))})
        result['request'] = self.asset(job/config['request_file'])
        result['prompt'] = self.asset(self.root/'Prompt_film_translation_v1.txt')
        result['preview_video'] = self.asset(job/'renders'/config['render_name']/'preview.vi.mp4')
        result['next_names'] = self.next_names(config)
        from film_ui_ai_review import state as ai_state
        result.update(ai_state(self, config, data))
        result['review_waiting'] = (not result['job_exists'] and
            (any(r['decision'] == 'review' for r in result['style']) or bool(result.get('overlaps'))))
        return result

    def next_names(self, config):
        _, job = self.roots(config)
        project_root = workflow(config).path(config['project_root'])
        def free(base, exists):
            if not exists(base):
                return base
            stem = re.sub(r'_v\d+$', '', base)
            i = 2
            while exists(stem+'_v'+str(i)):
                i += 1
            return stem+'_v'+str(i)
        render = free(config['render_name'], lambda n: (job/'renders'/n).exists())
        package_stem = free(Path(config['package_file']).stem, lambda n: (job/(n+'.json')).exists())
        project = free(config['project_name'], lambda n: (project_root/n).exists())
        return {'render_name': render, 'package_file': package_stem+'.json', 'project_name': project}

    def confirmed_lane(self, config):
        from film_confirmed_lane import context
        source, _ = self.roots(config)
        if not (source/'dialogue.json').is_file():
            raise ValueError('Run Prepare / Find lane first, then confirm the Chinese subtitle lane for this video.')
        if not (source/'subtitle-lanes.json').is_file():
            raise ValueError('Wait for Prepare / Find lane to finish, then review and confirm the Chinese subtitle lane.')
        if not config.get('subtitle_lane_confirmation'):
            raise ValueError('Confirm the Chinese subtitle lane on the OCR page first.')
        confirmation_path = workflow(config).path(config['subtitle_lane_confirmation'])
        if not confirmation_path.is_file():
            raise ValueError('Chinese subtitle lane is not confirmed for this video. Review the lane images '
                             'and confirm on the OCR page; the confirmation file is generated automatically.')
        evidence = context(confirmation_path,
                           f.read_json(source/'dialogue.json')['source'])
        if evidence['lane']['id'] != config.get('subtitle_lane'):
            raise ValueError('Selected lane changed. Confirm the Chinese subtitle lane again.')
        return evidence

    def write_config(self, path, value, *, overwrite=False):
        self.validate_config(value)
        if path.exists():
            if not overwrite:
                raise ValueError('Config exists. Open it instead.')
            f.atomic_json(self.directory/('config-backup-'+stamp()+'.json'), f.read_json(path))
        f.atomic_json(path, value)

    def command(self, script, *args):
        return [sys.executable, '-B', '-u', '-X', 'utf8', str(self.root/script), *map(str, args)]

    def snapshot(self, config):
        path = self.directory/('config-run-'+stamp()+'.json')
        f.atomic_json(path, config)
        return path

    def stage(self, name, config_path, *flags):
        return self.command('film_workflow.py', name, '--config', config_path, *flags)

    def start_action(self, config, body):
        action = body['action']
        from film_ui_ai_review import start as ai_start
        if action in ('ai-review-export', 'ai-review-publish'):
            return ai_start(self, config, body)
        confirmations = {'ocr': 'roi', 'export': 'captions', 'audio': 'wording', 'rebuild': 'wording', 'review-background': 'background'}
        _, current_job = self.roots(config)
        ai_draft = bool(optional(current_job/'dialogue.json', {}).get('ai_review'))
        if ai_draft:
            for name in ('export', 'audio', 'rebuild'):
                confirmations.pop(name, None)
        if action in confirmations and body.get('confirmed') is not True:
            raise ValueError('Explicit review confirmation is required: '+confirmations[action])
        source, job = self.roots(config)
        if action in ('export', 'import-translation', 'audio', 'render', 'package',
                      'capcut', 'review-background', 'timing', 'rebuild', 'recheck') and not (job/'dialogue.json').is_file():
            raise ValueError('OCR job is not published yet. Click "Import audit da co" '
                             'to apply saved caption edits and create the job before Export. '
                             'No Paddle OCR rerun is needed.')
        if action in ('ocr', 'import-ocr', 'reanalyze-ocr') and config.get('subtitle_language_filter') == 'confirmed-lane':
            self.confirmed_lane(config)
        snapshot = self.snapshot(config)
        flags = {'ocr': '--roi-reviewed', 'export': '--captions-reviewed', 'audio': '--wording-reviewed'}
        if ai_draft:
            flags.pop('export', None)
            flags.pop('audio', None)
        if action in ('prepare', 'asr', 'hybrid', 'ocr', 'export', 'audio', 'render', 'package', 'capcut'):
            if action == 'export' and (job/config['request_file']).exists():
                from film_translation import request_payload
                if f.read_json(job/config['request_file']) == request_payload(f.read_json(job/'dialogue.json')):
                    return {'message': 'Current request already exists and matches the script.'}
                raise ValueError('Request is stale. Set a new request filename in Configuration.')
            commands = [self.stage(action, snapshot, *([flags[action]] if action in flags else []))]
        elif action == 'review-background':
            commands = [self.command('filmdub.py', 'review-background', '--job', config['ocr_job'], '--no-source-speech', '--effects-ok')]
        elif action == 'timing':
            commands = [self.command('filmdub.py', 'timing', '--job', config['ocr_job'], '--max-tempo', config['max_tempo'])]
        elif action == 'rebuild':
            commands = ([self.command('filmdub.py', 'approve-audition', '--job', config['ocr_job'])] if not ai_draft else []) + [
                self.command('filmdub.py', 'generate', '--job', config['ocr_job'], '--for-review', '--max-tempo', config['max_tempo']),
                *([self.stage('render', snapshot)] if not ai_draft else [])]
        elif action in ('import-ocr', 'reanalyze-ocr'):
            audit = self.audit(config)
            if not audit:
                raise ValueError('Choose a completed OCR audit.')
            if (job/'dialogue.json').exists():
                raise ValueError('OCR job exists. Use a new OCR job name before reclassification/import.')
            m = f.read_json(audit/'manifest.json')
            options = workflow(config).crop_options()
            sp, sr = self.style(audit)
            if action == 'import-ocr' and sr and (sp.parent/'decisions.reviewed.json').exists():
                options += ['--subtitle-decisions', str(sp.parent/'decisions.reviewed.json')]
            if action == 'import-ocr' and (audit/'caption-edits.ui.json').exists():
                options += ['--caption-edits', str(audit/'caption-edits.ui.json')]
            commands = [self.command('film_ocr.py', 'import', '--job', config['source_job'], '--new-job', config['ocr_job'],
                        '--audit-dir', audit, '--roi', *m['roi'], *options,
                        *(['--review-only'] if action == 'reanalyze-ocr' else []))]
        elif action == 'import-translation':
            from film_translation import imported_dialogue
            payload = body.get('translation')
            imported_dialogue(f.read_json(job/'dialogue.json'), payload)
            path = job/config['translations_file']
            if path.exists() and f.read_json(path) != payload:
                raise ValueError('Translation filename exists with different data. Set a new filename first.')
            if not path.exists():
                f.atomic_json(path, payload)
            commands = [self.stage('import', snapshot)]
        elif action == 'recheck':
            from film_ocr_recheck import make_plan
            data = f.read_json(job/'dialogue.json')
            report = optional(job/'render-timing-issues.json')
            if ai_draft and body.get('ids'):
                report = None
            elif not report:
                raise ValueError('Run Render first to produce the timing evidence required by recheck.')
            plan = make_plan(data, report, line_ids=body.get('ids'), padding=1.0)
            plan['job'] = config['ocr_job']
            directory = job/('ocr-recheck-'+stamp())
            f.atomic_json(directory/'plan.json', plan)
            commands = [self.command('film_ocr_recheck.py', 'run', '--plan', directory/'plan.json')]
        else:
            raise ValueError('Unsupported action.')
        return self.tasks.start(action, commands, {'config': str(self.config_path), 'job': config['ocr_job'],
                                                   'revision': self.revision(config), 'snapshot': str(snapshot)})

    def api(self, route, body):
        with self.lock:
            if route == 'stop':
                self.tasks.stop()
                return {'message': 'Stopping the owned task process tree.'}
            self.require_idle()
            if route == 'open':
                path = Path(body['path'])
                path = (path if path.is_absolute() else self.root/path).resolve()
                if path.suffix != '.json' or not path.is_relative_to(self.root):
                    raise ValueError('Choose a config JSON inside FilmDubLab.')
                value = f.read_json(path)
                self.validate_config(value)
                self.config_path, self.audit_name = path, None
                self.assets.clear()
                self.previews.clear()
                return {'message': 'Opened config.'}
            if route == 'create':
                value = body['config']
                name = f.safe_id(body['name'])
                path = self.root/'configs'/(name+'.json')
                self.write_config(path, value)
                self.config_path, self.audit_name = path, None
                self.assets.clear()
                return {'message': 'Created config.'}
            config = self.check(body)
            if route.startswith('ai-review-'):
                from film_ui_ai_review import mutate
                return mutate(self, config, route, body)
            if route == 'confirm-lane':
                if body.get('confirmed') is not True:
                    raise ValueError('Review the lane images and explicitly confirm Chinese subtitles.')
                source, job = self.roots(config)
                if (job/'dialogue.json').exists():
                    raise ValueError('Choose a new OCR job before changing subtitle classification.')
                audit = self.audit(config)
                if audit and (audit/'caption-edits.ui.json').exists():
                    raise ValueError('Caption edits exist. Resolve them before changing the lane filter.')
                report = f.read_json(source/'subtitle-lanes.json')
                if body.get('lanes_revision') != f.digest(report):
                    raise ValueError('Lane report changed. Reload and review again.')
                if report['source'] != f.read_json(source/'dialogue.json')['source']:
                    raise ValueError('Lane report belongs to another source.')
                from film_confirmed_lane import confirmation
                value = confirmation(report, body['lane_id'])
                path = source/('chinese-lane-confirmation-'+f.digest(value)[:16]+'.json')
                f.atomic_json(path, value)
                config.update(subtitle_lane=body['lane_id'], chinese_roi='auto',
                              subtitle_language_filter='confirmed-lane', subtitle_lane_confirmation=str(path))
                self.write_config(self.config_path, config, overwrite=True)
                return {'message': 'Chinese lane confirmed. Reanalyze the audit before importing.'}
            if route == 'config':
                self.write_config(self.config_path, body['config'], overwrite=True)
                self.audit_name = None
                self.assets.clear()
                return {'message': 'Saved config.'}
            if route == 'audit':
                if body['name'] not in [p.name for p in self.audits(config)]:
                    raise ValueError('Unknown audit.')
                self.audit_name = body['name']
                return {'message': 'Selected audit.'}
            if route == 'decisions':
                audit = self.audit(config)
                sp, sr = self.style(audit)
                if not sr or body.get('signature') != sr['signature']:
                    raise ValueError('Subtitle style signature changed. Reload.')
                from film_subtitle_style import apply_decisions
                value = {'signature': sr['signature'], 'decisions': body['decisions']}
                apply_decisions(f.read_json(audit/'paddle.timeline.json'), sr, value)
                path = sp.parent/'decisions.reviewed.json'
                if path.exists():
                    f.atomic_json(sp.parent/('decisions.backup-'+stamp()+'.json'), f.read_json(path))
                if (audit/'caption-edits.ui.json').exists():
                    raise ValueError('Candidate edits already exist. Resolve them before changing classifications.')
                f.atomic_json(path, value)
                return {'message': 'Decisions saved. Import uses the existing OCR.'}
            if route == 'save-edit':
                operation = copy.deepcopy(body['operation'])
                operation['reason'] = 'User applied caption changes in Film UI.'
                result = self.api('preview-edit', {**body, 'operation': operation})
                try:
                    return self.api('apply-edit', {'revision': body['revision'],
                        'preview_id': result['preview_id'], 'confirmed': True})
                finally:
                    self.previews.pop(result['preview_id'], None)
            if route == 'preview-edit':
                data, mode, location = self.load_rows(config)
                if not data:
                    raise ValueError('No editable captions yet.')
                if f.file_hash(data['source']['path']) != data['source']['sha256']:
                    raise ValueError('Source video changed. Do not apply edits from this review.')
                after, summary = edit_dialogue(data, body['operation'],
                    allow_remaining_overlaps=mode == 'audit' or bool(data.get('ai_review')))
                pending = []
                if mode == 'job':
                    from film_ocr_repairs import prepare_reuse, estimate_timing
                    catalog, _, pending = prepare_reuse(location, data, after, {}, f.records(location))
                    summary['timing'] = estimate_timing(after, catalog, config['max_tempo'])
                summary['pending_tts'] = pending
                key = secrets.token_hex(16)
                self.previews[key] = {'revision': body['revision'], 'operation': body['operation'], 'before': data,
                                      'after': after, 'mode': mode, 'location': location}
                return {'preview_id': key, 'summary': summary}
            if route == 'apply-edit':
                if body.get('confirmed') is not True:
                    raise ValueError('Confirm source review before applying.')
                preview = self.previews.get(body.get('preview_id'))
                if not preview or preview['revision'] != body['revision']:
                    raise ValueError('Preview is stale. Preview again.')
                before, after, location = preview['before'], preview['after'], preview['location']
                if f.file_hash(before['source']['path']) != before['source']['sha256']:
                    raise ValueError('Source video changed since preview.')
                if preview['mode'] == 'job':
                    from film_ocr_repairs import prepare_reuse, commit
                    catalog = f.records(location)
                    updated, transfers, _ = prepare_reuse(location, before, after, {}, catalog)
                    backup = commit(location, before, after, catalog, updated, transfers, preview['operation'])
                else:
                    path = location/'caption-edits.ui.json'
                    raw = self.filtered_raw(config, location)
                    rows = self.audit_rows(config, location, raw)
                    manifest = f.read_json(location/'manifest.json')
                    patch = append_candidate_edit(rows, manifest['source'], manifest['roi'], raw,
                                                  optional(path), preview['operation'])
                    backup = location/('caption-edits.backup-'+stamp()+'.json')
                    if path.exists():
                        f.atomic_json(backup, f.read_json(path))
                    f.atomic_json(path, patch)
                self.previews.clear()
                return {'message': 'Applied reviewed edit. Prior outputs are unchanged.', 'backup': str(backup)}
            if route == 'action':
                return self.start_action(config, body)
            raise ValueError('Unknown API route.')


class Handler(BaseHTTPRequestHandler):
    server_version = 'FilmDubLocal/1'

    def log_message(self, *args):
        pass

    @property
    def app(self):
        return self.server.app

    def authorize(self, *, mutation=False, public=False):
        origin = 'http://127.0.0.1:'+str(self.server.server_port)
        if self.headers.get('Host') != origin.removeprefix('http://'):
            raise PermissionError('Invalid Host')
        if self.headers.get('Origin') not in (None, origin):
            raise PermissionError('Invalid Origin')
        if self.headers.get('Sec-Fetch-Site') == 'cross-site':
            raise PermissionError('Cross-site request refused')
        if not public:
            cookie = SimpleCookie(self.headers.get('Cookie', ''))
            if not cookie.get('film_session') or not secrets.compare_digest(cookie['film_session'].value, self.server.token):
                raise PermissionError('Open the application homepage first')
        if mutation and not secrets.compare_digest(self.headers.get('X-Film-Token', ''), self.server.token):
            raise PermissionError('Missing session token')

    def send_headers(self, status, mime, length, *, extra=None, sandbox=False):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(length))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy',
            "sandbox allow-same-origin; default-src 'self'; img-src 'self'; style-src 'unsafe-inline'" if sandbox else
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def json_response(self, value, status=200):
        data = json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8')
        self.send_headers(status, 'application/json; charset=utf-8', len(data))
        self.wfile.write(data)

    def serve_file(self, path, *, sandbox=False):
        length = path.stat().st_size
        start, end, status = 0, length-1, 200
        extra = {'Accept-Ranges': 'bytes', 'Content-Disposition': "inline; filename*=UTF-8''"+quote(path.name)}
        requested = self.headers.get('Range')
        if requested:
            match = re.fullmatch(r'bytes=(\d*)-(\d*)', requested)
            if not match or not any(match.groups()):
                raise ValueError('Unsupported byte range')
            a, b = match.groups()
            if a:
                start, end = int(a), min(int(b), end) if b else end
            else:
                start = max(0, length-int(b))
            if start > end or start >= length:
                self.send_headers(416, 'text/plain', 0, extra={'Content-Range': f'bytes */{length}'})
                return
            status = 206
            extra['Content-Range'] = f'bytes {start}-{end}/{length}'
        mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        if mime.startswith('text/'):
            mime += '; charset=utf-8'
        self.send_headers(status, mime, max(0, end-start+1), extra=extra, sandbox=sandbox)
        with path.open('rb') as stream:
            stream.seek(start)
            remaining = end-start+1
            while remaining > 0:
                block = stream.read(min(1024*256, remaining))
                if not block:
                    break
                self.wfile.write(block)
                remaining -= len(block)

    def do_GET(self):
        try:
            path = unquote(urlparse(self.path).path)
            self.authorize(public=path == '/')
            if path == '/':
                data = (self.app.root/'film_ui_assets/index.html').read_text('utf-8').replace('__TOKEN__', self.server.token).encode('utf-8')
                self.send_headers(200, 'text/html; charset=utf-8', len(data), extra={
                    'Set-Cookie': 'film_session='+self.server.token+'; HttpOnly; SameSite=Strict; Path=/'})
                self.wfile.write(data)
            elif path == '/api/state':
                with self.app.lock:
                    self.json_response(self.app.state())
            elif path == '/api/task':
                self.json_response(self.app.tasks.status())
            elif path in ('/app.js', '/app.css', '/icons.js', '/ai-review.js'):
                self.serve_file(self.app.root/'film_ui_assets'/path[1:])
            elif path.startswith(('/media/', '/report/')):
                parts = path.split('/')
                item = self.app.assets.get(parts[2])
                if not item:
                    raise PermissionError('Asset is not registered for this workspace')
                target, report = item
                if report:
                    target = f.inside(target.parent, '/'.join(parts[3:]))
                    if target.suffix.lower() not in ('.html', '.jpg', '.png', '.json', '.jpeg'):
                        raise PermissionError('Unsupported report resource')
                elif len(parts) != 3:
                    raise PermissionError('Invalid media URL')
                self.serve_file(target, sandbox=report)
            else:
                self.json_response({'error': 'Not found'}, 404)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except (ValueError, KeyError, TypeError, OSError) as exc:
            self.json_response({'error': str(exc)}, 403 if isinstance(exc, PermissionError) else 400)

    def do_POST(self):
        try:
            self.authorize(mutation=True)
            if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                raise ValueError('JSON body required')
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 16*1024*1024:
                raise ValueError('Request body limit is 16 MiB')
            body = json.loads(self.rfile.read(size).decode('utf-8'), parse_constant=lambda x: (_ for _ in ()).throw(ValueError('Non-finite JSON')))
            if not isinstance(body, dict):
                raise ValueError('JSON object required')
            path = urlparse(self.path).path
            if not path.startswith('/api/'):
                raise ValueError('Unknown endpoint')
            self.json_response(self.app.api(path[5:], body))
        except (ValueError, KeyError, TypeError, OSError, StopIteration) as exc:
            self.json_response({'error': str(exc)}, 403 if isinstance(exc, PermissionError) else 400)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8790)
    parser.add_argument('--config')
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    # One UI server per workspace; avoids two independent task locks.
    lock = (f.ROOT/'.film-ui.lock').open('a+b')
    if os.name == 'nt':
        import msvcrt
        try:
            # Windows denies reading another process's locked byte. Inspect size
            # without reading the range before attempting the nonblocking lock.
            if os.fstat(lock.fileno()).st_size == 0:
                lock.write(b'0')
                lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            lock.close()
            previous = optional(f.ROOT/'.film-ui/server.json', {})
            url = previous.get('url', '')
            if re.fullmatch(r'http://127\.0\.0\.1:\d+/', url):
                print('[film-ui] Already running: '+url, flush=True)
                if not args.no_browser:
                    webbrowser.open(url)
                return
            raise SystemExit('Film UI is already running. Use its existing browser tab.')
    app = Application()
    if args.config:
        app.api('open', {'path': args.config})
    try:
        server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    except OSError:
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.app, server.token = app, secrets.token_urlsafe(32)
    url = f'http://127.0.0.1:{server.server_port}/'
    f.atomic_json(app.directory/'server.json', {'pid': os.getpid(), 'url': url})
    print('[film-ui] '+url, flush=True)
    atexit.register(app.tasks.close)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.tasks.close()
        server.server_close()
        lock.close()


if __name__ == '__main__':
    main()
