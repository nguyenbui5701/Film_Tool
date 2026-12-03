"""Conservative lower-padding masks from simultaneous full-frame lane evidence."""
import math
import re
from fractions import Fraction
from pathlib import Path

import filmdub as f


def plan(report, lane_id, roi=None):
    lane = next(c for c in report['candidates'] if c['id'] == lane_id)
    roi = list(roi or lane['roi'])
    h, cy = lane['median_text_height'], lane['center_y']
    grouped = {}
    for row in report.get('detections', []):
        grouped.setdefault(row['frame'], []).append(row)
    observations, conflicts = [], []
    for frame in sorted(lane.get('observed_frames', [])):
        rows = grouped.get(frame, [])
        primaries = []
        for row in rows:
            box, text = row['bbox'], row['text']
            center = box['y']+box['height']/2
            if (row.get('confidence', 0) >= .85 and len(re.findall(r'[\u3400-\u9fff]', text)) >= 2
                    and not re.search(r'[\u3040-\u30ff\uac00-\ud7af]', text)
                    and .65*h <= box['height'] <= 1.35*h+2
                    and abs(center-cy) <= .45*h
                    and abs(box['x']+box['width']/2-report['source']['width']/2) <= .15*report['source']['width']):
                primaries.append(row)
        if not primaries:
            continue
        top = min(r['bbox']['y'] for r in primaries)
        bottom = max(r['bbox']['y']+r['bbox']['height'] for r in primaries)
        if top < roi[1] or bottom > roi[1]+roi[3]:
            conflicts.append({'first_frame': frame, 'last_frame': frame, 'reason': 'Chinese glyphs exceed ROI'})
            continue
        others = [r for r in rows if r not in primaries and r.get('confidence', 0) >= .85
                  and len(re.sub(r'\W', '', r['text'])) >= 2
                  and .3*h <= r['bbox']['height'] <= 1.35*h
                  and r['bbox']['width'] >= r['bbox']['height']
                  and abs(r['bbox']['x']+r['bbox']['width']/2-report['source']['width']/2) <= .2*report['source']['width']
                  and (top+bottom)/2+.45*h < r['bbox']['y']+r['bbox']['height']/2 < bottom+2*h]
        lower = min((r['bbox']['y'] for r in others), default=None)
        if lower is not None and lower-bottom < 2:
            conflicts.append({'first_frame': frame, 'last_frame': frame,
                              'reason': 'Simultaneous rows have no safe padding gap'})
            continue
        observations.append({'frame': frame, 'top': top, 'bottom': bottom, 'lower_top': lower})
    windows = []

    def add(a, b):
        if a['lower_top'] is None or b['lower_top'] is None:
            return
        bottom, lower = max(a['bottom'], b['bottom']), min(a['lower_top'], b['lower_top'])
        if lower-bottom < 2:
            return
        # One pixel margin on both sides; no scaling or offset of source glyphs.
        edge = math.floor((bottom+lower)/2)
        edge = min(roi[1]+roi[3], edge)
        if edge < bottom+1 or edge >= roi[1]+roi[3]:
            return
        windows.append({'first_frame': a['frame'], 'last_frame': b['frame'], 'bottom': edge,
                        'witness_frames': sorted({a['frame'], b['frame']})})

    for row in observations:
        add(row, row)
    fps = float(Fraction(report.get('source', {}).get('fps', '30/1')))
    for a, b in zip(observations, observations[1:]):
        intervening = [r for r in conflicts if a['frame'] <= r['first_frame'] <= b['frame']]
        if (b['frame']-a['frame'] > 4*fps or intervening
                or abs(a['bottom']-b['bottom']) > .15*h
                or abs(a['top']-b['top']) > .15*h):
            continue
        # Do not interpolate across another sampled frame lacking a Chinese witness.
        if any(a['frame'] < n < b['frame'] for n in report.get('sampled_frames', [])):
            continue
        add(a, b)
    return {'type': 'filmdub-temporal-roi-v1', 'lane_id': lane_id, 'roi': roi,
            'algorithm_revision': f.digest(Path(__file__).read_text(encoding='utf-8')),
            'source_sha256': report['source'].get('sha256'), 'report_revision': f.digest(report),
            'observations': observations, 'windows': windows, 'review_intervals': conflicts,
            'uncovered_policy': 'Keep original ROI; ordinary subtitle review still applies.'}


def filters(value, frames):
    """Fixed-size crop first, then mask only the lower padding in OCR input."""
    x, y, w, h = value['roi']
    result = [f'crop={w}:{h}:{x}:{y}', 'setpts=PTS-STARTPTS']
    for window in value['windows']:
        first, last = window['first_frame'], min(window['last_frame'], frames-1)
        if first > last:
            continue
        edge = window['bottom']-y
        if not 0 < edge < h:
            raise ValueError('Temporal ROI mask must stay inside crop padding.')
        result.append(f"drawbox=x=0:y={edge}:w=iw:h={h-edge}:color=black:t=fill:enable='between(n,{first},{last})'")
    return ','.join(result)
