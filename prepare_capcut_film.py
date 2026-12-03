"""Export a portable caption/cover contract for the independent film builder."""
import argparse
from pathlib import Path

import export_subtitles as subs
import filmdub as f


def package(root, data, render_name, cover):
    from film_ai_review_gate import require_final
    require_final(data, root)
    render = f.inside(root, 'renders/' + f.safe_id(render_name))
    manifest = f.read_json(render/'render.json')
    cues = subs.captions(data, manifest, 'turn')
    if data.get('ai_review'):
        for row in data['lines']:
            if row.get('kind') != 'screen-text':
                continue
            text = row.get('subtitle_vi', '')
            f.validate_spoken({**row, 'spoken_vi': text})
            box = row['caption_bbox']
            cues.append({'id': row['id'], 'text': text, 'kind': 'screen-text', 'start_ms': round(row['caption_start']*1000),
                'end_ms': round(row['caption_end']*1000), 'audio_end_ms': round(row['caption_end']*1000),
                'source_rect': [box[k] for k in ('x', 'y', 'width', 'height')],
                'source_caption_interval': [row['caption_start'], row['caption_end']]})
        cues.sort(key=lambda r: (r['start_ms'], r['id']))
    if f.file_hash(render/'mix.vi.wav') != manifest['mix_sha256']:
        raise ValueError('Render mix changed.')
    if cover:
        subs.dark_ass(data, cues, cover)  # Shared bounds/source validation.
    source = data['source']
    rect = cover['rect'] if cover else [source['width']*.1, source['height']*.81,
                                       source['width']*.8, source['height']*.12]
    dialogue = render/'dialogue.vi.wav'
    background = f.inside(root, manifest['background']['path'])
    if f.file_hash(background) != manifest['background']['sha256']:
        raise ValueError('Reviewed background changed.')
    for path in (dialogue, background):
        if abs(f.duration(path) - source['duration']) > .1:
            raise ValueError('Audio must span the complete source timeline from t=0.')
    return {'type': 'filmdub-capcut-input-v1', 'video': source,
            'subtitles': [{**cue, 'rect': cue.get('source_rect', rect),
                           'position_source': 'ocr' if cue.get('source_rect') else 'default'} for cue in cues],
            'covers': [],
            'style': {'source': 'template'},
            'layout': {'mode': 'template', 'canvas_ratio': '9:16', 'separate_covers': False},
            'audio': {
                'background': {'path': str(background), 'sha256': f.file_hash(background),
                               'gain_db': manifest['background_gain_db']},
                'dialogue': {'path': str(dialogue), 'sha256': f.file_hash(dialogue), 'gain_db': 0}},
            'provenance': {'render': render_name, 'script': manifest['script'],
                           'render_manifest_sha256': f.file_hash(render/'render.json')},
            'review_note': 'Native template font, size, colors and background; 9:16 canvas. No separate cover PNGs. Source video metadata is unchanged.'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--job', required=True)
    p.add_argument('--render', required=True)
    p.add_argument('--cover-config')
    p.add_argument('--output', required=True)
    args = p.parse_args()
    try:
        root, data = f.load_job(args.job)
        output = Path(args.output).resolve()
        if not output.is_relative_to(f.ROOT) or output.exists():
            raise ValueError('Use a new output JSON inside FilmDubLab.')
        cover = f.read_json(args.cover_config) if args.cover_config else None
        f.atomic_json(output, package(root, data, args.render, cover))
        f.log(f'Film CapCut input: {output}')
    except (OSError, ValueError, KeyError) as exc:
        p.exit(2, f'Film package failed: {exc}\n')


if __name__ == '__main__':
    main()
