"""Run the selected narration preparation steps, with a listening checkpoint."""
import argparse
from pathlib import Path
import subprocess
import sys

import filmdub as f


ROOT = Path(__file__).resolve().parent
VOICE = 'Ng\u1ecdc Huy\u1ec1n'


def prepare(args, runner=None, ask=None):
    runner = runner or subprocess.run
    ask = ask or input
    profile = getattr(args, 'pacing_profile', 'legacy')
    ceiling = f.pacing_ceiling(profile, args.max_tempo, legacy_default=2.8)
    root, _ = f.load_job(args.job)
    pacing = f.safe_id(args.pacing)
    if (root / 'pacing' / pacing).exists():
        raise ValueError('Pacing output exists; choose a new --pacing before running. Nothing changed.')

    def run(script, *options):
        command = [sys.executable, '-B', '-u', '-X', 'utf8', str(ROOT / script), *options]
        print('[film-prepare] ' + subprocess.list2cmdline(command), flush=True)
        runner(command, cwd=ROOT, check=True)

    def dub(action, *options):
        run('filmdub.py', action, '--job', args.job, *options)

    dub('cast', '--speaker', 'narrator', '--engine', 'vieneu', '--voice', VOICE)
    dub('approve-audition')
    dub('generate', '--for-review', '--max-tempo', str(ceiling))
    dub('separate')
    run('film_pacing.py', '--job', args.job, '--name', pacing,
        '--max-tempo', str(ceiling), '--pacing-profile', profile)
    root, data = f.load_job(args.job)
    background = f.inside(root, data['background']['path'])
    print(f'[film-prepare] Listen to background: {background}', flush=True)
    print(f'[film-prepare] Listen to pacing: {root / "pacing" / pacing / "listen.html"}', flush=True)
    try:
        answer = ask('After listening: no source speech remains AND effects are OK? [y/N]: ')
    except EOFError:
        answer = ''
    if answer.strip().lower() == 'y':
        dub('review-background', '--no-source-speech', '--effects-ok')
        print('[film-prepare] Ready for a review render. No render was started.')
    else:
        print('[film-prepare] Audio saved; background review was NOT recorded. Listen before rendering.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--job', required=True)
    parser.add_argument('--pacing', default='pace_v1')
    parser.add_argument('--max-tempo', type=float, default=None)
    parser.add_argument('--pacing-profile', choices=('legacy', 'clear'), default='legacy')
    args = parser.parse_args()
    try:
        prepare(args)
    except subprocess.CalledProcessError as exc:
        print(f'[film-prepare] Stopped at failed step (exit {exc.returncode}). Later steps were not run.', file=sys.stderr)
        return exc.returncode
    except (OSError, ValueError, KeyError) as exc:
        print(f'[film-prepare] ERROR: {exc}', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print('[film-prepare] Stopped by user.', file=sys.stderr)
        return 130
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
