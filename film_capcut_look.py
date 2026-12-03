"""Read a native CapCut text/blur/mask look without cloning its media or timeline."""
import copy
import json
import math
from pathlib import Path
import re
import uuid

import filmdub as f


def uid():
    return str(uuid.uuid4()).upper()


def portrait_look(look, source, rect=None):
    """Return an isolated 9:16 layout; one source-pixel region drives text and mask."""
    width, height = source['width'], source['height']
    if width <= 0 or height <= 0 or abs(width/height-9/16) > .005:
        raise ValueError('--subtitle-format 9:16 requires a 9:16 source video.')
    # Starting preset, not OCR evidence. Override for a different subtitle lane.
    manual = rect is not None
    rect = list(rect) if manual else [width*.04, height*.74, width*.92, height*.08]
    if len(rect) != 4 or any(not math.isfinite(v) for v in rect):
        raise ValueError('--subtitle-rect needs four finite source-pixel values: X Y WIDTH HEIGHT.')
    x, y, w, h = rect
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x+w > width or y+h > height:
        raise ValueError('--subtitle-rect must be inside the source video.')
    result = copy.deepcopy(look)
    result['canvas'] = {**result['canvas'], 'width': 1080, 'height': 1920, 'ratio': '9:16'}
    scale = min(1080/width, 1920/height)
    clip = result['text_segment'].setdefault('clip', {})
    clip.update(transform={'x': 2*(x+w/2-width/2)*scale/1080,
                           'y': -2*(y+h/2-height/2)*scale/1920}, rotation=0)
    clip['flip'] = {'horizontal': False, 'vertical': False}
    result['mask']['config'].update(width=w/width, height=h/height,
        centerX=2*(x+w/2)/width-1, centerY=1-2*(y+h/2)/height,
        rotation=0, invert=True, roundCorner=0, feather=0, expansion=0, aspectRatio=1)
    result['layout'] = {'format': '9:16', 'source_rect': rect,
                        'position_source': 'manual' if manual else 'preset'}
    return result


def load_look(project):
    project = Path(project).resolve()
    path = project/'draft_content.json'
    draft = f.read_json(path)
    materials = {m['id']: m for values in draft['materials'].values()
                 if isinstance(values, list) for m in values if isinstance(m, dict) and 'id' in m}
    early = [(t, s) for t in draft['tracks'] for s in t['segments']
             if s.get('visible', True) and s['target_timerange']['start'] < 60_000_000]
    texts = [(t, s) for t, s in early if t['type'] == 'text']
    effects = [(t, s) for t, s in early if t['type'] == 'effect'
               and any(p.get('name') == 'effects_adjust_blur'
                       for p in materials[s['material_id']].get('adjust_params', []))]
    masks = {m['id']: m for m in draft['materials'].get('common_mask', [])
             if m.get('resource_type') == 'rectangle' and m.get('config', {}).get('invert') is True}
    overlays = [(t, s, masks[r]) for t, s in early if t['type'] == 'video'
                for r in s.get('extra_material_refs', []) if r in masks]
    if not texts or len(effects) != 1 or len(overlays) != 1:
        raise ValueError('Look project needs text, one Blur effect and one inverted Rectangle video mask in its first minute.')
    tt, ts = min(texts, key=lambda pair: pair[1]['target_timerange']['start'])
    et, es = effects[0]
    vt, vs, mask = overlays[0]
    effect = copy.deepcopy(materials[es['material_id']])
    if effect.get('apply_target_type') != 2 or effect.get('bind_segment_id'):
        raise ValueError('Look Blur must target the main video, as in the reference project.')
    if any(s.get('common_keyframes') or s.get('keyframe_refs') for s in (es, vs)):
        raise ValueError('Animated look masks/effects are not supported; use a static Rectangle.')
    for item in (effect, mask):
        if not item.get('path') or not Path(item['path']).exists():
            raise ValueError('Download the look resource in CapCut first: '+item.get('name', 'Blur/Rectangle'))
    for param in effect['adjust_params']:
        if param['name'] == 'effects_adjust_blur':
            param['value'] = .5
    material = copy.deepcopy(materials[ts['material_id']])
    # CapCut replaces project-local font paths with this marker after saving.
    def resolve(value):
        if isinstance(value, dict):
            return {k: resolve(v) for k, v in value.items()}
        if isinstance(value, list):
            return [resolve(v) for v in value]
        if isinstance(value, str) and value.startswith('##_draftpath_placeholder_'):
            return re.sub(r'^##_draftpath_placeholder_[^#]+_##', project.as_posix(), value)
        return value
    material = resolve(material)
    content = resolve(json.loads(material['content']))
    # Preserve font, size and native stroke width, but make every run consistent.
    for style in content['styles']:
        style['fill'] = {'content': {'render_type': 'solid', 'solid': {'color': [0, 142/255, 1]}}}
        strokes = style.get('strokes') or [{'width': .06, 'mode': 0}]
        for stroke in strokes:
            stroke['content'] = {'render_type': 'solid', 'solid': {'color': [1, 1, 1]}}
        style['strokes'] = strokes
    material.update(content=json.dumps(content, ensure_ascii=False), text_color='#008eff',
                    border_color='#ffffff', border_alpha=1.0, background_style=0, background_alpha=0.0)
    return {'project': str(project), 'revision': f.file_hash(path), 'canvas': draft['canvas_config'],
            'text_material': material, 'text_track': copy.deepcopy(tt), 'text_segment': copy.deepcopy(ts),
            'effect': effect, 'effect_track': copy.deepcopy(et), 'effect_segment': copy.deepcopy(es),
            'mask': copy.deepcopy(mask), 'overlay_track': copy.deepcopy(vt)}


