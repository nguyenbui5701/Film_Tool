"""Build original video and Vietnamese dialogue, optionally with subtitle blur/mask."""
import argparse
import math
import os
import re
from pathlib import Path

import filmdub as f
import build_film_capcut_project as builder


def vietsub_payload(job, *, allow_unpositioned_screen_text=False):
    root, data = f.load_job(job)
    from film_ai_review_gate import pending
    if pending(data):
        raise ValueError('Resolve pending AI caption decisions before building vietsub.')
    source = data['source']
    default_rect = [source['width']*.1, source['height']*.81, source['width']*.8, source['height']*.12]
    cues = []
    for row in data['lines']:
        kind = row.get('kind', 'speech')
        if kind not in ('speech', 'subtitle', 'screen-text'):
            continue
        text = row.get('subtitle_vi', row.get('spoken_vi', ''))
        if not isinstance(text, str) or not text.strip() or re.search(r'[\u3400-\u9fff\uac00-\ud7af]', text):
            raise ValueError(row['id']+': supply non-empty Vietnamese subtitle_vi.')
        start = row.get('caption_start', row['start'])
        end = row.get('caption_end', row['end'])
        if (not all(type(x) in (int, float) and math.isfinite(x) for x in (start, end))
                or not 0 <= start < end <= source['duration']):
            raise ValueError(row['id']+': invalid source-caption timing.')
        box = row.get('caption_bbox')
        if kind == 'screen-text' and not box and not allow_unpositioned_screen_text:
            raise ValueError(row['id']+': screen-text needs its reviewed OCR rectangle.')
        cues.append({'id': row['id'], 'text': text.strip(),
                     'source_line_count': max(1, len(row.get('original', '').strip().splitlines())),
                     'kind': 'screen-text' if kind == 'screen-text' else 'subtitle',
                     'start_ms': round(start*1000),
                     'end_ms': min(round(end*1000), math.floor(source['duration']*1000)),
                     'rect': [box[k] for k in ('x', 'y', 'width', 'height')] if box else list(default_rect),
                     'position_source': 'ocr' if box else 'default'})
    cues.sort(key=lambda cue: (cue['start_ms'], cue['end_ms'], cue['id']))
    manual_regions = {cue['id']: cue['rect'] for cue in cues if cue.get('position_source') == 'ocr'}
    result = {'type': 'filmdub-vietsub-project-v1', 'video': source, 'original_gain_db': 0,
              'audio': {}, 'covers': [], 'style': {'source': 'template', 'text_color': '#f0ff00'},
              'subtitles': cues, 'provenance': {'job': job, 'dialogue_revision': f.digest(data),
                                               'timing_source': 'source-caption'}}
    if manual_regions:
        result['manual_caption_regions'] = manual_regions
    return result


