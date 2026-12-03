"""Independent film project builder. Reads, never edits, the proven meme helpers."""
import argparse
import copy
from fractions import Fraction
import importlib
import json
import math
import os
from pathlib import Path
import shutil
import sys
import uuid

import filmdub as f

DEFAULT_HELPERS = Path(os.environ.get(
    'FILMDUB_CAPCUT_HELPERS', Path(__file__).resolve().parent/'capcut_helpers'))
DEFAULT_ROOT = Path(os.environ.get(
    'FILMDUB_CAPCUT_PROJECT_ROOT',
    Path(os.environ.get('LOCALAPPDATA', ''))/'CapCut/User Data/Projects/com.lveditor.draft'))


def helpers(folder):
    # Disable pyc writes before importing the read-only meme code.
    sys.dont_write_bytecode = True
    folder = Path(folder).resolve()
    for name in ('build_capcut_project', 'localize_capcut_draft', 'validate_capcut_keyframe_draft'):
        if not (folder/(name+'.py')).is_file():
            raise ValueError(f'Missing read-only CapCut helper: {name}')
    sys.path.insert(0, str(folder))
    try:
        base = importlib.import_module('build_capcut_project')
        local = importlib.import_module('localize_capcut_draft')
    finally:
        sys.path.remove(str(folder))
    if Path(base.__file__).resolve().parent != folder:
        raise ValueError('Another CapCut helper module is already loaded; use a fresh process.')
    return base, local


def uid():
    return str(uuid.uuid4()).upper()


def span(start, end):
    a, b = round(start*1_000_000), round(end*1_000_000)
    if b <= a:
        raise ValueError('Empty timeline range.')
    return {'start': a, 'duration': b-a}


def validate_input(payload, video, background, dialogue, voice_only=False, with_subtitles=False, vietsub=False):
    expected_type = ('filmdub-vietsub-project-v1' if vietsub else 'filmdub-voice-subtitles-v1' if with_subtitles else
                     'filmdub-voice-project-v1' if voice_only else 'filmdub-capcut-input-v1')
    if payload.get('type') != expected_type:
        raise ValueError('Expected film subtitle package, not meme OCR/translation JSON.')
    source = payload['video']
    for field, screen in [('caption_regions', False), ('screen_text_regions', True)]:
        if field not in payload:
            continue
        regions = payload[field]
        cues = {c['id']: c for c in payload['subtitles'] if (c.get('kind') == 'screen-text') == screen}
        if not isinstance(regions, dict) or set(regions) != set(cues):
            raise ValueError('Caption regions must cover every subtitle ID exactly.')
        if any(rect != cues[key]['rect'] or cues[key].get('position_source') != 'ocr' for key, rect in regions.items()):
            raise ValueError('Caption region and subtitle position disagree.')
    media = [(video, source)]
    if not vietsub:
        media.append((dialogue, payload['audio']['dialogue']))
    if not voice_only and not vietsub:
        media.append((background, payload['audio']['background']))
    for path, expected in media:
        if not path.is_file() or f.file_hash(path) != expected['sha256']:
            raise ValueError(f'Missing or different media: {path}')
    info = f.probe(video)
    v = next(s for s in info['streams'] if s['codec_type'] == 'video')
    if (int(v.get('nb_frames', 0)) != source['frames'] or v['avg_frame_rate'] != source['fps']
            or v['width'] != source['width'] or v['height'] != source['height']
            or abs(float(v.get('start_time', 0)) - source['video_start']) > .001):
        raise ValueError('Video metadata does not match film package.')
    for path in ([] if vietsub else [dialogue] if voice_only else [background, dialogue]):
        if abs(f.duration(path)-source['duration']) > .1:
            raise ValueError('Audio must be aligned from t=0 across the entire video.')
    if vietsub:
        if payload.get('audio') or payload.get('karaoke') or payload.get('original_gain_db') != 0:
            raise ValueError('Vietsub requires original audio at 100%, without added audio or karaoke.')
        if not any(s['codec_type'] == 'audio' for s in info['streams']):
            raise ValueError('Vietsub mode needs the original video audio stream.')
    if voice_only:
        if not any(s['codec_type'] == 'audio' for s in info['streams']):
            raise ValueError('Video-dialogue mode needs the original video audio stream.')
        for gain in (payload['original_gain_db'], payload['audio']['dialogue']['gain_db']):
            if type(gain) not in (int, float) or not math.isfinite(gain) or not -40 <= gain <= 6:
                raise ValueError('Audio gains must be between -40 and +6 dB.')
        if not with_subtitles:
            return
    ids = set()
    previous_end = 0
    for cue in payload['subtitles']:
        f.safe_id(cue['id'])
        if cue['id'] in ids or not cue['text'].strip():
            raise ValueError('Duplicate or empty subtitle.')
        ids.add(cue['id'])
        if not 0 <= cue['start_ms'] < cue['end_ms'] <= source['duration']*1000:
            raise ValueError('Subtitle outside source timeline.')
        kind = cue.get('kind', 'subtitle')
        if kind not in ('subtitle', 'screen-text'):
            raise ValueError('Unsupported caption kind.')
        if kind == 'screen-text' and cue.get('position_source') != 'ocr':
            raise ValueError('Screen text needs an explicit OCR position.')
        if kind != 'screen-text' and cue['start_ms'] < previous_end:
            raise ValueError('Overlapping subtitles require separate layout review.')
        if kind != 'screen-text':
            previous_end = cue['end_ms']
    if not ids:
        raise ValueError('No subtitles in package.')
    for item in [*payload['subtitles'], *payload.get('covers', [])]:
        x, y, w, h = item['rect']
        if (not all(math.isfinite(z) for z in (x, y, w, h))
                or not 0 <= x < x+w <= source['width']
                or not 0 <= y < y+h <= source['height']):
            raise ValueError('Invalid caption/cover rectangle.')
    for item in payload.get('covers', []):
        if not 0 <= item['start'] < item['end'] <= source['duration']:
            raise ValueError('Cover outside source timeline.')
    for audio in payload['audio'].values():
        if not math.isfinite(audio['gain_db']) or not -40 <= audio['gain_db'] <= 6:
            raise ValueError('Invalid audio gain.')


