"""Export spoken Vietnamese captions from an existing mix, without burning pixels."""
import argparse
import math
import os
from pathlib import Path
import tempfile

import filmdub as f


def timestamp(milliseconds, separator=','):
    hours, rem = divmod(milliseconds, 3600000)
    minutes, rem = divmod(rem, 60000)
    seconds, ms = divmod(rem, 1000)
    return f'{hours:02}:{minutes:02}:{seconds:02}{separator}{ms:03}'


def captions(data, manifest, end_policy='audio'):
    if end_policy not in ('audio', 'turn'):
        raise ValueError('Caption end policy must be audio or turn.')
    if manifest['script'] != f.script_signature(data) or manifest['source'] != data['source']:
        raise ValueError('Mix and current dialogue/source differ; use the matching render.')
    rows = {row['id']: row for row in f.spoken_rows(data)}
    fits = manifest['fits']
    ids = [fit['id'] for fit in fits]
    if len(ids) != len(set(ids)) or set(ids) != set(rows):
        raise ValueError('Mix must contain exactly one fitted take for every spoken line.')
    result = []
    ordered = sorted(fits, key=lambda item: item['start'])
    for index, fit in enumerate(ordered):
        row = rows[fit['id']]
        f.validate_spoken(row)
        if fit['take'] != row.get('chosen_take'):
            raise ValueError('Selected take differs from the mixed take; render again.')
        start, end = fit['start'], fit['end']
        allowed_end = row['end']
        if fit.get('timing_window') == 'following-gap':
            next_start = rows[ordered[index+1]['id']]['start'] if index+1 < len(ordered) else data['source']['duration']
            allowed_end = fit.get('slot_end', row['end'])
            if (not math.isfinite(allowed_end) or allowed_end < row['end'] - .001
                    or allowed_end > next_start + 1/48000):
                raise ValueError('Invalid following-gap caption boundary.')
        if (not all(math.isfinite(t) for t in (start, end))
                or not 0 <= start < end <= data['source']['duration']
                or abs(start - row['start']) > .001
                or end > allowed_end + 1/48000):
            raise ValueError('Invalid fitted caption timing.')
        audio_end_ms = round(end * 1000)
        if end_policy == 'turn':
            end = max(row['end'], end)
        start_ms, end_ms = round(start * 1000), round(end * 1000)
        if end_ms <= start_ms or (result and start_ms < result[-1]['end_ms']):
            raise ValueError('Captions overlap or collapse after millisecond rounding.')
        # Empty SRT lines delimit cues; collapse only blank lines inside a cue.
        text = '\n'.join(part.strip() for part in row.get('subtitle_vi', row['spoken_vi']).splitlines() if part.strip())
        f.validate_spoken({**row, 'spoken_vi': text})
        result.append({'id': row['id'], 'start_ms': start_ms, 'end_ms': end_ms,
                       'audio_end_ms': audio_end_ms, 'text': text})
        if row.get('caption_bbox'):
            box = row['caption_bbox']
            result[-1]['source_rect'] = [box[k] for k in ('x', 'y', 'width', 'height')]
            result[-1]['source_caption_interval'] = [row['caption_start'], row['caption_end']]
    if not result:
        raise ValueError('No spoken captions to export.')
    return result


def serialize(cues, vtt=False):
    blocks = []
    for i, cue in enumerate(cues, 1):
        start = timestamp(cue['start_ms'], '.' if vtt else ',')
        end = timestamp(cue['end_ms'], '.' if vtt else ',')
        # Escape markup, not Vietnamese diacritics or line breaks.
        text = cue['text'].replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        blocks.append(f'{i}\n{start} --> {end}\n{text}\n')
    return ('WEBVTT\n\n' if vtt else '') + '\n'.join(blocks)


def stream_hash(path, stream):
    return f.run(['ffmpeg', '-v', 'error', '-i', path, '-map', stream, '-c', 'copy',
                  '-f', 'hash', '-hash', 'sha256', '-'], capture=True).strip()


def ass_time(seconds):
    centiseconds = round(seconds * 100)
    hours, rem = divmod(centiseconds, 360000)
    minutes, rem = divmod(rem, 6000)
    secs, cs = divmod(rem, 100)
    return f'{hours}:{minutes:02}:{secs:02}.{cs:02}'


def dark_ass(data, cues, cover):
    source = data['source']
    if cover['source_sha256'] != source['sha256']:
        raise ValueError('Cover configuration is for a different video.')
    x, y, width, height = cover['rect']
    size = cover.get('font_size', 52)
    values = (x, y, width, height, size)
    if (not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values)
            or not (0 <= x < x + width <= source['width'])
            or not (0 <= y < y + height <= source['height']) or not 12 <= size <= height):
        raise ValueError('Cover rectangle/font is outside the canvas.')
    lines = [
        '[Script Info]', 'ScriptType: v4.00+',
        f"PlayResX: {source['width']}", f"PlayResY: {source['height']}",
        'WrapStyle: 2', 'ScaledBorderAndShadow: yes', '', '[V4+ Styles]',
        'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding',
        f'Style: Default,Arial,{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,5,0,0,0,1',
        '', '[Events]', 'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text']

    def event(layer, start, end, text):
        lines.append(f'Dialogue: {layer},{ass_time(start)},{ass_time(end)},Default,,0,0,0,,{text}')

    # Cover source-caption visibility separately from the dubbed speaking turns.
    intervals = list(cover['intervals']) + [[c['start_ms']/1000, c['end_ms']/1000] for c in cues]
    merged = []
    for start, end in sorted(intervals):
        if not all(math.isfinite(t) for t in (start, end)) or not 0 <= start < end <= source['duration']:
            raise ValueError('Invalid source-cover interval.')
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    for start, end in merged:
        event(0, start, end, rf'{{\an7\pos({x},{y})\bord0\shad0\1c&H141414&\p1}}'
              f'm 0 0 l {width} 0 l {width} {height} l 0 {height}' + r'{\p0}')
    for cue in cues:
        text = cue['text']
        if any(ch in text for ch in ('{', '}', '\\')):
            raise ValueError('ASS control characters in spoken text; review before burning captions.')
        # A single line is intentional for this six-line pilot; no auto-wrapping.
        event(1, cue['start_ms']/1000, cue['end_ms']/1000,
              rf'{{\an5\pos({x+width/2},{y+height/2})}}' + text.replace('\n', r'\N'))
    return '\n'.join(lines) + '\n'


