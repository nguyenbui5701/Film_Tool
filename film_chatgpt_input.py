"""Import externally translated caption timings without running OCR or ASR."""
import argparse
import copy
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile

import filmdub as f


def dialogue(payload, source):
    if not isinstance(payload, dict) or payload.get('video') != Path(source['path']).name:
        raise ValueError('JSON video must match the explicit --video filename.')
    segments = payload.get('segments')
    if not isinstance(segments, list) or not segments:
        raise ValueError('Supply a non-empty segments list.')
    data = {'type': 'filmdub-dialogue-v1', 'source': source, 'language': 'und',
            'approved_script': None, 'lines': [], 'cast': {}, 'background': None,
            'speech_reference_policy': 'disabled-external-captions',
            'external_translation': {'type': 'chatgpt-timed-captions-v1',
                                     'payload_revision': f.digest(payload)}}
    previous = 0.0
    previous_start = 0.0
    for index, segment in enumerate(segments, 1):
        key = f'line_{index:03d}'
        if not isinstance(segment, dict):
            raise ValueError(f'{key}: expected a segment object.')
        for field in ('start', 'end'):
            value = segment.get(field)
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError(f'{key}: {field} must be a finite number in seconds.')
        start, end = segment['start'], segment['end']
        kind = segment.get('kind', 'speech')
        if kind not in ('speech', 'screen-text'):
            raise ValueError(f'{key}: kind must be speech or screen-text.')
        if (not 0 <= start < end <= source['duration'] or start < previous_start
                or (kind == 'speech' and start < previous)):
            raise ValueError(f'{key}: invalid, overlapping or unsorted timing. No automatic changes made.')
        previous_start = start
        if kind == 'speech':
            previous = end
        for field in ('text_zh', 'text_vi'):
            if not isinstance(segment.get(field), str) or not segment[field].strip():
                raise ValueError(f'{key}: {field} must be non-empty text.')
        if type(segment.get('needs_review', False)) is not bool:
            raise ValueError(f'{key}: needs_review must be boolean.')
        if not isinstance(segment.get('review_note', ''), str):
            raise ValueError(f'{key}: review_note must be text.')
        spoken = segment.get('spoken_vi', segment['text_vi'])
        subtitle = segment.get('subtitle_vi', segment['text_vi'])
        direction = segment.get('direction', '')
        for field, value in (('spoken_vi', spoken), ('subtitle_vi', subtitle)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f'{key}: {field} must be non-empty text when supplied.')
        if not isinstance(direction, str):
            raise ValueError(f'{key}: direction must be text.')
        if 'spoken_vi' in segment and ('\n' in spoken or '\r' in spoken or re.search(r'<[^>]*>', spoken)):
            raise ValueError(f'{key}: spoken_vi must be one paragraph without SSML/markup.')
        if 'subtitle_vi' in segment and len(subtitle.splitlines()) > 2:
            raise ValueError(f'{key}: subtitle_vi supports at most two lines.')
        row = {'id': key, 'start': start, 'end': end, 'speaker': 'narrator',
               'original': segment['text_zh'], 'spoken_vi': spoken,
               'subtitle_vi': subtitle, 'kind': kind, 'dub': kind == 'speech',
               'direction': direction, 'chosen_take': None, 'transcript_source': 'chatgpt-captions',
               'caption_start': start, 'caption_end': end,
               'external_segment': copy.deepcopy(segment)}
        if segment.get('needs_review'):
            row['source_review'] = {'status': 'needs_review',
                                    'reason': segment.get('review_note') or 'External translation requests review.'}
        f.validate_spoken(row)
        if 'subtitle_vi' in segment:
            f.validate_spoken({**row, 'spoken_vi': subtitle})
        data['lines'].append(row)
    f.use_single_narrator(data)
    f.validate_dialogue(data)
    return data


def create(args):
    final = f.inside(f.JOBS, f.safe_id(args.job))
    if final.exists():
        raise ValueError('Job already exists; choose a new --job. No overwrite allowed.')
    video, input_path = Path(args.video).resolve(), Path(args.translations).resolve()
    payload = f.read_json(input_path)
    info = f.probe(video)
    stream = next(s for s in info['streams'] if s['codec_type'] == 'video')
    if not any(s['codec_type'] == 'audio' for s in info['streams']):
        raise ValueError('Source video needs an audio stream for the existing background workflow.')
    source = {'path': str(video), 'sha256': f.file_hash(video),
              'duration': float(info['format']['duration']), 'width': stream['width'],
              'height': stream['height'], 'fps': stream['avg_frame_rate'],
              'frames': int(stream.get('nb_frames') or 0),
              'video_start': float(stream.get('start_time', 0))}
    data = dialogue(payload, source)
    data['external_translation']['input_path'] = str(input_path)
    if args.validate_only:
        f.log(f"Validated {len(data['lines'])} lines; no job/audio created. No OCR or ASR needed.")
        return
    f.JOBS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=f.JOBS, prefix='caption-import-') as temp:
        root = Path(temp)
        f.ffmpeg('-i', video, '-map', '0:a:0', '-vn', '-ar', '48000', '-ac', '2',
                 '-af', f"apad,atrim=duration={source['duration']}", '-c:a', 'pcm_s24le', root/'original.wav')
        f.atomic_json(root/'dialogue.json', data)
        f.atomic_json(root/'source_probe.json', info)
        f.atomic_json(root/'translation-input.json', payload)
        os.rename(root, final)
    f.review(final, data)
    f.log(f"Imported {len(data['lines'])} lines into {final}; no OCR/ASR or translation round trip.")
    f.log('Voice remains the existing default pending your audition. No listening approval was added.')
    f.log('No bounding boxes supplied: use reviewed template placement or --subtitle-rect auto-per-caption. '
          'Screen-text requires explicit OCR positioning before building.')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('translations')
    p.add_argument('--video', required=True)
    p.add_argument('--job', required=True)
    p.add_argument('--validate-only', action='store_true')
    args = p.parse_args()
    try:
        create(args)
    except (OSError, ValueError, KeyError, StopIteration, subprocess.CalledProcessError) as exc:
        p.exit(2, f'Caption import failed: {exc}\n')


if __name__ == '__main__':
    main()