def add_audio(draft, path, seconds, gain_db, name):
    material_id, segment_id = uid(), uid()
    duration_us = round(seconds*1_000_000)
    material = {'id': material_id, 'local_material_id': material_id, 'music_id': material_id,
                'type': 'extract_music', 'name': name, 'path': path.as_posix(),
                'duration': duration_us, 'app_id': 0, 'category_id': '', 'category_name': 'local',
                'check_flag': 3, 'copyright_limit_type': 'none', 'effect_id': '',
                'formula_id': '', 'source_platform': 0, 'wave_points': []}
    segment = {'id': segment_id, 'material_id': material_id, 'source_timerange': span(0, seconds),
               'target_timerange': span(0, seconds), 'render_timerange': {'start': 0, 'duration': 0},
               'speed': 1.0, 'volume': 10**(gain_db/20), 'last_nonzero_volume': 10**(gain_db/20),
               'reverse': False, 'visible': True, 'track_attribute': 0, 'track_render_index': 0,
               'common_keyframes': [], 'keyframe_refs': [], 'extra_material_refs': [],
               'clip': None, 'hdr_settings': None, 'group_id': '', 'is_tone_modify': False}
    draft['materials'].setdefault('audios', []).append(material)
    draft['tracks'].append({'id': uid(), 'type': 'audio', 'name': name,
                            'attribute': 0, 'flag': 0, 'segments': [segment]})


def text_style(material, text, style, rect, asset_font):
    from PIL import ImageFont
    size = float(style['font_size_pixels'])
    if not math.isfinite(size) or not 12 <= size <= 200:
        raise ValueError('Invalid subtitle font size.')
    font_path = Path(style['font_path'])
    if not font_path.is_file():
        raise ValueError(f'Font missing: {font_path}')
    # Fit without moving a subtitle or adding words to enlarge a background.
    original = size
    while True:
        font = ImageFont.truetype(str(font_path), round(size))
        lines = text.splitlines()
        width = max(font.getlength(line) for line in lines)
        height = len(lines)*size*1.3
        if width <= rect[2]-24 and height <= rect[3]-12:
            break
        size -= 1
        if size < original*.5:
            raise ValueError('Subtitle does not fit at 50% font size; edit text/rectangle.')
    color = style.get('color', '#FFFFFF')
    if len(color) != 7 or not color.startswith('#'):
        raise ValueError('Text color must be #RRGGBB.')
    rgb = [int(color[i:i+2], 16)/255 for i in (1, 3, 5)]
    content = json.loads(material['content'])
    for run in content['styles']:
        run.update(font={'path': asset_font.as_posix(), 'id': ''}, size=size*.3,
                   fill={'content': {'render_type': 'solid', 'solid': {'color': rgb}}},
                   useLetterColor=True, shadows=[], strokes=[])
    material.update(content=json.dumps(content, ensure_ascii=False, separators=(',', ':')),
                    font_path=asset_font.as_posix(), font_name=asset_font.stem, font_id='', font_resource_id='',
                    font_size=size*.3, text_size=size, subtitle_template_original_fontsize=size*.3,
                    text_color=color, text_alpha=1.0, global_alpha=1.0, has_shadow=False,
                    background_alpha=0.0, background_style=0, background_width=0.0, background_height=0.0,
                    alignment=1, bold_width=0, italic_degree=0, underline=False, border_width=0,
                    fixed_width=-1.0, fixed_height=-1.0, fonts=[], oneline_cutoff=False,
                    force_apply_line_max_width=False)


