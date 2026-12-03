"""Sequential multi-video runner over the existing voice/vietsub pipeline."""
import argparse
from datetime import datetime
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

import filmdub as f
import voice_pipeline as pipeline
from voice_failure_report import run_capture, write_summary

ROOT = Path(__file__).resolve().parent
OPTIONS = ('source_dir', 'vietsub', 'pacing', 'render', 'max_tempo', 'pacing_profile',
           'subtitle_format', 'subtitle_rect', 'project_name', 'template_project', 'resume_from')
PATH_OPTIONS = ('source_dir', 'template_project')


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage', choices=('prepare', 'pacing', 'finish', 'all'))
    p.add_argument('--config', type=Path, default=ROOT/'voice_batch.json')
    p.add_argument('--only', nargs='+', help='Run only these job IDs from the list.')
    p.add_argument('--dry-run', action='store_true', help='Print planned commands only; no jobs or reports created.')
    p.add_argument('--stop-on-error', action='store_true', help='Stop the entire batch after the first failed job.')
    for option in OPTIONS:
        kwargs = {'default': None}
        if option == 'vietsub':
            kwargs['action'] = argparse.BooleanOptionalAction
        elif option == 'subtitle_rect':
            kwargs['nargs'] = '+'
        p.add_argument('--'+option.replace('_', '-'), **kwargs)
    return p


def expand_path(value, parent):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Paths must be non-empty strings.')
    path = Path(os.path.expandvars(value)).expanduser()
    return (path if path.is_absolute() else parent/path).resolve()


def option_args(settings, parent, job):
    unknown = set(settings)-set(OPTIONS)
    if unknown:
        raise ValueError('Unknown batch options: '+', '.join(sorted(unknown)))
    result = []
    for key, value in settings.items():
        if key == 'vietsub':
            if type(value) is not bool:
                raise ValueError('vietsub must be true or false.')
            if value:
                result.append('--vietsub')
            continue
        if value is None:
            continue
        if key in PATH_OPTIONS:
            value = str(expand_path(value, parent))
        if key == 'project_name':
            if not isinstance(value, str):
                raise ValueError('project_name must be text.')
            value = value.replace('{job}', job)
            if (not value.strip() or value != value.strip() or value.endswith('.')
                    or re.search(r'[<>:"/\\|?*\x00-\x1f{}]', value)):
                raise ValueError('Use a valid project_name, optionally containing {job}.')
        if key == 'subtitle_rect':
            if value in ('auto', 'auto-per-caption'):
                values = [value]
            elif isinstance(value, list) and value:
                values = [str(v) for v in value]
            else:
                raise ValueError('subtitle_rect must be "auto", "auto-per-caption" or [x, y, width, height].')
        else:
            if isinstance(value, (list, dict, bool)):
                raise ValueError('Invalid scalar option: '+key)
            values = [str(value)]
        result.extend(['--'+key.replace('_', '-'), *values])
    return result


def plan(args):
    config = args.config.resolve()
    data = f.read_json(config)
    if not isinstance(data, dict) or set(data)-{'defaults', 'jobs'}:
        raise ValueError('Batch JSON must contain defaults and jobs only.')
    defaults, entries = data.get('defaults', {}), data.get('jobs')
    if not isinstance(defaults, dict) or not isinstance(entries, list) or not entries:
        raise ValueError('Supply a defaults object and a non-empty jobs list.')
    overrides = {key: getattr(args, key) for key in OPTIONS if getattr(args, key) is not None}
    # Command-line relative paths are relative to the shell, not the config file.
    for key in PATH_OPTIONS:
        if key in overrides:
            overrides[key] = str(expand_path(overrides[key], Path.cwd()))
    wanted = set(args.only or [])
    if args.only and len(wanted) != len(args.only):
        raise ValueError('--only contains duplicate job IDs.')
    jobs, seen, projects = [], set(), set()
    for entry in entries:
        if isinstance(entry, str):
            entry = {'job': entry}
        if not isinstance(entry, dict) or set(entry)-set(OPTIONS)-{'job', 'video'}:
            raise ValueError('Each job must be an ID or an object with job/video and supported options.')
        settings = {**defaults, **{k: v for k, v in entry.items() if k in OPTIONS}, **overrides}
        job = entry.get('job')
        if 'video' in entry:
            video = expand_path(entry['video'], config.parent)
            if video.suffix.lower() != '.mp4':
                raise ValueError('Batch video paths must be MP4; JSON must have the same basename.')
            if job is not None and job != video.stem:
                raise ValueError('job must match the MP4/JSON basename: '+video.stem)
            if 'source_dir' in overrides and Path(overrides['source_dir']) != video.parent:
                raise ValueError('--source-dir conflicts with an explicit video path.')
            job, settings['source_dir'] = video.stem, str(video.parent)
        if not isinstance(job, str):
            raise ValueError('Every entry needs job or video.')
        f.safe_id(job)
        if job.casefold() in seen:
            raise ValueError('Duplicate job ID (Windows case-insensitive): '+job)
        seen.add(job.casefold())
        arguments = option_args(settings, config.parent, job)
        stages = ('prepare', 'finish') if args.stage == 'all' else (args.stage,)
        steps = []
        for stage in stages:
            try:
                parsed = pipeline.parser().parse_args([stage, '--job', job, *arguments])
            except SystemExit as exc:
                raise ValueError('Invalid options for job '+job) from exc
            if parsed.vietsub and stage == 'pacing':
                raise ValueError('Vietsub has no pacing stage: '+job)
            allowed = {'prepare': (() if parsed.vietsub else ('prepare',)),
                       'pacing': (), 'finish': ('build',) if parsed.vietsub else ('render', 'align', 'build')}
            if parsed.resume_from and parsed.resume_from not in allowed[stage]:
                raise ValueError('resume_from does not belong to '+stage+' for '+job)
            if parsed.max_tempo is not None:
                f.validate_max_tempo(parsed.max_tempo)
            from film_auto_subtitle_rect import parse_rect
            rect = parse_rect(parsed.subtitle_rect)
            if parsed.subtitle_format == 'region' and rect is None:
                raise ValueError('Region layout requires subtitle_rect for '+job)
            if rect is not None and not isinstance(rect, str) and parsed.subtitle_format == 'template':
                raise ValueError('Manual subtitle_rect requires region or 9:16 for '+job)
            steps.append({'stage': stage, 'argv': [stage, '--job', job, *arguments]})
        if wanted and job not in wanted:
            continue
        if 'finish' in stages:
            name = parsed.project_name or job
            if name.casefold() in projects:
                raise ValueError('Duplicate destination project: '+name+'; use {job} in project_name.')
            projects.add(name.casefold())
        jobs.append({'job': job, 'steps': steps})
    unknown = wanted-{entry['job'] for entry in jobs}
    if unknown:
        raise ValueError('Unknown --only job IDs: '+', '.join(sorted(unknown)))
    return config, data, jobs


