"""Compare three installed presets without passing accented IDs through cmd.exe."""
import argparse
import subprocess

import filmdub as f


VOICES = ('Ng\u1ecdc Huy\u1ec1n', 'Ng\u1ecdc Linh', 'Tr\u00fac Ly')


def sample(job):
    root, data = f.load_job(job)
    f.audition_approved(data)
    rows = [f.line(data, key) for key in ('line_001', 'line_010')]
    for row in rows:
        if not row.get('dub', True):
            raise ValueError(f"{row['id']}: cannot sample a non-spoken label.")
        f.validate_spoken(row)
    requests = [(row, voice, 1, 'vieneu', 'north') for voice in VOICES for row in rows]
    # One worker invocation loads the model once for all six samples.
    f.synthesize(root, requests)
    f.log(f"Listen: {root / 'listen.html'}")
    f.log('Cast, selected takes and render approvals are unchanged.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--job', required=True)
    args = parser.parse_args()
    try:
        sample(args.job)
    except (OSError, ValueError, KeyError, StopIteration, subprocess.CalledProcessError) as exc:
        parser.exit(2, f'Voice samples failed: {exc}\n')


if __name__ == '__main__':
    main()
