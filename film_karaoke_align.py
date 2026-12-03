"""Align reviewed Vietnamese wording to the final, paced dialogue WAV, on CPU."""
import argparse
import copy
import math
from numbers import Real
from pathlib import Path
import re
import sys
import tempfile
import unicodedata

import filmdub as f

VERSION = 'filmdub-karaoke-alignment-v1'
MODEL = 'medium'
ALIGNMENT_POLICY = 'bounded-no-gap-padding-v2'


def normal(text):
    return ''.join(c for c in unicodedata.normalize('NFC', text).casefold() if c.isalnum())


def tokens(text):
    return [m for m in re.finditer(r'\S+', text) if normal(m.group())]


def request_for(job, render):
    from build_film_voice_project import render_payload
    payload = render_payload(job, render, with_subtitles=True, karaoke=True)
    root, data = f.load_job(job)
    folder = f.inside(root, 'renders/' + f.safe_id(render))
    manifest = f.read_json(folder/'render.json')
    fits = {fit['id']: fit for fit in manifest['fits']}
    spec = {'version': VERSION, 'engine': 'stable-ts-2.19.1/faster-whisper-1.2.1',
            'alignment_policy': ALIGNMENT_POLICY,
            'model': MODEL, 'language': 'vi', 'audio': payload['audio']['dialogue'],
            'render_sha256': f.file_hash(folder/'render.json'), 'source': data['source'],
            'items': [{'id': cue['id'], 'text': cue['text'],
                       'start': fits[cue['id']]['start'], 'end': fits[cue['id']]['end']}
                      for cue in payload['subtitles']]}
    return folder, spec


def validate_words(item, words, allow_low_confidence=False):
    expected = tokens(item['text'])
    if not expected or len(words) != len(expected):
        raise ValueError('Alignment must cover every spoken word; no estimated timestamps are allowed.')
    previous_end = item['start']
    for token, word in zip(expected, words):
        if normal(word['word']) != normal(token.group()):
            raise ValueError('Aligned words differ from reviewed Vietnamese wording.')
        start, end = word['start'], word['end']
        score = word.get('probability')
        label = f"{item['id']} word {token.group()!r}"
        for name, value in (('start', start), ('end', end), ('probability', score)):
            if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
                raise ValueError(f'{label}: {name} must be a finite number; got {value!r}.')
        if not item['start'] <= start < end <= item['end'] + .001:
            raise ValueError(f"{label}: invalid word interval {start:.6f}-{end:.6f}s; "
                             f"speech interval {item['start']:.6f}-{item['end']:.6f}s.")
        if start < previous_end - .001:
            raise ValueError(f'{label}: starts {start:.6f}s before previous word ends {previous_end:.6f}s.')
        minimum = 0 if allow_low_confidence else .1
        if not minimum <= score <= 1:
            raise ValueError(f'{label}: probability {score:.6f} outside accepted {minimum}-1.0; review alignment.')
        previous_end = end


def load_report(folder, spec, review=False):
    signature = f.digest(spec)
    path = folder/'karaoke'/('words-' + signature[:20] + '.json')
    if not path.is_file():
        raise ValueError('Run run_align_karaoke.cmd for this job/render first. No matching word timings found.')
    report = f.read_json(path)
    if report.get('signature') != signature or report.get('type') != VERSION:
        raise ValueError('Karaoke alignment is stale or has an unsupported type. Inspect ' + str(path))
    if not report.get('complete') and not review:
        failed = [entry['id'] for entry in report.get('items', []) if entry.get('status') != 'aligned']
        detail = ', '.join(failed[:6]) or 'run interrupted or only partially completed'
        raise ValueError(f'Karaoke alignment incomplete: {len(failed)} flagged line(s) ({detail}). '
                         f'Inspect {path}; rerun run_align_karaoke.cmd for this job/render after fixing the issue.')
    entries = report['items']
    if len(entries) != len(spec['items']) or [e['id'] for e in entries] != [e['id'] for e in spec['items']]:
        raise ValueError('Karaoke line IDs do not match the render.')
    if review:
        # Derived preview metadata only; never promote the stored report to complete.
        report = copy.deepcopy(report)
        for item, entry in zip(spec['items'], report['items']):
            words = entry.get('words', entry.get('candidate_words', []))
            try:
                validate_words(item, words, allow_low_confidence=True)
            except (ValueError, KeyError, TypeError) as exc:
                entry.update(mode='static', review_issue=str(exc), words=[])
            else:
                low = [w['word'] for w in words if w['probability'] < .1]
                entry.update(mode='karaoke', words=words)
                if low:
                    entry['review_issue'] = 'Low model token probability; listen to timing: ' + ', '.join(low)
        report['review_mode'] = True
    else:
        for item, entry in zip(spec['items'], entries):
            validate_words(item, entry['words'])
    return path, report


def aligned_words(result, item, validate=True):
    if result is None:
        raise ValueError('Aligner returned no result.')
    words = [w for seg in result.to_dict()['segments'] for w in seg.get('words', []) if normal(w['word'])]
    # Stable-ts can return numpy scalar timestamps. Normalize at the adapter
    # boundary without accepting booleans/strings or altering any time value.
    def number(value):
        return float(value) if isinstance(value, Real) and not isinstance(value, bool) else value

    def offset(value):
        value = number(value)
        return float(item['start']) + value if type(value) is float else value

    output = [{'word': w['word'].strip(), 'start': offset(w.get('start')),
               'end': offset(w.get('end')), 'probability': number(w.get('probability'))} for w in words]
    if validate:
        validate_words(item, output)
    return output


