"""Two-stage wrapper for ChatGPT input, voice preparation and portrait karaoke projects."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

import filmdub as f

ROOT = Path(__file__).resolve().parent
SOURCE = Path(os.environ.get('FILMDUB_SOURCE_DIR', ROOT/'media'))


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage', choices=('prepare', 'pacing', 'finish'))
    p.add_argument('--job', required=True)
    p.add_argument('--vietsub', action='store_true',
                   help='Subtitles/mask with original audio only; skips TTS, separation, render and karaoke.')
    p.add_argument('--source-dir', type=Path, default=SOURCE)
    p.add_argument('--pacing', default='pace_v1')
    p.add_argument('--render', default='review_pace_v1')
    p.add_argument('--max-tempo', type=float, default=None)
    p.add_argument('--pacing-profile', choices=('legacy', 'clear'), default='legacy',
                   help='clear uses following gaps and defaults to 1.6x; legacy behavior is unchanged.')
    p.add_argument('--subtitle-format', choices=('9:16', 'template', 'region'), default='9:16',
                   help='9:16 for portrait source; template keeps the existing look placement for other sources.')
    p.add_argument('--subtitle-rect', nargs='+', metavar='VALUE',
                   help='auto for one fixed region, auto-per-caption for separate regions, or X Y WIDTH HEIGHT.')
    p.add_argument('--project-name', help='Defaults to --job; existing projects are never overwritten.')
    p.add_argument('--template-project', type=Path, default=Path(os.environ.get(
        'FILMDUB_CAPCUT_TEMPLATE_PROJECT',
        Path(os.environ.get('LOCALAPPDATA', ''))/'CapCut/User Data/Projects/com.lveditor.draft/sr14_end')))
    p.add_argument('--resume-from', choices=('prepare', 'render', 'align', 'build'),
                   help='Skip completed steps explicitly; does not overwrite their outputs.')
    return p


def run(args, runner=None, ask=None):
    runner = runner or subprocess.run
    ask = ask or input
    job = f.safe_id(args.job)
    f.safe_id(args.pacing)
    f.safe_id(args.render)
    if args.vietsub and args.stage == 'pacing':
        raise ValueError('--vietsub has no speech pacing step. Use prepare or finish.')
    if not args.vietsub:
        args.max_tempo = f.pacing_ceiling(args.pacing_profile, args.max_tempo, legacy_default=2.8)
    from film_auto_subtitle_rect import parse_rect
    args.subtitle_rect = parse_rect(args.subtitle_rect)
    if args.subtitle_rect in ('auto', 'auto-per-caption'):
        args.subtitle_format = 'region'
    if args.subtitle_format == 'region' and args.subtitle_rect is None:
        raise ValueError('--subtitle-format region requires --subtitle-rect X Y WIDTH HEIGHT.')
    if args.subtitle_rect is not None and args.subtitle_format == 'template':
        raise ValueError('--subtitle-rect requires --subtitle-format region or 9:16.')
    stages = ({'prepare': ['import'], 'finish': ['build']} if args.vietsub else
              {'prepare': ['import', 'prepare'], 'pacing': ['pacing'], 'finish': ['render', 'align', 'build']})[args.stage]
    if args.resume_from:
        if args.resume_from not in stages:
            raise ValueError('--resume-from does not belong to this stage.')
        stages = stages[stages.index(args.resume_from):]
    control = ROOT/'.venvs/control/Scripts/python.exe'
    capcut = ROOT/'.venvs/capcut/Scripts/python.exe'
    for python in ([control] + ([capcut] if 'build' in stages else [])):
        if not python.is_file():
            raise ValueError('Missing environment: '+str(python))
    if 'import' in stages:
        for ext in ('.json', '.mp4'):
            path = args.source_dir/(job+ext)
            if not path.is_file():
                raise ValueError('Input not found: '+str(path))
    if 'build' in stages:
        for name in ('draft_content.json', 'draft_meta_info.json'):
            if not (args.template_project/name).is_file():
                raise ValueError('Template file not found: '+str(args.template_project/name))

    commands = {
        'import': ('film_chatgpt_input.py', [str(args.source_dir/(job+'.json')), '--video',
                   str(args.source_dir/(job+'.mp4')), '--job', job]),
        'prepare': ('prepare_voice.py', ['--job', job, '--pacing', args.pacing,
                    '--max-tempo', str(args.max_tempo), '--pacing-profile', args.pacing_profile]),
        'pacing': ('film_pacing.py', ['--job', job, '--name', args.pacing,
                   '--max-tempo', str(args.max_tempo), '--pacing-profile', args.pacing_profile]),
        'render': ('filmdub.py', ['render', '--job', job, '--name', args.render, '--for-review',
                   '--background-gain-db', '-6', '--timing-window', 'following-gap',
                   '--max-tempo', str(args.max_tempo), '--pacing', args.pacing, '--pacing-profile', args.pacing_profile]),
        'align': ('film_karaoke_align.py', ['--job', job, '--render', args.render]),
        'build': ('build_film_voice_project.py', ['--job', job, '--render', args.render,
                  '--template-project', str(args.template_project), '--project-name', args.project_name or job,
                  '--with-subtitles', '--subtitle-format', args.subtitle_format, '--karaoke', '--karaoke-review',
                  '--original-gain-db', '-18', '--dialogue-gain-db', '6', '--install']),
    }
    if args.vietsub:
        commands['build'] = ('build_film_voice_project.py', ['--job', job, '--vietsub',
            '--template-project', str(args.template_project), '--project-name', args.project_name or job,
            '--subtitle-format', args.subtitle_format, '--install'])
    if args.subtitle_rect is not None:
        commands['build'][1].extend(['--subtitle-rect', *([args.subtitle_rect] if isinstance(args.subtitle_rect, str)
                                                       else map(str, args.subtitle_rect))])
    for stage in stages:
        if stage == 'build':
            print('[voice-pipeline] Building automatically; original audio stays at 100%.' if args.vietsub else
                  '[voice-pipeline] Building automatically.', flush=True)
        script, options = commands[stage]
        command = [str(capcut if stage == 'build' else control), '-B', '-u', '-X', 'utf8',
                   str(ROOT/script), *options]
        print('[voice-pipeline] '+stage+': '+subprocess.list2cmdline(command), flush=True)
        result = runner(command, cwd=ROOT, check=False)
        if stage == 'align' and result.returncode == 3:
            # Explicit review mode still validates report freshness/coverage in the builder.
            print('[voice-pipeline] Alignment needs review. Building KARAOKE PREVIEW only: '
                  'invalid timing stays white; low-score timing has warnings.', flush=True)
        elif result.returncode:
            print(f'[voice-pipeline] Stopped at {stage} (exit {result.returncode}). Later steps not run.', flush=True)
            return result.returncode
    return 0


def main():
    args = parser().parse_args()
    try:
        return run(args)
    except (OSError, ValueError, KeyError) as exc:
        print('[voice-pipeline] ERROR: '+str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    raise SystemExit(main())
