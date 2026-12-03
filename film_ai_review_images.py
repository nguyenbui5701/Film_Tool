"""Bounded image evidence for offline review. Uses Pillow and existing FFmpeg."""
from fractions import Fraction
import io
from pathlib import Path
import subprocess

import filmdub as f


def evidence_pages(source, groups, directory, context):
    from PIL import Image, ImageDraw
    fps = float(Fraction(source['fps']))
    report = {r['id']: r for r in context['report']['items']}
    evidence, blocks = [], []
    page_number = 0

    def flush():
        nonlocal page_number
        if not blocks:
            return
        page_number += 1
        page = Image.new('RGB', (max(im.width for _, im in blocks), sum(im.height for _, im in blocks)), 'white')
        y = 0
        name = f'evidence_{page_number:03}.png'
        for entry, im in blocks:
            page.paste(im, (0, y))
            entry.update(file=name, page_rect=[0, y, im.width, im.height])
            y += im.height
        page.save(directory/name)
        digest = f.file_hash(directory/name)
        for entry, _ in blocks:
            entry['sha256'] = digest
            evidence.append(entry)
        blocks.clear()

    for group in groups:
        frames = sorted({frame for row in group for frame in
            (row['first_frame'], (row['first_frame']+row['last_frame'])//2, row['last_frame'])})
        for frame in frames:
            active = [r for r in group if r['first_frame'] <= frame <= r['last_frame']]
            ids = [r['id'] for r in active]
            # Only reuse full-frame previews; a tight OCR crop cannot distinguish adjacent subtitle rows.
            cached = next((s for r in active for s in report[r['id']].get('samples', [])
                           if s.get('frame') == frame and s.get('full_preview')), None)
            seek = source.get('video_start', 0)+frame/fps
            result = subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin',
                '-ss', f'{seek:.9f}', '-i', source['path'], '-frames:v', '1', '-f', 'image2pipe', '-vcodec', 'png', '-'],
                check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            image = Image.open(io.BytesIO(result.stdout)).convert('RGB')
            # Retain native glyph pixels in the subtitle band, plus an uncropped scene thumbnail.
            boxes = [r['bbox'] for r in active]
            top = max(0, int(min(b['y'] for b in boxes))-24)
            bottom = min(image.height, int(max(b['y']+b['height'] for b in boxes))+25)
            band = image.crop((0, top, image.width, bottom))
            if cached:
                with Image.open(f.inside(Path(context['style_dir']), cached['full_preview'])) as old:
                    thumb = old.convert('RGB')
            else:
                thumb = image.copy()
            thumb.thumbnail((640, 360))
            entry = {'id': f'ev_{len(evidence)+len(blocks)+1:05}', 'frame': frame,
                     'seconds': seek, 'ocr_ids': ids, 'band_rect': [0, top, image.width, bottom-top]}
            header_height = max(70, 34+12*((len(ids)+11)//12))
            block = Image.new('RGB', (max(band.width, 900), header_height+thumb.height+band.height), 'white')
            draw = ImageDraw.Draw(block)
            draw.text((10, 8), f"{entry['id']} | frame {frame} | {seek:.3f}s", fill='black')
            # Split long ID lists instead of clipping the evidence identity.
            for i in range(0, len(ids), 12):
                draw.text((10, 26+12*(i//12)), ' '.join(ids[i:i+12]), fill='black')
            block.paste(thumb, (0, header_height))
            block.paste(band, (0, header_height+thumb.height))
            if blocks and (len(blocks) >= 4 or sum(im.height for _, im in blocks)+block.height > 2400):
                flush()
            blocks.append((entry, block))
        flush()
    flush()
    return evidence
