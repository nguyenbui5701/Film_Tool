"""Stream subprocess output while retaining only bounded failure diagnostics."""
import codecs
from collections import deque
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import filmdub as f


class Diagnostics:
    def __init__(self):
        self.tail = deque(maxlen=12)
        self.errors = deque(maxlen=100)
        self.reports = set()
        self.pending = ''

    def line(self, value):
        value = value.strip()
        if not value:
            return
        self.tail.append(value[:2000])
        if re.search(r'failed|error:|exception|needs.review|need review|fewer than|unsafe|outside|'
                     r'cannot|no stable|incomplete|exceed|stopped at', value, re.I):
            self.errors.append(value[:2000])
        for path in re.findall(r'(?:Report:|report:)\s*(.+?\.json)(?=;|\s*$)', value):
            self.reports.add(path)

    def feed(self, text):
        self.pending += text
        while '\n' in self.pending or '\r' in self.pending:
            row, self.pending = re.split(r'[\r\n]', self.pending, maxsplit=1)
            self.line(row)
        # Bound progress messages without line breaks.
        if len(self.pending) > 8192:
            self.line(self.pending[:8192])
            self.pending = self.pending[8192:]

    def finish(self):
        self.line(self.pending)
        return {'messages': list(dict.fromkeys(self.errors or self.tail)), 'reports': sorted(self.reports)}


def run_capture(command, *, cwd=None, check=False):
    diagnostics = Diagnostics()
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
    # stdin is inherited; read1 also displays prompts without waiting for a newline.
    with subprocess.Popen(command, cwd=cwd, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT) as process:
        try:
            while True:
                chunk = process.stdout.read1(4096)
                if not chunk:
                    break
                text = decoder.decode(chunk)
                sys.stdout.write(text)
                sys.stdout.flush()
                diagnostics.feed(text)
            diagnostics.feed(decoder.decode(b'', final=True))
            code = process.wait()
        except KeyboardInterrupt:
            if os.name == 'nt' and process.poll() is None:
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            elif process.poll() is None:
                process.terminate()
            process.wait()
            raise
    result = subprocess.CompletedProcess(command, code)
    result.failure_details = diagnostics.finish() if code else {}
    if code and check:
        raise subprocess.CalledProcessError(code, command)
    return result


def write_summary(folder, report, root):
    lines = ['# Batch Failure Summary', '', 'Only failed/review/interrupted jobs are included. '
             'Source files, translations and successful outputs were not changed.', '']
    failed = [j for j in report['jobs'] if j['status'] in ('failed', 'needs_review', 'interrupted')]
    for item in failed:
        lines.extend([f"## {item['job']} ({item['status']}, exit {item.get('exit_code', '?')})",
                      f"Stage: {item.get('stopped_at', '?')}"])
        if item.get('error'):
            lines.append(item['error'])
        for step in item['results']:
            if step.get('exit_code', 0) == 0:
                continue
            lines.extend(['', 'Retry after correcting the issue (existing outputs are not overwritten):',
                          '```powershell', '.\\run_voice_pipeline.cmd '+
                          subprocess.list2cmdline(next(s['argv'] for s in item['steps'] if s['stage'] == step['stage'])),
                          '```'])
            commands = [c for c in step['commands'] if c.get('exit_code', 0)]
            for call in commands:
                details = call.get('failure_details', {})
                lines.extend(details.get('messages', []))
                for filename in details.get('reports', []):
                    path = Path(filename).resolve()
                    # Never attach unrelated or stale job reports found by a directory scan.
                    job_root = (root/'jobs'/item['job']).resolve()
                    if not path.is_relative_to(job_root) or path.name != 'regions.json':
                        continue
                    try:
                        data = f.read_json(path)
                    except (OSError, ValueError):
                        continue
                    source = data.get('spec', {}).get('source', {})
                    lines.append('Source: '+str(source.get('path', 'unknown')))
                    lines.append('Review: '+str(path.with_name('review.html')))
                    bounds = data.get('spec', {}).get('caption_bounds', {})
                    for key, issue in data.get('issues', {}).items():
                        samples = [s for s in data.get('spec', {}).get('samples', []) if s['id'] == key]
                        scales = sorted({t.get('scale', 2) for a in data.get('scale_retries', [])
                                         for t in a['tasks'] if t['id'] == key})
                        text = samples[0]['text'] if samples else ''
                        lines.append(f'- {key}: {issue} | source={text!r} | frames={bounds.get(key)} | retry_scales={scales}')
            if not commands and not item.get('error'):
                lines.append('No child diagnostic was captured; see report.json for the interrupted step.')
        lines.append('')
    if not failed:
        lines.append('No failed jobs.')
    path = folder/'errors.md'
    fd, temporary = tempfile.mkstemp(prefix='errors-', suffix='.tmp', dir=folder)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write('\n'.join(lines)+'\n')
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return path