def source_fit_scale(source, canvas):
    """Rebased video is centered, uncropped, at native clip scale 1 (aspect-fit)."""
    sw, sh = source['width'], source['height']
    cw, ch = canvas['width'], canvas['height']
    if not all(math.isfinite(v) and v > 0 for v in (sw, sh, cw, ch)):
        raise ValueError('Source and template canvas sizes must be positive.')
    return min(cw/sw, ch/sh)


def source_text_position(source, canvas, rect):
    x, y, w, h = rect
    scale = source_fit_scale(source, canvas)
    return {'x': 2*(x+w/2-source['width']/2)*scale/canvas['width'],
            'y': -2*(y+h/2-source['height']/2)*scale/canvas['height']}


def single_line_text_frame(material, cue):
    """Remove native subtitle wrapping, not stretch glyphs or rewrite line breaks."""
    if (cue.get('kind', 'subtitle') == 'screen-text' or cue.get('source_line_count', 1) != 1
            or len(cue['text'].splitlines()) != 1):
        return False
    material.update(type='text', line_max_width=1.0, force_apply_line_max_width=False,
                    fixed_width=-1.0, fixed_height=-1.0, oneline_cutoff=False)
    return True


def region_look(look, source, canvas, rect):
    """Manual source-pixel region for any aspect ratio, without changing the canvas."""
    if rect is None or len(rect) != 4 or any(not math.isfinite(v) for v in rect):
        raise ValueError('--subtitle-format region requires --subtitle-rect X Y WIDTH HEIGHT.')
    x, y, w, h = rect
    sw, sh = source['width'], source['height']
    cw, ch = canvas['width'], canvas['height']
    if min(sw, sh, cw, ch) <= 0 or x < 0 or y < 0 or w <= 0 or h <= 0 or x+w > sw or y+h > sh:
        raise ValueError('--subtitle-rect must be inside the source video.')
    result = copy.deepcopy(look)
    result['canvas'] = copy.deepcopy(canvas)
    scale = source_fit_scale(source, canvas)
    clip = result['text_segment'].setdefault('clip', {})
    clip.update(transform=source_text_position(source, canvas, rect), rotation=0,
                flip={'horizontal': False, 'vertical': False})
    cx, cy = x+w/2, y+h/2
    # Native Rectangle coordinates are relative to the video, not the canvas.
    result['mask']['config'].update(width=w/sw, height=h/sh,
        centerX=2*cx/sw-1, centerY=1-2*cy/sh,
        rotation=0, invert=True, roundCorner=0, feather=0, expansion=0, aspectRatio=1)
    result['layout'] = {'format': 'region', 'source_rect': list(rect), 'position_source': 'manual',
                        'fit_canvas_size': [w*scale, h*scale]}
    return result