def run(args, execute=None):
    execute = execute or pipeline.run
    config, config_data, jobs = plan(args)
    for item in jobs:
        for step in item['steps']:
            print('[voice-batch] '+subprocess.list2cmdline(['run_voice_pipeline.cmd', *step['argv']]), flush=True)
    if args.dry_run:
        print('[voice-batch] Dry run only; no processing or approvals performed.', flush=True)
        return 0
    folder = ROOT/'batch-runs'/(datetime.now().strftime('%Y%m%d-%H%M%S-')+uuid.uuid4().hex[:8])
    folder.mkdir(parents=True)
    report = {'type': 'filmdub-voice-batch-v1', 'config': str(config), 'config_snapshot': config_data,
              'stage': args.stage, 'started': datetime.now().isoformat(),
              'jobs': [{**item, 'status': 'pending', 'results': []} for item in jobs]}
    path = folder/'report.json'
    f.atomic_json(path, report)
    interrupted = False
    for index, item in enumerate(report['jobs'], 1):
        item.update(status='running', started=datetime.now().isoformat())
        f.atomic_json(path, report)
        started = time.monotonic()
        print(f"[voice-batch] {index}/{len(jobs)}: {item['job']}", flush=True)
        try:
            for step in item['steps']:
                result = {'stage': step['stage'], 'status': 'running', 'commands': []}
                item['results'].append(result)
                f.atomic_json(path, report)

                def tracked(command, **kwargs):
                    # Stream output; retain only concise failure diagnostics.
                    call = {'argv': command, 'status': 'running'}
                    result['commands'].append(call)
                    f.atomic_json(path, report)
                    process = run_capture(command, **kwargs)
                    call.update(status='finished', exit_code=process.returncode)
                    if process.returncode:
                        call['failure_details'] = getattr(process, 'failure_details', {})
                    f.atomic_json(path, report)
                    return process

                code = execute(pipeline.parser().parse_args(step['argv']), runner=tracked)
                result.update(status='success' if code == 0 else 'needs_review' if code == 3 else 'failed', exit_code=code)
                f.atomic_json(path, report)
                if code:
                    item.update(status=result['status'], exit_code=code, stopped_at=step['stage'])
                    if code in (130, -1073741510, 3221225786):
                        interrupted = True
                        item['status'] = 'interrupted'
                    break
            else:
                item.update(status='success', exit_code=0)
        except KeyboardInterrupt:
            interrupted = True
            item.update(status='interrupted', exit_code=130, stopped_at=step['stage'])
            result.update(status='interrupted', exit_code=130)
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
            item.update(status='failed', exit_code=2, error=str(exc), stopped_at=step['stage'])
            result.update(status='failed', exit_code=2, error=str(exc))
            print('[voice-batch] '+item['job']+': '+str(exc), flush=True)
        finally:
            item['elapsed_seconds'] = round(time.monotonic()-started, 3)
            f.atomic_json(path, report)
            write_summary(folder, report, ROOT)
        if interrupted or (args.stop_on_error and item['status'] != 'success'):
            break
    for item in report['jobs']:
        if item['status'] == 'pending':
            item['status'] = 'not_run'
    report['finished'] = datetime.now().isoformat()
    report['summary'] = {status: sum(item['status'] == status for item in report['jobs'])
                         for status in ('success', 'needs_review', 'failed', 'interrupted', 'not_run')}
    f.atomic_json(path, report)
    errors_path = write_summary(folder, report, ROOT)
    for item in report['jobs']:
        print(f"[voice-batch] {item['job']}: {item['status']}"+
              (f" at {item['stopped_at']} (exit {item['exit_code']})" if item.get('stopped_at') else ''), flush=True)
    print('[voice-batch] Total='+str(len(jobs))+'; '+', '.join(f'{k}={v}' for k, v in report['summary'].items()), flush=True)
    print('[voice-batch] Report: '+str(path), flush=True)
    print('[voice-batch] Concise errors for review: '+str(errors_path), flush=True)
    if interrupted:
        return 130
    codes = [item.get('exit_code', 0) for item in report['jobs']]
    return 2 if any(code not in (0, 3) for code in codes) else 3 if 3 in codes else 0


def main():
    try:
        return run(parser().parse_args())
    except (OSError, ValueError, KeyError) as exc:
        print('[voice-batch] ERROR: '+str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    raise SystemExit(main())