def render_payload(job, render, original_gain=-6, dialogue_gain=3, with_subtitles=False, karaoke=False):
    if karaoke and not with_subtitles:
        raise ValueError('--karaoke requires --with-subtitles.')
    root, data = f.load_job(job)
    folder = f.inside(root, 'renders/' + f.safe_id(render))
    manifest = f.read_json(folder/'render.json')
    if manifest['source'] != data['source'] or manifest['script'] != f.script_signature(data):
        raise ValueError('Render does not match the current script/source. Use the matching render.')
    rows = {row['id']: row for row in f.spoken_rows(data)}
    fits = manifest['fits']
    if len(fits) != len(rows) or {fit['id'] for fit in fits} != set(rows):
        raise ValueError('Render must cover every spoken line exactly once.')
    for fit in fits:
        if fit['take'] != rows[fit['id']].get('chosen_take'):
            raise ValueError('Selected take changed after render.')
    path = folder/'dialogue.vi.wav'
    payload = {'type': 'filmdub-voice-project-v1', 'video': data['source'],
            'original_gain_db': original_gain,
            'audio': {'dialogue': {'path': str(path), 'sha256': f.file_hash(path), 'gain_db': dialogue_gain}},
            'provenance': {'job': job, 'render': render, 'render_manifest_sha256': f.file_hash(folder/'render.json')}}
    if with_subtitles:
        from export_subtitles import captions
        from film_ai_review_gate import require_final
        require_final(data, root)
        source = data['source']
        rect = [source['width']*.1, source['height']*.81, source['width']*.8, source['height']*.12]
        payload.update(type='filmdub-voice-subtitles-v1', covers=[], style={'source': 'template'},
                       subtitles=[{**cue, 'rect': cue.get('source_rect', rect),
                                   'position_source': 'ocr' if cue.get('source_rect') else 'default'}
                                  for cue in captions(data, manifest, 'turn')])
        source_rows = {row['id']: row for row in data['lines']}
        for cue in payload['subtitles']:
            cue['source_line_count'] = max(1, len(source_rows[cue['id']].get('original', '').strip().splitlines()))
        if karaoke:
            for cue in payload['subtitles']:
                cue['text'] = rows[cue['id']]['spoken_vi'].strip()
                f.validate_spoken({**rows[cue['id']], 'spoken_vi': cue['text']})
    return payload


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--job', required=True)
    p.add_argument('--render', help='Required for voice projects; not used with --vietsub.')
    p.add_argument('--vietsub', action='store_true',
                   help='Original audio at 100%%, yellow subtitles and mask only; no WAV/render/karaoke.')
    p.add_argument('--template-project', default=os.environ.get(
        'FILMDUB_CAPCUT_TEMPLATE_PROJECT', str(builder.DEFAULT_ROOT/'sr14_end')))
    p.add_argument('--project-name', required=True)
    p.add_argument('--project-root', default=str(builder.DEFAULT_ROOT))
    p.add_argument('--meme-tools', default=str(builder.DEFAULT_HELPERS))
    p.add_argument('--original-gain-db', type=float, default=None)
    p.add_argument('--dialogue-gain-db', type=float, default=3)
    p.add_argument('--with-subtitles', action='store_true',
                   help='Add Vietnamese subtitles and synchronized Blur/Rectangle layers.')
    p.add_argument('--subtitle-format', choices=('template', '9:16', 'region'), default='template',
                   help='Keep the existing look, or use a shared subtitle/mask layout for portrait source video.')
    p.add_argument('--subtitle-rect', nargs='+', metavar='VALUE',
                   help='auto for a fixed region, auto-per-caption for separate masks, or X Y WIDTH HEIGHT.')
    p.add_argument('--karaoke', action='store_true',
                   help='Use aligned spoken_vi with white-to-yellow cumulative word highlighting.')
    p.add_argument('--karaoke-review', action='store_true',
                   help='Preview low-score timing with warnings; invalid timing stays static white. Requires --karaoke.')
    p.add_argument('--subtitle-look-project',
                   default=os.environ.get(
                       'FILMDUB_CAPCUT_LOOK_PROJECT',
                       str(builder.DEFAULT_ROOT/'f04_full_ai_film_ocr_v2')),
                   help='Read-only native text/Blur/Rectangle style reference.')
    p.add_argument('--install', action='store_true')
    args = p.parse_args()
    try:
        if args.vietsub:
            if args.karaoke or args.karaoke_review:
                raise ValueError('--vietsub cannot be combined with karaoke.')
            if args.original_gain_db not in (None, 0):
                raise ValueError('--vietsub keeps original audio at 0 dB (100%).')
            args.with_subtitles = True
            args.original_gain_db = 0
        else:
            if not args.render:
                raise ValueError('--render is required unless --vietsub is selected.')
            if args.original_gain_db is None:
                args.original_gain_db = -6
        from film_auto_subtitle_rect import parse_rect
        args.subtitle_rect = parse_rect(args.subtitle_rect)
        automatic = args.subtitle_rect == 'auto'
        per_caption = args.subtitle_rect == 'auto-per-caption'
        if automatic or per_caption:
            args.subtitle_format = 'region'
        if args.subtitle_format != 'template' and not args.with_subtitles:
            raise ValueError('--subtitle-format requires --with-subtitles.')
        if args.subtitle_rect is not None and args.subtitle_format not in ('9:16', 'region'):
            raise ValueError('--subtitle-rect requires --subtitle-format 9:16 or region.')
        if args.subtitle_format == 'region' and args.subtitle_rect is None:
            raise ValueError('--subtitle-format region requires --subtitle-rect X Y WIDTH HEIGHT.')
        if args.karaoke_review and not args.karaoke:
            raise ValueError('--karaoke-review requires --karaoke.')
        payload = (vietsub_payload(args.job, allow_unpositioned_screen_text=per_caption) if args.vietsub else
                   render_payload(args.job, args.render, args.original_gain_db, args.dialogue_gain_db,
                                  with_subtitles=args.with_subtitles, karaoke=args.karaoke))
        manual = payload.get('manual_caption_regions', {})
        if (args.with_subtitles and args.subtitle_format == 'template' and manual
                and set(manual) != {c['id'] for c in payload['subtitles']}):
            # Do not silently alternate between source positions and a donor layout.
            per_caption = True
            args.subtitle_format = 'region'
            f.log('Partial manual regions: resolving remaining caption positions from Paddle/cache; '
                  'reviewed boxes and source text are unchanged.')
        if automatic:
            from film_auto_subtitle_rect import resolve
            args.subtitle_rect, evidence = resolve(args.job)
            payload['provenance']['auto_subtitle_region'] = evidence
        if per_caption:
            from film_caption_regions import resolve
            ids = [cue['id'] for cue in payload['subtitles']]
            rects, evidence = resolve(args.job, ids)
            payload['caption_regions'] = {cue['id']: rects[cue['id']] for cue in payload['subtitles']
                                          if cue.get('kind') != 'screen-text'}
            payload['screen_text_regions'] = {cue['id']: rects[cue['id']] for cue in payload['subtitles']
                                              if cue.get('kind') == 'screen-text'}
            payload['provenance']['caption_regions'] = evidence
            for cue in payload['subtitles']:
                if cue['id'] in rects:
                    cue.update(rect=rects[cue['id']], position_source='ocr')
            args.subtitle_rect = None
        if args.karaoke:
            from film_karaoke_align import request_for, load_report
            folder, spec = request_for(args.job, args.render)
            path, report = load_report(folder, spec, review=args.karaoke_review)
            payload['karaoke'] = {'type': 'filmdub-karaoke-capcut-v1', 'timing_source': 'rendered-wav-alignment',
                'report': str(path), 'report_sha256': f.file_hash(path), 'signature': report['signature'],
                'review_mode': args.karaoke_review,
                'items': [{**item, 'words': entry['words'], 'mode': entry.get('mode', 'karaoke'),
                           'review_issue': entry.get('review_issue', '')}
                          for item, entry in zip(spec['items'], report['items'])]}
            for entry in payload['karaoke']['items']:
                if entry['review_issue']:
                    f.log(f"Karaoke review {entry['id']} [{entry['mode']}]: {entry['review_issue']}")
            f.log('Karaoke displays spoken_vi to match the WAV; saved subtitle_vi remains unchanged.')
        if args.with_subtitles and args.subtitle_format == 'template' and not manual:
            f.log('WARNING: template placement selected: subtitle/mask positions come from the look project, '
                  'NOT the Chinese text in this video. Use --subtitle-rect auto-per-caption for source positions. '
                  'A successful template build does not confirm subtitle coverage.')
        args.video = payload['video']['path']
        args.dialogue = None if args.vietsub else payload['audio']['dialogue']['path']
        args.original_audio = 'keep'
        args.content_mode = ('vietsub' if args.vietsub else
                             'video-dialogue-subtitles' if args.with_subtitles else 'video-dialogue')
        args.layout_mode = 'template'
        args.subtitle_placement = 'template' if args.with_subtitles else 'none'
        args.template_project = str(Path(args.template_project).expanduser())
        builder.build(args, payload=payload)
    except (OSError, ValueError, KeyError, ImportError) as exc:
        p.exit(2, f'Film voice project failed: {exc}\n')


if __name__ == '__main__':
    main()