def align_caption(model, audio, item):
    # Known fitted WAV boundaries eliminate long-form alignment fallback.
    # Synthetic " ..." gap tokens can consume the first word of short TTS clips.
    return model.align_words(str(audio), [{'start': 0.0, 'end': item['end']-item['start'],
                                          'text': item['text']}], language='vi',
                             regroup=False, vad=False, verbose=None, gap_padding=None)


def worker(request, destination):
    import importlib.metadata
    import stable_whisper
    import torch
    if importlib.metadata.version('stable-ts') != '2.19.1':
        raise ValueError('Use setup.ps1 -Component alignment to install the tested stable-ts version.')
    spec = request['spec']
    if f.file_hash(Path(spec['audio']['path'])) != spec['audio']['sha256']:
        raise ValueError('Rendered WAV changed before alignment.')
    folder = Path(destination).parent
    cache = folder/'cache'
    cache.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(4)
    model = None
    entries = []
    for item in spec['items']:
        if request.get('ids') and item['id'] not in request['ids']:
            continue
        key = f.digest({'signature': f.digest(spec), 'item': item})
        cached = cache/(key + '.json')
        entry = {'id': item['id']}
        try:
            if cached.is_file():
                saved = f.read_json(cached)
                if saved.get('key') != key:
                    raise ValueError('Cache signature mismatch.')
                validate_words(item, saved['words'])
                entry.update(words=saved['words'], status='aligned')
            else:
                if model is None:
                    model = stable_whisper.load_faster_whisper(spec['model'], device='cpu', compute_type='int8',
                        cpu_threads=4, num_workers=1, download_root=str(f.ROOT/'cache/whisper'))
                with tempfile.TemporaryDirectory(dir=folder, prefix='align-') as temp:
                    audio = Path(temp)/'line.wav'
                    f.ffmpeg('-ss', str(item['start']), '-i', spec['audio']['path'],
                             '-t', str(item['end']-item['start']), '-vn', '-ar', '16000', '-ac', '1', audio)
                    result = align_caption(model, audio, item)
                    words = aligned_words(result, item, validate=False)
                entry['candidate_words'] = words
                validate_words(item, words)
                entry.pop('candidate_words')
                f.atomic_json(cached, {'key': key, 'words': words})
                entry.update(words=words, status='aligned')
        except ValueError as exc:
            entry.update(status='needs_review', issue=str(exc))
        entries.append(entry)
        f.log(f"Karaoke {item['id']}: {entry['status']}")
        f.atomic_json(Path(destination), {'type': VERSION, 'signature': f.digest(spec), 'complete': False,
                                         'items': entries})
    complete = len(entries) == len(spec['items']) and all(e['status'] == 'aligned' for e in entries)
    if f.file_hash(Path(spec['audio']['path'])) != spec['audio']['sha256']:
        raise ValueError('Rendered WAV changed during alignment.')
    f.atomic_json(Path(destination), {'type': VERSION, 'signature': f.digest(spec), 'complete': complete,
                                     'engine': spec['engine'], 'model': spec['model'], 'items': entries})


def main():
    if len(sys.argv) == 4 and sys.argv[1] == '--worker':
        worker(f.read_json(sys.argv[2]), sys.argv[3])
        return 0
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--job', required=True)
    p.add_argument('--render', required=True)
    p.add_argument('--ids', nargs='+', help='Optional short test; cannot build a full project from a partial run.')
    args = p.parse_args()
    try:
        folder, spec = request_for(args.job, args.render)
        if args.ids and not set(args.ids) <= {i['id'] for i in spec['items']}:
            raise ValueError('Unknown --ids in this render.')
        try:
            path, _ = load_report(folder, spec)
            f.log(f'Reusing complete alignment: {path}')
            return 0
        except ValueError:
            pass
        python = f.ROOT/'.venvs/alignment/Scripts/python.exe'
        if not python.is_file():
            raise ValueError('Run powershell -ExecutionPolicy Bypass -File .\\setup.ps1 -Component alignment first.')
        out = folder/'karaoke'
        out.mkdir(exist_ok=True)
        signature = f.digest(spec)[:20]
        suffix = ('-sample-' + f.digest(args.ids)[:8]) if args.ids else ''
        destination = out/f'words-{signature}{suffix}.json'
        request = out/f'request-{signature}{suffix}.json'
        f.atomic_json(request, {'spec': spec, 'ids': args.ids})
        f.run([python, '-B', '-u', '-X', 'utf8', Path(__file__), '--worker', request, destination])
        report = f.read_json(destination)
        failures = [e['id'] for e in report['items'] if e['status'] != 'aligned']
        f.log(f'Word timings: {destination}')
        if failures:
            f.log('Needs alignment review: ' + ', '.join(failures))
            return 3
        if args.ids:
            f.log('Sample complete. Run without --ids to align all captions before building.')
        else:
            load_report(folder, spec)
        return 0
    except (OSError, ValueError, KeyError) as exc:
        p.exit(2, f'Karaoke alignment failed: {exc}\n')


if __name__ == '__main__':
    raise SystemExit(main())
