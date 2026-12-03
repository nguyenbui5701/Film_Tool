from fractions import Fraction
from pathlib import Path

import filmdub as f


def ocr_source(root, source):
    """Describe the actual decoded media without changing the source job metadata."""
    proxy = cfr_proxy(root, source)
    if proxy.resolve() == Path(source['path']).resolve():
        return dict(source)
    return {**source, 'path': str(proxy), 'sha256': f.file_hash(proxy)}


def cfr_proxy(root, source):
    """Return an unrotated CFR proxy for source-coordinate OCR, never modify source."""
    stream = next(s for s in f.probe(source['path'])['streams'] if s['codec_type'] == 'video')
    rotated = stream.get('tags', {}).get('rotate') not in (None, '0', 0)
    rotated = rotated or any(s.get('rotation', 0) for s in stream.get('side_data_list', []))
    cfr = Fraction(stream['avg_frame_rate']) == Fraction(stream['r_frame_rate'])
    if not rotated and cfr:
        return Path(source['path'])

    if rotated:
        raise ValueError('Rotated source requires review; no automatic rotation/crop.')

    fps = Fraction(source['fps'])
    cache = Path(root) / 'source-cache'
    cache.mkdir(parents=True, exist_ok=True)
    spec = {'type': 'filmdub-ocr-proxy-v2', 'source_sha256': f.file_hash(Path(source['path'])),
            'fps': str(fps), 'width': source['width'], 'height': source['height']}
    proxy = cache / ('cfr-' + f.digest(spec)[:20] + '.mp4')
    receipt = proxy.with_suffix('.json')
    if proxy.exists() and receipt.exists():
        saved = f.read_json(receipt)
        if saved.get('spec') == spec and saved.get('sha256') == f.file_hash(proxy):
            return proxy

    tmp = proxy.with_suffix('.tmp.mp4')
    tmp.unlink(missing_ok=True)
    f.ffmpeg(
        '-i', source['path'],
        '-map', '0:v:0',
        '-an',
        '-vf', f'setpts=PTS-STARTPTS,fps={fps.numerator}/{fps.denominator},format=yuv420p',
        '-c:v', 'libx264',
        '-preset', 'veryfast',
        '-crf', '18',
        '-fps_mode', 'cfr',
        '-y', str(tmp),
    )
    try:
        info = next(s for s in f.probe(tmp)['streams'] if s['codec_type'] == 'video')
        if ((info['width'], info['height']) != (source['width'], source['height'])
                or Fraction(info['avg_frame_rate']) != fps or Fraction(info['r_frame_rate']) != fps):
            raise ValueError('OCR proxy geometry/FPS mismatch; source was not changed.')
        tmp.replace(proxy)
        f.atomic_json(receipt, {'spec': spec, 'sha256': f.file_hash(proxy)})
    finally:
        tmp.unlink(missing_ok=True)
    return proxy