def fit_region_text(material, segment, layout, local):
    """Shrink the full caption once before karaoke splits; never wrap or change words."""
    width, height = layout['fit_canvas_size']
    clip_scale = segment['clip'].get('scale', {'x': 1, 'y': 1})
    sx, sy = abs(clip_scale['x']), abs(clip_scale['y'])
    if min(width, height, sx, sy) <= 0:
        raise ValueError('Invalid text region/scale.')
    # Reserve room for the karaoke stroke/shadow, which is applied after fitting.
    available = (width-12, height-12)
    total = 1.0
    for _ in range(16):
        measured = copy.deepcopy(material)
        content = json.loads(material['content'])
        sizes = [s.get('size', 0) for s in content['styles']]
        measured['text_size'] = max(float(material.get('text_size') or 30), max(sizes)/.3)
        mw, mh = local.measure_material(measured)
        factor = min(1.0, available[0]/(mw*sx), available[1]/(mh*sy))
        if factor >= 1:
            return total
        factor *= .98
        if factor <= 0 or total*factor < .25:
            raise ValueError('Subtitle cannot fit the manual region at 25% size. Enlarge --subtitle-rect or shorten text.')
        local.scale_material_font(material, factor)
        total *= factor
    raise ValueError('Subtitle region fitting did not converge.')


def caption_region_look(look, source, canvas, rects, screen_rects=None):
    """One static mask per caption; Vietnamese text is fitted to video bounds, not mask width."""
    result = copy.deepcopy(look)
    result['canvas'] = copy.deepcopy(canvas)
    result['text_segment'].setdefault('clip', {}).update(
        rotation=0, flip={'horizontal': False, 'vertical': False})
    result['caption_masks'], result['caption_text_layouts'] = {}, {}
    sw, sh = source['width'], source['height']
    scale = source_fit_scale(source, canvas)
    for key, rect in {**rects, **(screen_rects or {})}.items():
        adjusted = region_look(look, source, canvas, rect)
        if key in rects:
            result['caption_masks'][key] = adjusted['mask']['config']
        x, y, w, h = rect
        cx, cy = x+w/2, y+h/2
        result['caption_text_layouts'][key] = {'fit_canvas_size': [
            min(.92*sw, 2*min(cx, sw-cx))*scale, 2*min(cy, sh-cy)*scale]}
    result['layout'] = {'format': 'per-caption', 'position_source': 'sampled-ocr',
                        'source_rects': copy.deepcopy(rects), 'screen_rects': copy.deepcopy(screen_rects or {}),
                        'text_fit': 'source-bounds'}
    return result


def caption_blur_span(main, cue):
    """Intersect millisecond subtitle timing with the microsecond source span."""
    timing = cue['target_timerange']
    start, end = timing['start'], timing['start']+timing['duration']
    first = main['target_timerange']['start']
    last = first+min(main['source_timerange']['duration'], main['target_timerange']['duration'])
    # Subtitle packages round to milliseconds; media spans retain microseconds.
    if start < first-1000 or end > last+1000 or end <= start or end <= first or start >= last:
        raise ValueError(f"{cue['raw_segment_id']}: subtitle blur is outside the source video frames "
                         f"(subtitle {start/1e6:.6f}-{end/1e6:.6f}s; "
                         f"video {first/1e6:.6f}-{last/1e6:.6f}s; tolerance 0.001s).")
    clipped_start, clipped_end = max(start, first), min(end, last)
    return {'start': clipped_start, 'duration': clipped_end-clipped_start}