def preserve_template_fonts(material, assets, destination):
    """Only relocate font files; retain native sizes, fills, backgrounds and IDs."""
    def relocated(value):
        if not value:
            return value
        path = Path(value)
        if not path.is_file():
            raise ValueError(f'Template font missing: {path}')
        name = f.file_hash(path)[:12] + '-' + path.name
        if not (assets/name).exists():
            shutil.copy2(path, assets/name)
        return (destination/'film_assets'/name).as_posix()

    if material.get('font_path'):
        material['font_path'] = relocated(material['font_path'])
    content = json.loads(material['content'])
    for style in content.get('styles', []):
        font = style.get('font') or {}
        if font.get('path'):
            font['path'] = relocated(font['path'])
    material['content'] = json.dumps(content, ensure_ascii=False, separators=(',', ':'))


def build_payload(payload, template, template_meta, base, local, probe, destination,
                  assets, original_audio, style_material_id=None, layout_mode='template',
                  subtitle_placement='template', subtitle_look=None, dialogue_only=False, vietsub=False):
    from PIL import Image, ImageDraw
    payload = copy.deepcopy(payload)
    source = payload['video']
    template = copy.deepcopy(template)
    if layout_mode not in ('template', 'source-cover'):
        raise ValueError('Invalid film layout mode.')
    if subtitle_placement not in ('template', 'ocr'):
        raise ValueError('Invalid subtitle placement.')
    if layout_mode == 'template':
        canvas = template['canvas_config']
        if canvas.get('width', 0) <= 0 or canvas.get('height', 0) <= 0 or abs(canvas['width']/canvas['height']-9/16) > .001:
            raise ValueError('Set the film template canvas to 9:16 before building.')
        canvas['ratio'] = '9:16'
    else:
        template['canvas_config'].update(width=source['width'], height=source['height'], ratio='original')
    donor = local.select_style_donor(template, style_draft=None, material_id=style_material_id)
    if subtitle_look:
        if layout_mode != 'template':
            raise ValueError('Subtitle blur look requires template layout, not source-cover.')
        if template['canvas_config']['width']/template['canvas_config']['height'] != (
                subtitle_look['canvas']['width']/subtitle_look['canvas']['height']):
            raise ValueError('Template canvas aspect ratio must match the subtitle look project.')
        donor = local.make_style_donor({'materials': {}}, subtitle_look['text_material'],
            subtitle_look['text_segment'], subtitle_look['text_track'])
    if layout_mode == 'source-cover' and not payload['style'].get('font_path'):
        rich = json.loads(donor.material['content'])
        payload['style']['font_path'] = ((rich.get('styles') or [{}])[0].get('font') or {}).get('path') or donor.material.get('font_path')
    if layout_mode == 'source-cover' and not payload['style'].get('font_path'):
        raise ValueError('Template needs an installed local subtitle font, or style.font_path in the input JSON.')
    pseudo = {'video': {'total_frames': source['frames']}}
    timeline_id, project_id = uid(), uid()
    rebased = base.rebase_template_draft(template, pseudo, probe, timeline_id=timeline_id)
    draft = rebased.draft
    total_us = round(source['duration']*1_000_000)
    draft['duration'] = total_us
    video_segment = draft['tracks'][0]['segments'][0]
    if subtitle_look and subtitle_look.get('layout', {}).get('format') in ('region', 'per-caption'):
        from film_capcut_look import source_fit_scale
        canvas = draft['canvas_config']
        scale = source_fit_scale(source, canvas)
        f.log(f"Caption mapping: source {source['width']}x{source['height']} -> "
              f"canvas {canvas['width']}x{canvas['height']}, aspect-fit {scale:.6f}; "
              'text in canvas coordinates, mask in source-video coordinates.')
    video_segment['target_timerange']['start'] = round(source['video_start']*1_000_000)
    original_volume = 10**(payload['original_gain_db']/20) if dialogue_only else 1.0
    video_segment['volume'] = 0.0 if original_audio == 'mute' else original_volume
    video_segment['last_nonzero_volume'] = original_volume
    main_video = copy.deepcopy(draft['materials']['videos'][0])
    main_segment = copy.deepcopy(video_segment)
    registry_assets = []
    cover_track = {'id': uid(), 'type': 'video', 'name': 'Chinese subtitle covers',
                   'attribute': 0, 'flag': 0, 'segments': []}
    for index, cover in enumerate(payload.get('covers', []) if layout_mode == 'source-cover' else []):
        name = f'cover_{index:03}.png'
        image = Image.new('RGBA', (source['width'], source['height']), (0, 0, 0, 0))
        x, y, w, h = cover['rect']
        ImageDraw.Draw(image).rectangle((round(x), round(y), round(x+w)-1, round(y+h)-1), fill=cover['color'])
        image.save(assets/name)
        final_path = destination/'film_assets'/name
        mat = copy.deepcopy(main_video)
        mat.update(id=uid(), unique_id=uid(), type='photo', has_audio=False, duration=10800000000,
                   path=final_path.as_posix(), material_name=name, local_material_id='')
        seg = copy.deepcopy(main_segment)
        seg.update(id=uid(), material_id=mat['id'], target_timerange=span(cover['start'], cover['end']),
                   source_timerange=span(0, cover['end']-cover['start']), extra_material_refs=[],
                   volume=0.0, render_index=1, track_render_index=1)
        draft['materials']['videos'].append(mat)
        cover_track['segments'].append(seg)
        registry_assets.append((final_path, 'photo', total_us, source['width'], source['height']))
    if cover_track['segments']:
        draft['tracks'].append(cover_track)
    if layout_mode == 'source-cover':
        font = Path(payload['style']['font_path'])
        shutil.copy2(font, assets/font.name)
        font_final = destination/'film_assets'/font.name
    subtitle_track = copy.deepcopy(donor.track)
    subtitle_track.update(id=uid(), name='Vietnamese dialogue', segments=[])
    screen_tracks = []
    group = 'filmdub_'+uuid.uuid4().hex
    # Drop inherited text animation/effect references; preserve only text schema.
    donor.extra_materials = {}
    for cue in payload['subtitles']:
        synthetic = {'id': cue['id'], 'first_visible_frame': 0, 'last_visible_frame': 0}
        material, segment = local.clone_localization_entry(
            donor, draft, synthetic, cue['text'], shared_group_id=group,
            source_text='', fps=float(Fraction(source['fps'])))
        if layout_mode == 'template':
            from film_capcut_look import single_line_text_frame
            single_line_text_frame(material, cue)
        if vietsub:
            from film_capcut_karaoke import style_material, utf16
            style_material(material, utf16(cue['text']))
        segment['target_timerange'] = span(cue['start_ms']/1000, cue['end_ms']/1000)
        if layout_mode == 'template':
            region = (subtitle_look or {}).get('layout', {})
            per_layout = (subtitle_look or {}).get('caption_text_layouts', {}).get(cue['id'])
            if per_layout:
                from film_capcut_look import fit_region_text
                segment['clip'] = copy.deepcopy(donor.segment['clip'])
                factor = fit_region_text(material, segment, per_layout, local)
                if factor < 1:
                    f.log(f"{cue['id']}: font scaled {factor:.3f} to stay within source bounds, not mask width.")
            if region.get('format') == 'region' and cue.get('kind') != 'screen-text':
                from film_capcut_look import fit_region_text
                segment['clip'] = copy.deepcopy(donor.segment['clip'])
                fitted_scale = fit_region_text(material, segment, region, local)
                if fitted_scale < 1:
                    f.log(f"{cue['id']}: manual-region font scale {fitted_scale:.3f}; wording unchanged.")
            preserve_template_fonts(material, assets, destination)
            # Native scale and placement affect apparent font size too.
            segment['clip'] = copy.deepcopy(donor.segment.get('clip') or segment['clip'])
            if 'uniform_scale' in donor.segment:
                segment['uniform_scale'] = copy.deepcopy(donor.segment['uniform_scale'])
            if subtitle_placement == 'ocr' or cue.get('kind') == 'screen-text' or per_layout:
                if cue.get('position_source') != 'ocr':
                    raise ValueError(f"{cue['id']}: no verified OCR position. Use template placement or review the package.")
                x, y, w, h = cue['rect']
                canvas = draft['canvas_config']
                from film_capcut_look import source_text_position
                segment['clip']['transform'] = source_text_position(source, canvas, cue['rect'])
        else:
            text_style(material, cue['text'], payload['style'], cue['rect'], font_final)
            x, y, w, h = cue['rect']
            segment['clip']['transform'] = {'x': 2*(x+w/2)/source['width']-1,
                                             'y': 1-2*(y+h/2)/source['height']}
        segment.update(render_index=2, track_render_index=2)
        draft['materials']['texts'].append(material)
        if cue.get('kind') == 'screen-text':
            track = copy.deepcopy(subtitle_track)
            track.update(id=uid(), name='Screen text '+cue['id'], segments=[segment])
            segment['track_render_index'] = 4+len(screen_tracks)
            screen_tracks.append(track)
        else:
            subtitle_track['segments'].append(segment)
    if subtitle_look:
        from film_capcut_look import add_caption_blur, verify_caption_blur
        add_caption_blur(draft, subtitle_track['segments'], subtitle_look)
        verify_caption_blur(draft, subtitle_track['segments'])
    draft['tracks'].append(subtitle_track)
    draft['tracks'].extend(screen_tracks)
    for kind in (() if vietsub else ('dialogue',) if dialogue_only else ('background', 'dialogue')):
        audio = payload['audio'][kind]
        final_path = destination/'film_assets'/f'{kind}.wav'
        add_audio(draft, final_path, source['duration'], audio['gain_db'], kind)
        registry_assets.append((final_path, 'audio', total_us, 0, 0))
    draft['config']['subtitle_sync'] = False
    meta = base.build_meta_info(template_meta, probe, project_name=destination.name,
        project_root=destination.parent, destination=destination, duration_us=total_us,
        project_id=project_id, video_segment_id=rebased.video_segment_id)
    group0 = next(g for g in meta['draft_materials'] if g['type'] == 0)
    registry_template = group0['value'][0]
    for path, kind, dur, width, height in registry_assets:
        entry = copy.deepcopy(registry_template)
        entry.update(id=uid(), file_Path=path.as_posix(), extra_info=path.name, metetype=kind,
                     duration=dur, width=width, height=height, roughcut_time_range={'start': 0, 'duration': dur})
        group0['value'].append(entry)
    return draft, meta, timeline_id


