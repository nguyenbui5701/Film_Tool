"""Disposable browser acceptance, with synthetic media and no model inference."""
import copy
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

import filmdub as f
import film_ui as ui
import film_ai_review as ai
from film_subtitle_style import report_signature
from test_film_ui import config


def main():
    lab = f.ROOT
    with tempfile.TemporaryDirectory(prefix='film-ai-ui-') as temp:
        root = Path(temp)
        for script in lab.glob('*.py'):
            shutil.copy2(script, root/script.name)
        shutil.copytree(lab/'film_ui_assets', root/'film_ui_assets')
        for prompt in lab.glob('Prompt_film*.txt'):
            shutil.copy2(prompt, root/prompt.name)
        source = root/'jobs/source'; source.mkdir(parents=True)
        video = source/'fixture.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=320x240:rate=30',
                        '-t', '3', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(video)], check=True)
        for filename, length in [('original.wav', '3'), ('sample.wav', '0.4')]:
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
                            '-t', length, str(source/filename)], check=True)
        data = {'type': 'filmdub-dialogue-v1', 'source': {'path': str(video), 'sha256': f.file_hash(video),
            'width': 320, 'height': 240, 'fps': '30/1', 'frames': 90, 'duration': 3, 'video_start': 0},
            'lines': [], 'cast': {}, 'language': None, 'background': None}
        cfg = config(root); cfg.update(video=str(video), chinese_roi=[0, 160, 320, 80], subtitle_filter='white-outline')
        path = root/'config.json'; f.atomic_json(path, cfg); f.atomic_json(source/'dialogue.json', data)
        audit = source/'ocr-run-test'
        raw = {'type': 'chinese-ocr-localization-timeline-v1', 'video': {'width': 320, 'height': 80,
            'frame_rate': 30, 'total_frames': 90}, 'segments': []}
        for i, text in enumerate(('\u4f60\u597d', '\u4f60\u597d', '\u5730\u540d')):
            raw['segments'].append({'id': f'ocr_{i+1:03}', 'text': text, 'first_visible_frame': i*30,
                'last_visible_frame': i*30+29, 'start_time': i, 'end_time': i+1,
                'text_bbox': {'x': 30, 'y': 20, 'width': 240, 'height': 30}})
        f.atomic_json(audit/'paddle.timeline.json', raw)
        f.atomic_json(audit/'manifest.json', {'source': data['source'], 'roi': cfg['chinese_roi'],
                                            'expected_frames': 90, 'probe_only': False})
        sig = report_signature(raw, data['source'], cfg['chinese_roi'])
        report = {'signature': sig, 'items': [{'id': r['id'], 'text': r['text'], 'segment': r,
                    'status': 'review', 'reason': 'synthetic fixture', 'samples': []} for r in raw['segments']]}
        f.atomic_json(audit/('subtitle-style-'+sig[:16])/'report.json', report)
        with patch.object(f, 'ROOT', root), patch.object(f, 'JOBS', root/'jobs'):
            exported = ai.export_review(path, audit)
            app = ui.Application(root); app.api('open', {'path': str(path)})
            server = ui.ThreadingHTTPServer(('127.0.0.1', 0), ui.Handler)
            server.app, server.token = app, secrets.token_urlsafe(32)
            thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
            info = lab/'.film-ui/ai-browser-fixture.json'
            f.atomic_json(info, {'url': 'http://127.0.0.1:'+str(server.server_port), 'root': str(root),
                'review': str(exported), 'python': sys.executable, 'screenshots': str(lab/'.film-ui')})
            try:
                return subprocess.run(['node', str(lab/'check_film_ai_review_ui.cjs'), str(info)], cwd=lab).returncode
            finally:
                app.tasks.close(); server.shutdown(); server.server_close(); thread.join()


if __name__ == '__main__':
    raise SystemExit(main())