def export(args):
    root, data = f.load_job(args.job)
    from film_ai_review_gate import require_final
    require_final(data, root)
    render = f.inside(root, 'renders/' + f.safe_id(args.render))
    manifest = f.read_json(render / 'render.json')
    end_policy = getattr(args, 'end_policy', 'turn')
    cues = captions(data, manifest, end_policy)
    cover = f.read_json(args.cover_config) if args.cover_config else None
    ass = dark_ass(data, cues, cover) if cover else None
    if f.file_hash(render / 'mix.vi.wav') != manifest['mix_sha256']:
        raise ValueError('Mixed audio changed since render.')
    preview = render / 'preview.vi.mp4'
    final = f.inside(root, 'subtitles/' + f.safe_id(args.name))
    if final.exists():
        raise ValueError('Subtitle output exists; choose a new --name.')
    final.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=final.parent, prefix='subtitles-') as temp:
        out = Path(temp)
        (out / 'dialogue.vi.srt').write_text(serialize(cues), encoding='utf-8')
        (out / 'dialogue.vi.vtt').write_text(serialize(cues, vtt=True), encoding='utf-8')
        video = out / 'preview.vi.softsubs.mp4'
        f.ffmpeg('-copyts', '-i', preview, '-i', out / 'dialogue.vi.srt',
                 '-map', '0:v:0', '-map', '0:a:0', '-map', '1:s:0',
                 '-c:v', 'copy', '-c:a', 'copy', '-c:s', 'mov_text',
                 '-metadata:s:s:0', 'language=vie', '-disposition:s:0', 'default',
                 '-movflags', '+faststart', video)
        info = f.probe(video)
        source = data['source']
        v = next(s for s in info['streams'] if s['codec_type'] == 'video')
        if (int(v['nb_frames']) != source['frames'] or v['avg_frame_rate'] != source['fps']
                or abs(float(info['format']['duration']) - source['duration']) > .05):
            raise ValueError('Subtitle mux changed frame count, FPS or duration.')
        for stream in ('0:v:0', '0:a:0'):
            if stream_hash(video, stream) != stream_hash(preview, stream):
                raise ValueError('Subtitle mux altered picture or mixed audio.')
        if cover:
            ass_path = out / 'dialogue.vi.ass'
            ass_path.write_text(ass, encoding='utf-8')
            # Escape Windows drive colons for the FFmpeg filter parser.
            escaped = ass_path.as_posix().replace(':', r'\:').replace("'", r"'\''")
            burned = out / 'preview.vi.dark.mp4'
            f.ffmpeg('-copyts', '-i', preview, '-vf', f"ass=filename='{escaped}'",
                     '-map', '0:v:0', '-map', '0:a:0', '-c:v', 'libx264', '-preset', 'fast',
                     '-crf', '18', '-pix_fmt', 'yuv420p', '-fps_mode', 'passthrough',
                     '-enc_time_base:v', 'demux',
                     '-c:a', 'copy', '-movflags', '+faststart', burned)
            result = f.probe(burned)
            bv = next(s for s in result['streams'] if s['codec_type'] == 'video')
            if (int(bv['nb_frames']) != source['frames'] or bv['avg_frame_rate'] != source['fps']
                    or bv['width'] != source['width'] or bv['height'] != source['height']
                    or abs(float(bv.get('start_time', 0)) - source['video_start']) > .001
                    or abs(float(result['format']['duration']) - source['duration']) > .05
                    or stream_hash(burned, '0:a:0') != stream_hash(preview, '0:a:0')):
                raise ValueError('Burned preview failed picture-timing or unchanged-audio validation.')
        f.atomic_json(out / 'subtitles.json', {
            'type': 'filmdub-subtitles-v1', 'render': args.render,
            'script': manifest['script'], 'preview_sha256': f.file_hash(preview),
            'timing': 'fitted_audio_start', 'end_policy': end_policy, 'cues': cues,
            'chinese_removed': False, 'dark_preview': bool(cover), 'cover_config': cover,
            'note': 'Caption starts follow fitted audio; turn policy holds text until turn end for reading. Audio unchanged. Dark preview covers only configured regions; source labels remain.'})
        os.rename(out, final)
    f.log(f'Subtitles ready: {final}')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--job', required=True)
    p.add_argument('--render', required=True)
    p.add_argument('--name', default='v1')
    p.add_argument('--cover-config', help='Optional source-specific dark rectangle and visibility intervals.')
    p.add_argument('--end-policy', choices=('audio', 'turn'), default='turn',
                   help='Hold text to turn end for reading (default), or end exactly with fitted audio.')
    try:
        export(p.parse_args())
    except (OSError, ValueError, KeyError, StopIteration) as exc:
        p.exit(2, f'Subtitle export failed: {exc}\n')


if __name__ == '__main__':
    main()