def verify_payload(draft, template, payload, original_audio, dialogue_only=False, vietsub=False):
    for key in ('platform', 'last_modified_platform'):
        if draft[key] != template[key]:
            raise ValueError('Machine identity changed.')
    tracks = draft['tracks']
    subs = [s for t in tracks if t['type'] == 'text' for s in t['segments']]
    by_id = {s['raw_segment_id']: s for s in subs}
    if len(by_id) != len(subs) or set(by_id) != {c['id'] for c in payload['subtitles']}:
        raise ValueError('Subtitle ID mismatch.')
    for cue in payload['subtitles']:
        segment = by_id[cue['id']]
        if segment['target_timerange'] != span(cue['start_ms']/1000, cue['end_ms']/1000):
            raise ValueError('Subtitle time changed.')
        if segment['common_keyframes']:
            raise ValueError('Unexpected subtitle animation.')
    audio = [t for t in tracks if t['type'] == 'audio']
    if len(audio) != (0 if vietsub else 1 if dialogue_only else 2) or any(len(t['segments']) != 1 for t in audio):
        raise ValueError('Expected separate background and Vietnamese audio tracks.')
    original_volume = 10**(payload['original_gain_db']/20) if dialogue_only else 1.0
    if tracks[0]['segments'][0]['volume'] != (0 if original_audio == 'mute' else original_volume):
        raise ValueError('Original audio policy mismatch.')
    if dialogue_only and not vietsub and not math.isclose(audio[0]['segments'][0]['volume'],
                                         10**(payload['audio']['dialogue']['gain_db']/20)):
        raise ValueError('Vietnamese dialogue gain mismatch.')
    material_ids = {m['id'] for values in draft['materials'].values() if isinstance(values, list)
                    for m in values if isinstance(m, dict) and 'id' in m}
    seen = set()
    for t in tracks:
        for s in t['segments']:
            if s['id'] in seen or s['material_id'] not in material_ids:
                raise ValueError('Duplicate segment or missing material.')
            seen.add(s['id'])


