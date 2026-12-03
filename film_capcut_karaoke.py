"""Editable cumulative word highlighting using frame-aligned native text spans."""
import copy
from fractions import Fraction
import json
import math
import uuid

from film_karaoke_align import tokens, validate_words


def utf16(text):
    return len(text.encode('utf-16-le')) // 2


def states(text, words, start_us, end_us, fps):
    matches = tokens(text)
    if len(matches) != len(words):
        raise ValueError('Karaoke word count differs from displayed text.')
    changes = {start_us: 0}
    for token, word in zip(matches, words):
        # Never anticipate speech by rounding down; at most one output frame late.
        frame = math.ceil(Fraction(str(word['start'])) * fps)
        at = max(start_us, round(frame * 1_000_000 / fps))
        if at >= end_us:
            raise ValueError('Word onset falls beyond the last subtitle frame.')
        changes[at] = utf16(text[:token.end()])
    points = sorted(changes)
    return [(at, (points[i+1] if i+1 < len(points) else end_us), changes[at])
            for i, at in enumerate(points)]


def style_material(material, prefix):
    content = json.loads(material['content'])
    length = utf16(content['text'])
    runs = []
    cursor = 0
    for original in sorted(content['styles'], key=lambda r: r['range'][0]):
        a, b = original['range']
        if a != cursor or not a < b <= length:
            raise ValueError('Unsupported overlapping/missing donor text style ranges.')
        cursor = b
        for left, right, color in ((a, min(b, prefix), [240/255, 1, 0]),
                                   (max(a, prefix), b, [1, 1, 1])):
            if right <= left:
                continue
            run = copy.deepcopy(original)
            run.update(range=[left, right], useLetterColor=True,
                       fill={'content': {'render_type': 'solid', 'solid': {'color': color}}},
                       strokes=[{'content': {'render_type': 'solid', 'solid': {'color': [0, 0, 0], 'alpha': 1}},
                                 'width': .06, 'mode': 0}],
                       shadows=[{'content': {'render_type': 'solid', 'solid': {'color': [0, 0, 0]}},
                                 'alpha': .9, 'diffuse': .025, 'distance': 5.0, 'angle': -45.0,
                                 'thickness_projection_enable': False,
                                 'thickness_projection_angle': -45.0, 'thickness_projection_distance': 0.0}])
            runs.append(run)
    if cursor != length:
        raise ValueError('Incomplete text style coverage.')
    content['styles'] = runs
    material.update(content=json.dumps(content, ensure_ascii=False, separators=(',', ':')),
                    text_color='#f0ff00' if prefix >= length else '#ffffff',
                    use_effect_default_color=False, text_alpha=1.0,
                    border_color='#000000', border_width=.06, border_alpha=1.0, border_mode=0,
                    has_shadow=True, shadow_color='#000000', shadow_alpha=.9,
                    shadow_smoothing=.15, shadow_distance=5.0, shadow_angle=-45.0,
                    shadow_point={'x': .6363961030678928, 'y': -.6363961030678928},
                    shadow_thickness_projection_enable=False,
                    background_style=0, background_alpha=0.0)


def apply_karaoke(draft, payload):
    entries = payload['karaoke']['items']
    cues = {c['id']: c for c in payload['subtitles']}
    if len(entries) != len(cues) or {e['id'] for e in entries} != set(cues):
        raise ValueError('Karaoke alignment IDs must match subtitle IDs exactly.')
    entries = {e['id']: e for e in entries}
    materials = {m['id']: m for m in draft['materials']['texts']}
    replacements, discarded, original_cues = [], set(), []
    fps = Fraction(payload['video']['fps'])
    review = payload['karaoke'].get('review_mode', False)
    seen = set()
    for track in draft['tracks']:
        if track['type'] != 'text':
            continue
        result = []
        for segment in track['segments']:
            key = segment.get('raw_segment_id')
            if key not in cues:
                raise ValueError('Unexpected text in karaoke project.')
            if key in seen:
                raise ValueError('Duplicate caption in karaoke project.')
            seen.add(key)
            cue, entry = cues[key], entries[key]
            if cue['text'] != entry['text']:
                raise ValueError('Karaoke text changed since alignment.')
            static = entry.get('mode', 'karaoke') == 'static'
            if entry.get('mode', 'karaoke') not in ('karaoke', 'static') or (static and not review):
                raise ValueError('Static fallback requires explicit karaoke review mode.')
            if not static:
                validate_words(entry, entry['words'], allow_low_confidence=review)
            if entry['start'] < cue['start_ms']/1000-.001 or entry['end'] > cue['end_ms']/1000+.001:
                raise ValueError('Alignment outside subtitle interval.')
            original_cues.append(copy.deepcopy(segment))
            material = materials[segment['material_id']]
            if json.loads(material['content'])['text'] != cue['text']:
                raise ValueError('Draft text does not match aligned caption.')
            start = segment['target_timerange']['start']
            end = start + segment['target_timerange']['duration']
            if static:
                slices = [(start, end, 0)]
            else:
                try:
                    slices = states(cue['text'], entry['words'], start, end, fps)
                except ValueError as exc:
                    if not review:
                        raise
                    entry.update(mode='static', review_issue=str(exc))
                    slices = [(start, end, 0)]
            for index, (a, b, prefix) in enumerate(slices):
                mat, seg = copy.deepcopy(material), copy.deepcopy(segment)
                mat['id'], seg['id'] = str(uuid.uuid4()).upper(), str(uuid.uuid4()).upper()
                style_material(mat, prefix)
                seg.update(material_id=mat['id'], raw_segment_id=key if index == 0 else f'{key}__karaoke_{index:03d}',
                           target_timerange={'start': a, 'duration': b-a},
                           source_timerange=None, common_keyframes=[], keyframe_refs=[])
                result.append(seg)
                replacements.append(mat)
            discarded.add(material['id'])
        track['segments'] = result
    if seen != set(cues):
        raise ValueError('Missing karaoke captions in draft.')
    draft['materials']['texts'] = [m for m in draft['materials']['texts'] if m['id'] not in discarded] + replacements
    # Mask and blur stay whole-cue spans, not a duplicate for every colored word.
    from film_capcut_look import verify_caption_blur
    verify_caption_blur(draft, original_cues)
    ids = [s['id'] for t in draft['tracks'] for s in t['segments']]
    raw_ids = [s['raw_segment_id'] for t in draft['tracks'] if t['type'] == 'text' for s in t['segments']]
    if len(ids) != len(set(ids)) or len(raw_ids) != len(set(raw_ids)):
        raise ValueError('Duplicate karaoke segment identity.')