def add_caption_blur(draft, subtitles, look):
    """Blur main video, restore sharp pixels outside the inverted rectangle above it."""
    if 'caption_masks' in look:
        ids = {s['raw_segment_id'] for s in subtitles}
        unknown = set(look['caption_masks'])-ids
        if unknown:
            raise ValueError('Per-caption masks contain subtitle IDs outside the subtitle track.')
    main = draft['tracks'][0]['segments'][0]
    main_start = main['target_timerange']['start']
    mats = draft['materials']
    main_material = next(m for m in mats['videos'] if m['id'] == main['material_id'])
    overlay_material = copy.deepcopy(main_material)
    overlay_material.update(id=uid(), unique_id=uid())
    mats['videos'].append(overlay_material)
    effects = copy.deepcopy(look['effect_track'])
    overlay = copy.deepcopy(look['overlay_track'])
    effects.update(id=uid(), name='Subtitle Blur 50%', segments=[])
    overlay.update(id=uid(), name='Subtitle Rectangle - sharp outside', segments=[])
    for cue in subtitles:
        timing = caption_blur_span(main, cue)
        offset = timing['start']-main_start
        if timing != cue['target_timerange']:
            f.log(f"{cue['raw_segment_id']}: blur/mask bounded to source video (<=1ms rounding); "
                  'subtitle and audio timing unchanged.')
        effect = copy.deepcopy(look['effect'])
        effect.update(id=uid(), common_keyframes=[])
        mask = copy.deepcopy(look['mask'])
        if 'caption_masks' in look and cue['raw_segment_id'] in look['caption_masks']:
            mask['config'] = copy.deepcopy(look['caption_masks'][cue['raw_segment_id']])
        mask.update(id=uid(), track_segment='')
        es = copy.deepcopy(look['effect_segment'])
        es.update(id=uid(), material_id=effect['id'], target_timerange=timing,
                  source_timerange=None, extra_material_refs=[], common_keyframes=[], keyframe_refs=[],
                  group_id='', raw_segment_id='', track_render_index=1)
        vs = copy.deepcopy(main)
        vs.update(id=uid(), material_id=overlay_material['id'], target_timerange=copy.deepcopy(timing),
                  source_timerange={'start': main['source_timerange']['start']+offset,
                                    'duration': timing['duration']},
                  extra_material_refs=[*main.get('extra_material_refs', []), mask['id']],
                  volume=0.0, last_nonzero_volume=0.0, enable_video_mask=True,
                  render_index=1, track_render_index=2, raw_segment_id='')
        mats.setdefault('video_effects', []).append(effect)
        mats.setdefault('common_mask', []).append(mask)
        effects['segments'].append(es)
        overlay['segments'].append(vs)
        cue.update(render_index=2, track_render_index=3)
    draft['tracks'].extend([effects, overlay])


def verify_caption_blur(draft, subtitles):
    main = draft['tracks'][0]['segments'][0]
    expected = [caption_blur_span(main, s) for s in subtitles]
    effects = next(t for t in draft['tracks'] if t.get('name') == 'Subtitle Blur 50%')
    overlay = next(t for t in draft['tracks'] if t.get('name') == 'Subtitle Rectangle - sharp outside')
    for track in (effects, overlay):
        if [s['target_timerange'] for s in track['segments']] != expected:
            raise ValueError('Blur/mask timing must match every subtitle within the source video span.')
    for segment in overlay['segments']:
        expected_source = main['source_timerange']['start'] + segment['target_timerange']['start'] - main['target_timerange']['start']
        if segment['source_timerange'] != {'start': expected_source, 'duration': segment['target_timerange']['duration']}:
            raise ValueError('Blur overlay source timing mismatch.')
    if any(s['volume'] != 0 for s in overlay['segments']):
        raise ValueError('Duplicate video overlay must be muted.')