def build_voice_payload(payload, template, template_meta, base, probe, destination):
    source = payload['video']
    timeline_id = uid()
    rebased = base.rebase_template_draft(template, {'video': {'total_frames': source['frames']}},
                                       probe, timeline_id=timeline_id)
    draft = rebased.draft
    total_us = round(source['duration']*1_000_000)
    draft['duration'] = total_us
    video = draft['tracks'][0]['segments'][0]
    video.update(volume=10**(payload['original_gain_db']/20),
                 last_nonzero_volume=10**(payload['original_gain_db']/20),
                 extra_material_refs=[], common_keyframes=[], keyframe_refs=[])
    video['target_timerange']['start'] = round(source['video_start']*1_000_000)
    # Discard ALL inherited media/effects, including video extras from the donor.
    for name, value in draft['materials'].items():
        if isinstance(value, list) and name != 'videos':
            draft['materials'][name] = []
    draft['tracks'][0].update(attribute=0, flag=0)
    draft['config']['subtitle_sync'] = False
    final_path = destination/'film_assets/dialogue.wav'
    add_audio(draft, final_path, source['duration'], payload['audio']['dialogue']['gain_db'], 'Vietnamese dialogue')
    meta = base.build_meta_info(template_meta, probe, project_name=destination.name,
        project_root=destination.parent, destination=destination, duration_us=total_us,
        project_id=uid(), video_segment_id=rebased.video_segment_id)
    registry = next(g['value'] for g in meta['draft_materials'] if g['type'] == 0)
    entry = copy.deepcopy(registry[0])
    entry.update(id=uid(), file_Path=final_path.as_posix(), extra_info=final_path.name,
                 metetype='audio', duration=total_us, width=0, height=0,
                 roughcut_time_range={'start': 0, 'duration': total_us})
    registry.append(entry)
    verify_voice_payload(draft, template, payload)
    return draft, meta, timeline_id


