"""Optional Playwright acceptance on disposable jobs; no model downloads/inference."""
import copy
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

import filmdub as f
import film_subtitle_style as style
from test_film_ui import config


def run(confirmed_lane=False):
    root = f.ROOT
    with tempfile.TemporaryDirectory(dir=f.JOBS, prefix='ui-test-source-') as src_name, \
            tempfile.TemporaryDirectory(dir=f.JOBS, prefix='ui-test-ocr-') as dst_name:
        source, job = Path(src_name), Path(dst_name)
        assert source.resolve().is_relative_to(f.JOBS.resolve()) and job.resolve().is_relative_to(f.JOBS.resolve())
        job.rmdir()  # OCR import must publish an unused job name.
        video = source/'fixture.mp4'
        subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i',
            'testsrc2=size=320x240:rate=30', '-t', '3', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(video)], check=True)
        subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i',
            'sine=frequency=440:sample_rate=48000', '-t', '3', str(source/'original.wav')], check=True)
        data = {'type': 'filmdub-dialogue-v1', 'source': {'path': str(video), 'sha256': f.file_hash(video),
            'width': 320, 'height': 240, 'fps': '30/1', 'frames': 90, 'duration': 3, 'video_start': 0},
            'language': None, 'lines': [], 'cast': {}, 'background': None}
        f.atomic_json(source/'dialogue.json', data)
        c = config(root)
        c.update(video=str(video), source_job=source.name, ocr_job=job.name,
                 chinese_roi=[0, 160, 320, 80], subtitle_filter='white-outline')
        audit = source/'ocr-run-fixture'
        f.atomic_json(audit/'manifest.json', {'source': data['source'], 'roi': c['chinese_roi'], 'probe_only': False, 'expected_frames': 90})
        raw = {'type': 'chinese-ocr-localization-timeline-v1', 'video': {'width': 320, 'height': 80, 'frame_rate': 30, 'total_frames': 90},
            'analysis': {'partial': False}, 'segments': []}
        for i, text in enumerate(('\u4f60\u597d\u4e16\u754c', '\u4f60\u597d\u4e16\u95f4', '\u5e7f\u544a')):
            raw['segments'].append({'id': f'ocr_{i+1:03}', 'text': text, 'first_visible_frame': i*30, 'last_visible_frame': i*30+29,
                'start_time': i, 'end_time': i+1, 'cover_bbox': {'x': 40, 'y': 10, 'width': 220, 'height': 50}, 'ocr_confidence': 'high'})
        f.atomic_json(audit/'paddle.timeline.json', raw)
        sig = f.digest({'raw': raw, 'source': data['source'], 'roi': c['chinese_roi'], 'version': style.VERSION, 'code': f.file_hash(Path(style.__file__))})
        folder = audit/('subtitle-style-'+sig[:16])
        folder.mkdir()
        subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-i', str(video), '-frames:v', '1', str(folder/'sample.jpg')], check=True)
        items = [{'id': s['id'], 'text': s['text'], 'status': 'review', 'reason': 'Synthetic review fixture',
                  'segment': s, 'samples': [{'preview': 'sample.jpg'}]} for s in raw['segments']]
        f.atomic_json(folder/'report.json', {'signature': sig, 'items': items})
        if confirmed_lane:
            import film_confirmed_lane as lane
            lane_report = {'source': data['source'], 'audit_path': str(folder),
                'candidates': [{'id':'lane_001', 'roi':c['chinese_roi'], 'center_y':195,
                                'median_text_height':50}]}
            f.atomic_json(source/'subtitle-lanes.json', lane_report)
            (folder/'lane_001.0.jpg').write_bytes((folder/'sample.jpg').read_bytes())
            confirmed = lane.confirmation(lane_report, 'lane_001')
            confirmed_path = source/('chinese-lane-confirmation-'+f.digest(confirmed)[:16]+'.json')
            f.atomic_json(confirmed_path, confirmed)
            evidence = lane.context(confirmed_path, data['source'])
            new_sig = style.report_signature(raw, data['source'], c['chinese_roi'], evidence)
            new_folder = audit/('subtitle-style-'+new_sig[:16])
            new_folder.mkdir()
            (new_folder/'sample.jpg').write_bytes((folder/'sample.jpg').read_bytes())
            f.atomic_json(new_folder/'report.json', {'signature':new_sig, 'items':items,
                                                   'confirmed_lane':evidence, 'caption_groups':[]})
        name = root/'configs'/('ui-test-'+uuid.uuid4().hex+'.json')
        f.atomic_json(name, c)
        info = root/'.film-ui/browser-fixture.json'
        f.atomic_json(info, {'config': str(name), 'job': str(job), 'source': str(source),
                            'url': 'http://127.0.0.1:8790', 'confirmed_lane':confirmed_lane})
        try:
            result = subprocess.run(['node', str(root/'check_film_ui_browser.cjs'), str(info)], cwd=root)
            return result.returncode
        finally:
            name.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--confirmed-lane', action='store_true')
    raise SystemExit(run(parser.parse_args().confirmed_lane))
