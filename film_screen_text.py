"""Collect full-frame motion text candidates separately from film dialogue."""
import argparse
import copy
from fractions import Fraction
from pathlib import Path
import sys
import tempfile

import filmdub as f
from film_ocr import DEFAULT_PYTHON, DEFAULT_TOOLS, roi_checked, run_paddle


def partition_timeline(raw, source, roi):
    roi_checked(roi, source)
    video = raw['video']
    if (raw.get('type') != 'chinese-ocr-localization-timeline-v1'
            or raw.get('analysis', {}).get('partial')
            or video.get('width') != source['width'] or video.get('height') != source['height']
            or video.get('total_frames') != source['frames']
            or abs(video.get('frame_rate', 0)-float(Fraction(source['fps']))) > .001):
        raise ValueError('Full-frame OCR does not match the source video.')
    candidates, in_lane, uncertain = [], [], []
    for segment in raw['segments']:
        boxes = [segment.get('text_bbox') or segment['cover_bbox']]
        boxes += [k.get('text_bbox') or k.get('cover_bbox') or k['motion_cover_bbox']
                  for k in segment.get('bbox_keyframes', [])]
        hits = [max(b['y'], roi[1]) < min(b['y']+b['height'], roi[1]+roi[3]) for b in boxes]
        if all(hits):
            in_lane.append(segment['id'])
        elif any(hits):
            uncertain.append(segment['id'])
        else:
            candidates.append(copy.deepcopy(segment))
    result = copy.deepcopy(raw)
    result['segments'] = candidates
    # Sampled/motion geometry is kept verbatim; no new speech rows are created.
    result['film_review'] = {'source_sha256': source['sha256'], 'dialogue_roi': roi,
        'candidate_count': len(candidates), 'in_dialogue_lane_ids': in_lane,
        'crosses_dialogue_lane_ids': uncertain, 'human_review_required': True,
        'dub': False, 'note': 'Geometry partition only. May contain watermarks/signs. '
            'Crossing and in-lane IDs remain in full.timeline.json. Not imported into TTS or CapCut automatically.'}
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--job', required=True)
    p.add_argument('--roi', nargs=4, type=int, required=True)
    p.add_argument('--ocr-python', default=str(DEFAULT_PYTHON))
    p.add_argument('--ocr-tools', default=str(DEFAULT_TOOLS))
    p.add_argument('--cuda-path', default='C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA/v11.8')
    p.add_argument('--audit-dir', type=Path, help='Repartition a previous scan without rerunning OCR.')
    args = p.parse_args()
    try:
        root, data = f.load_job(args.job)
        source = data['source']
        roi_checked(args.roi, source)
        if args.audit_dir:
            audit = args.audit_dir.resolve()
            if not audit.is_relative_to(root.resolve()) or f.read_json(audit/'source.json') != source:
                raise ValueError('Screen text audit belongs to a different job/source.')
        else:
            audit = Path(tempfile.mkdtemp(prefix='screen-text-', dir=root))
            f.atomic_json(audit/'source.json', source)
            script = Path(args.ocr_tools)/'video_ocr_timeline_v4_smooth_fix3_no_flicker.py'
            run_paddle([args.ocr_python, '-B', str(script), source['path'], '--output',
                        str(audit/'full.timeline.json'), '--tracking-mode', 'keyframes',
                        '--motion-profile', 'smooth', '--sample-step-frames', '1', '--ocr-scale', '1.0'],
                       args.cuda_path)
        output = partition_timeline(f.read_json(audit/'full.timeline.json'), source, args.roi)
        f.atomic_json(audit/'screen-text.candidates.json', output)
        f.log(f'Screen text candidates: {audit / "screen-text.candidates.json"}. Not used for TTS.')
        return 0
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, KeyError, TypeError) as exc:
        f.log('Screen text scan failed: ' + str(exc))
        return 2


if __name__ == '__main__':
    sys.exit(main())