def verify_voice_payload(draft, template, payload):
    if any(draft[k] != template[k] for k in ('platform', 'last_modified_platform')):
        raise ValueError('Machine identity changed.')
    tracks = draft['tracks']
    if [t['type'] for t in tracks] != ['video', 'audio'] or any(len(t['segments']) != 1 for t in tracks):
        raise ValueError('Voice-only project must have exactly one video and one audio segment.')
    for i, gain in enumerate((payload['original_gain_db'], payload['audio']['dialogue']['gain_db'])):
        segment = tracks[i]['segments'][0]
        if not math.isclose(segment['volume'], 10**(gain/20)):
            raise ValueError('Voice-only audio gain mismatch.')
        if segment.get('extra_material_refs') or segment.get('common_keyframes') or segment.get('keyframe_refs'):
            raise ValueError('Inherited effects or keyframes in voice-only project.')
    for name, value in draft['materials'].items():
        if isinstance(value, list) and name not in ('videos', 'audios') and value:
            raise ValueError('Unexpected materials in voice-only project: ' + name)
    if len(draft['materials']['videos']) != 1 or len(draft['materials']['audios']) != 1:
        raise ValueError('Unexpected video/audio materials.')


def build(args, payload=None):
    base, local = helpers(args.meme_tools)
    if args.install and base.capcut_is_running():
        raise ValueError('Close CapCut before installing the film project.')
    payload = f.read_json(args.subtitles_json) if payload is None else payload
    content_mode = getattr(args, 'content_mode', 'full')
    vietsub = content_mode == 'vietsub'
    with_subtitles = content_mode in ('video-dialogue-subtitles', 'vietsub')
    voice_only = content_mode in ('video-dialogue', 'video-dialogue-subtitles')
    video = Path(args.video).resolve()
    dialogue = None if vietsub else Path(args.dialogue).resolve()
    background = None if voice_only or vietsub else Path(args.background).resolve()
    validate_input(payload, video, background, dialogue, voice_only=voice_only, with_subtitles=with_subtitles, vietsub=vietsub)
    if (voice_only or vietsub) and args.original_audio != 'keep':
        raise ValueError('Video-dialogue mode keeps original audio enabled.')
    probe = base.probe_video(video)
    if probe.rotation_degrees:
        raise ValueError('Rotated source requires review; no automatic rotation/crop in film pilot.')
    template_path = Path(args.template_project).resolve()
    template = f.read_json(template_path/'draft_content.json')
    meta = f.read_json(template_path/'draft_meta_info.json')
    subtitle_look = None
    if (not voice_only or with_subtitles) and getattr(args, 'subtitle_look_project', None):
        from film_capcut_look import load_look
        subtitle_look = load_look(args.subtitle_look_project)
    if with_subtitles and not subtitle_look:
        raise ValueError('Subtitle mode requires --subtitle-look-project with a Blur/Rectangle look.')
    subtitle_format = getattr(args, 'subtitle_format', 'template')
    subtitle_rect = getattr(args, 'subtitle_rect', None)
    if subtitle_format not in ('template', '9:16', 'region'):
        raise ValueError('Unknown subtitle format.')
    if subtitle_rect is not None and subtitle_format not in ('9:16', 'region'):
        raise ValueError('--subtitle-rect requires --subtitle-format 9:16 or region.')
    if subtitle_format == 'region':
        if not with_subtitles or not subtitle_look or getattr(args, 'subtitle_placement', 'template') != 'template':
            raise ValueError('Manual region requires video-dialogue-subtitles, a look and template placement.')
        if 'caption_regions' in payload:
            from film_capcut_look import caption_region_look
            subtitle_look = caption_region_look(subtitle_look, payload['video'], template['canvas_config'],
                                               payload['caption_regions'], payload.get('screen_text_regions'))
            f.log('Caption-specific masks; text size uses source bounds independently of mask width.')
        else:
            from film_capcut_look import region_look
            subtitle_look = region_look(subtitle_look, payload['video'], template['canvas_config'], subtitle_rect)
            f.log('Manual subtitle/mask region (source pixels): '+str(subtitle_rect))
    elif subtitle_format == 'template' and payload.get('manual_caption_regions') and subtitle_look:
        from film_capcut_look import caption_region_look
        if subtitle_format == 'template' and set(payload['manual_caption_regions']) != {
                c['id'] for c in payload['subtitles']}:
            raise ValueError('Partial manual regions cannot be mixed with template positions. '
                             'Rebuild with --subtitle-rect auto-per-caption to locate remaining captions.')
        manual = payload['manual_caption_regions']
        subtitle_look = caption_region_look(subtitle_look, payload['video'], template['canvas_config'],
            {c['id']: manual[c['id']] for c in payload['subtitles']
             if c['id'] in manual and c.get('kind') != 'screen-text'},
            {c['id']: manual[c['id']] for c in payload['subtitles']
             if c['id'] in manual and c.get('kind') == 'screen-text'})
        f.log(f'Reviewed caption positions: {len(manual)} IDs; video-local masks and aspect-fit text.')
    if subtitle_format == '9:16':
        if not with_subtitles or not subtitle_look:
            raise ValueError('9:16 subtitle format requires video-dialogue-subtitles and a look project.')
        if getattr(args, 'subtitle_placement', 'template') != 'template':
            raise ValueError('9:16 subtitle format cannot be combined with OCR placement.')
        from film_capcut_look import portrait_look
        subtitle_look = portrait_look(subtitle_look, payload['video'], subtitle_rect)
        template['canvas_config'].update(width=1080, height=1920, ratio='9:16')
        f.log('9:16 subtitle/mask region (source pixels): '+str(subtitle_look['layout']['source_rect'])+
              '. Check Chinese subtitle coverage in CapCut; this is not automatic OCR placement.')
    if payload.get('karaoke') and not with_subtitles:
        raise ValueError('Karaoke requires the video-dialogue-subtitles mode.')
    root = Path(args.project_root).resolve() if args.install else f.ROOT/'project_previews'
    if root.is_relative_to(f.ROOT.parent/'Project1'):
        raise ValueError('Film projects must not be written into the meme workspace.')
    root.mkdir(parents=True, exist_ok=True)
    name = base.sanitize_project_name(args.project_name)
    destination = root/name
    if destination.is_relative_to(template_path):
        raise ValueError('Destination must not be inside the template project.')
    if destination.exists():
        raise ValueError('Project exists; choose another name. No overwrite.')
    staging = root/('.filmdub-'+uuid.uuid4().hex+'.tmp')
    try:
        shutil.copytree(template_path, staging)
        assets = staging/'film_assets'
        if assets.exists():
            raise ValueError('Template already has film_assets; use the clean style template.')
        assets.mkdir()
        # Freeze audio inputs into the project, but keep the original video as requested.
        inputs = [] if vietsub else [(dialogue, 'dialogue')] if voice_only else [(background, 'background'), (dialogue, 'dialogue')]
        for path, kind in inputs:
            if f.probe(path)['streams'][0].get('codec_name') not in ('pcm_s16le', 'pcm_s24le', 'pcm_s32le', 'pcm_f32le'):
                raise ValueError('Use PCM WAV tracks from the FilmDub render.')
            shutil.copy2(path, assets/f'{kind}.wav')
        if voice_only and not with_subtitles:
            draft, project_meta, timeline_id = build_voice_payload(payload, template, meta, base, probe, destination)
        else:
            draft, project_meta, timeline_id = build_payload(payload, template, meta, base, local,
                probe, destination, assets, args.original_audio, getattr(args, 'style_material_id', None),
                layout_mode=getattr(args, 'layout_mode', 'template'),
                subtitle_placement=getattr(args, 'subtitle_placement', 'template'),
                subtitle_look=subtitle_look, dialogue_only=with_subtitles, vietsub=vietsub)
            verify_payload(draft, template, payload, args.original_audio, dialogue_only=with_subtitles, vietsub=vietsub)
            if payload.get('karaoke'):
                from film_capcut_karaoke import apply_karaoke
                apply_karaoke(draft, payload)
                if payload['karaoke'].get('review_mode'):
                    f.atomic_json(staging/'karaoke-review.json', {
                        'type': 'filmdub-karaoke-preview-review-v1',
                        'alignment_report': payload['karaoke']['report'],
                        'alignment_signature': payload['karaoke']['signature'],
                        'needs_listening_review': True,
                        'lines': [{k: row[k] for k in ('id', 'text', 'start', 'end', 'mode', 'review_issue')}
                                  for row in payload['karaoke']['items']]})
        old_cover = base.write_project_cover
        try:
            base.write_project_cover = lambda src, out: f.ffmpeg('-ss', '0', '-i', src,
                '-frames:v', '1', '-vf', 'scale=960:-2', '-update', '1', out)
            base.write_project_files(staging, draft, project_meta, timeline_id=timeline_id, video_path=video)
        finally:
            base.write_project_cover = old_cover
        if (staging/'draft_content.json').read_bytes() != (staging/'Timelines'/timeline_id/'draft_content.json').read_bytes():
            raise ValueError('Timeline mirror mismatch.')
        mapping = f.read_json(staging/'Timelines'/timeline_id/'common_attachment/attachment_id_mapping.json')
        if {x['uuid'] for x in mapping['id_mapping']['mapping']} != set(base.active_segment_ids(draft)):
            raise ValueError('Timeline registry missing segments.')
        f.atomic_json(staging/'filmdub_build.json', {'type': 'filmdub-project-build-v1',
            'input': payload, 'original_audio': args.original_audio,
            'content_mode': content_mode,
            'layout_mode': getattr(args, 'layout_mode', 'template'),
            'subtitle_placement': getattr(args, 'subtitle_placement', 'template'),
            'subtitle_format': subtitle_format,
            'subtitle_layout': subtitle_look.get('layout') if subtitle_look else None,
            'subtitle_look': {'project': subtitle_look['project'], 'revision': subtitle_look['revision'],
                             'blur': .5, 'mask': subtitle_look['mask']['config']}
                            if subtitle_look else None,
            'helpers': {p.name: f.file_hash(p) for p in Path(args.meme_tools).glob('*.py')
                        if p.name in ('build_capcut_project.py', 'localize_capcut_draft.py', 'validate_capcut_keyframe_draft.py')},
            'manual_capcut_acceptance_required': True})
        if args.install and base.capcut_is_running():
            raise ValueError('CapCut opened during build. Close it and retry.')
        os.rename(staging, destination)
    finally:
        if staging.exists():
            resolved = staging.resolve()
            if resolved.parent != root.resolve() or not resolved.name.startswith('.filmdub-'):
                raise ValueError('Unsafe staging cleanup path.')
            shutil.rmtree(resolved)
    f.log(f'Film project ready: {destination}')
    if payload.get('karaoke', {}).get('review_mode'):
        rows = payload['karaoke']['items']
        f.log(f"KARAOKE PREVIEW: {sum(r['mode']=='static' for r in rows)} static white caption(s); "
              f"{sum(r['mode']=='karaoke' and bool(r['review_issue']) for r in rows)} karaoke warning(s). "
              f"Listen before export. Details: {destination/'karaoke-review.json'}")
    if vietsub:
        f.log('Vietsub: original audio ON at 100%; yellow captions and synchronized mask. No TTS or karaoke.')
    elif voice_only:
        f.log(f"Original audio ON ({payload['original_gain_db']:+g} dB); Vietnamese dialogue "
              f"{payload['audio']['dialogue']['gain_db']:+g} dB. Listen for overlap/clipping in CapCut.")
    elif args.original_audio == 'keep':
        f.log('Original video audio is ON. Mute it in CapCut before listening/exporting.')
    return destination


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--subtitle-placement', choices=('template', 'ocr'), default='template',
                   help='Keep template position, or map Chinese OCR center into the aspect-fit video; preserve native style.')
    p.add_argument('subtitles_json')
    p.add_argument('--video', required=True)
    p.add_argument('--background', required=True)
    p.add_argument('--dialogue', required=True)
    p.add_argument('--template-project', required=True)
    p.add_argument('--subtitle-look-project',
                   help='Read text style, Blur and inverted Rectangle from a separate CapCut project; time blur to subtitles.')
    p.add_argument('--project-name', required=True)
    p.add_argument('--project-root', default=str(DEFAULT_ROOT))
    p.add_argument('--meme-tools', default=str(DEFAULT_HELPERS))
    p.add_argument('--style-material-id')
    p.add_argument('--layout-mode', choices=('template', 'source-cover'), default='template',
                   help='Default: native template text/background on 9:16, no cover PNG. source-cover is the legacy layout.')
    p.add_argument('--original-audio', choices=('mute', 'keep'), default='keep')
    p.add_argument('--install', action='store_true', help='Install into CapCut; otherwise build under FilmDubLab/project_previews.')
    try:
        build(p.parse_args())
    except (OSError, ValueError, KeyError, ImportError) as exc:
        p.exit(2, f'Film CapCut build failed: {exc}\n')


if __name__ == '__main__':
    main()
