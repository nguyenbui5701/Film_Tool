"""Standalone orchestration. Only stdlib and existing FFmpeg are needed here."""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import html
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent
JOBS = ROOT / 'jobs'
VERSIONS = {'vieneu': '3.8.3', 'zerotts': '0.1.5', 'asr': '1.2.1', 'demucs': '4.0.1'}
DEFAULT_MAX_TEMPO = 1.4


def log(message):
    print('[film-dub] ' + message, flush=True)


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def replace_json_file(source, destination):
    # Windows readers/scanners may briefly deny delete-sharing during replace.
    delays = (.05, .1, .2, .4, .8, 1.0, 1.0)
    for attempt in range(len(delays)+1):
        try:
            os.replace(source, destination)
            return
        except PermissionError as exc:
            if getattr(exc, 'winerror', None) not in (5, 32, 33):
                raise
            if attempt == len(delays):
                log(f'Cannot replace JSON after {attempt+1} attempts: {destination}. '
                    'Check file permissions/read-only state and other programs using it. '
                    'The existing report was not overwritten by this write.')
                raise
            if attempt == 0:
                log(f'JSON temporarily inaccessible; retrying atomic save: {destination}')
            time.sleep(delays[attempt])


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=path.name + '.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write('\n')
        replace_json_file(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False).encode()).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def environment():
    env = dict(os.environ)
    env.update(HF_HOME=str(ROOT / 'cache/huggingface'), TORCH_HOME=str(ROOT / 'cache/torch'),
               XDG_CACHE_HOME=str(ROOT / 'cache'), CUDA_VISIBLE_DEVICES='-1',
               PYTHONUTF8='1', PYTHONIOENCODING='utf-8', PYTHONNOUSERSITE='1',
               OMP_NUM_THREADS='4', MKL_NUM_THREADS='4', HF_HUB_DISABLE_TELEMETRY='1')
    env.pop('PYTHONPATH', None)
    return env


def run(command, capture=False):
    command = [str(x) for x in command]
    if capture:
        return subprocess.check_output(command, env=environment(), encoding='utf-8', errors='replace')
    log('Running: ' + subprocess.list2cmdline(command))
    process = subprocess.Popen(command, env=environment())
    started = time.monotonic()
    try:
        while True:
            try:
                code = process.wait(timeout=15)
                break
            except subprocess.TimeoutExpired:
                log(f'Still running ({time.monotonic() - started:.0f}s). First use may download model weights.')
        if code:
            raise ValueError(f'Worker exited with code {code}; no source-audio fallback was used.')
    except BaseException:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        raise


def ffmpeg(*args):
    run(['ffmpeg', '-hide_banner', '-loglevel', 'warning', '-nostdin', '-y', *args])


def probe(path):
    return json.loads(run(['ffprobe', '-v', 'error', '-show_streams', '-show_format',
                           '-of', 'json', path], capture=True))


def duration(path):
    info = probe(path)
    audio = next(s for s in info['streams'] if s['codec_type'] == 'audio')
    return float(audio.get('duration', info['format']['duration']))


def inside(folder, name):
    folder = Path(folder).resolve()
    path = (folder / name).resolve()
    if not path.is_relative_to(folder) or path == folder:
        raise ValueError(f'Path must remain inside {folder}: {name}')
    return path


def safe_id(value):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}', value):
        raise ValueError('IDs and job names must contain only letters, digits, underscores or hyphens.')
    return value


def load_job(name):
    path = inside(JOBS, safe_id(name))
    data = read_json(path / 'dialogue.json')
    if data.get('type') != 'filmdub-dialogue-v1':
        raise ValueError('Unsupported dialogue file')
    source = Path(data['source']['path'])
    if file_hash(source) != data['source']['sha256']:
        raise ValueError('Source video changed; initialize a new job.')
    validate_dialogue(data)
    return path, data


def validate_dialogue(data):
    end = float(data['source']['duration'])
    if not math.isfinite(end) or end <= 0:
        raise ValueError('Invalid source duration')
    seen = set()
    for row in data['lines']:
        key = safe_id(row['id'])
        start, stop = float(row['start']), float(row['end'])
        if key in seen or not (math.isfinite(start) and math.isfinite(stop) and 0 <= start < stop <= end + .001):
            raise ValueError(f'Duplicate ID or invalid timing: {key}')
        seen.add(key)
        if not isinstance(row.get('spoken_vi', ''), str):
            raise ValueError(f'Invalid spoken_vi: {key}')


def line(data, key):
    return next(r for r in data['lines'] if r['id'] == key)


def script_signature(data):
    return digest({'language': data.get('language'), 'lines': [
        {k: r.get(k) for k in ('id', 'start', 'end', 'speaker', 'original', 'spoken_vi',
                               'direction', 'kind', 'dub')} for r in data['lines']]})


def approved(data):
    if data.get('approved_script') != script_signature(data):
        raise ValueError('Script/language/speakers not approved, or changed. Run approve-script after review.')


def spoken_rows(data):
    return [r for r in data['lines'] if r.get('dub', True)]


def use_single_narrator(data):
    """Assign one reading voice, without claiming to detect source speakers."""
    cast = data.setdefault('cast', {})
    previous = cast.get('narrator', {})
    voice_changed = (previous.get('engine'), previous.get('voice')) != ('vieneu', 'Tr\u00fac Ly')
    if voice_changed:
        cast['narrator'] = {'engine': 'vieneu', 'voice': 'Tr\u00fac Ly',
                            'rights_reviewed': False, 'gain_db': 0}
    changed = []
    for row in spoken_rows(data):
        if row.get('speaker') != 'narrator' or voice_changed:
            changed.append(row['id'])
            row['speaker'] = 'narrator'
            row['chosen_take'] = None
            row.pop('take_approval', None)
            row.pop('take_review_approval', None)
    if changed:
        data['approved_script'] = None
        data['approved_audition'] = None
    data['speaker_mode'] = 'single-narrator'
    return changed


def assign_narrator(args):
    root, data = load_job(args.job)
    backup = root / ('dialogue.before-narrator-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.json')
    atomic_json(backup, data)
    changed = use_single_narrator(data)
    atomic_json(root / 'dialogue.json', data)
    review(root, data)
    log(f'Single narrator / Truc Ly: {len(spoken_rows(data))} lines; {len(changed)} changed. Backup: {backup}')
    log('Export a new translation request if speaker IDs changed. Text, timing and takes still require review.')


def validate_spoken(row):
    text = row.get('spoken_vi', '').strip()
    if not text or re.search(r'[\u3400-\u9fff\uac00-\ud7af]', text):
        raise ValueError(f"{row['id']}: supply reviewed Vietnamese spoken_vi")
    if re.search(r'(?i)\b(?:[a-z]\.){2,}[a-z]\b', text):
        raise ValueError(f"{row['id']}: dotted censor text is not suitable for speech")
    if re.search(r'\[[^\]]+\]', text):
        raise ValueError(f"{row['id']}: keep acting notes in direction; no experimental sound tags in this pilot")
    if not row.get('speaker') or row['speaker'] == 'unassigned':
        raise ValueError(f"{row['id']}: manually assign a speaker")


def worker(engine, action, request, response):
    exe = ROOT / '.venvs' / engine / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if not exe.exists():
        raise ValueError(f'Missing {engine} environment. Run setup.ps1 -Component {engine}')
    run([exe, ROOT / 'worker.py', engine, action, request, response])


def init_job(args):
    source = Path(args.video).expanduser().resolve()
    info = probe(source)
    video = next(s for s in info['streams'] if s['codec_type'] == 'video')
    next(s for s in info['streams'] if s['codec_type'] == 'audio')
    final = inside(JOBS, safe_id(args.job))
    if final.exists():
        raise ValueError('Job already exists; no overwrite allowed.')
    JOBS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=JOBS, prefix='init-') as temp:
        root = Path(temp)
        total = float(info['format']['duration'])
        ffmpeg('-i', source, '-map', '0:a:0', '-vn', '-ar', '48000', '-ac', '2',
               '-af', f'apad,atrim=duration={total}', '-c:a', 'pcm_s24le', root / 'original.wav')
        data = {'type': 'filmdub-dialogue-v1', 'source': {
            'path': str(source), 'sha256': file_hash(source), 'duration': total,
            'width': video['width'], 'height': video['height'], 'fps': video['avg_frame_rate'],
            'frames': int(video.get('nb_frames') or 0), 'video_start': float(video.get('start_time', 0))},
            'language': None, 'approved_script': None, 'lines': [], 'cast': {}, 'background': None}
        atomic_json(root / 'dialogue.json', data)
        atomic_json(root / 'source_probe.json', info)
        # Publish only a fully initialized job; never alter source media.
        os.rename(root, final)
    log(f'Initialized {final}. Next: transcribe --job {args.job}')


def transcribe(args):
    root, data = load_job(args.job)
    if data['lines']:
        raise ValueError('Dialogue already contains lines; use a new job for another ASR pass.')
    req, res = root / 'asr.request.json', root / 'asr.result.json'
    language = getattr(args, 'language', 'auto')
    atomic_json(req, {'audio': str(root / 'original.wav'), 'model': 'medium',
                      'language': None if language == 'auto' else language})
    worker('asr', 'transcribe', req, res)
    result = read_json(res)
    if not result.get('complete'):
        raise ValueError('ASR did not finish; no partial transcript will replace dialogue.json')
    data['language'] = result['language']
    data['language_probability'] = result['language_probability']
    data['language_mode'] = result.get('language_mode', 'auto')
    data['lines'] = [{'id': f'line_{i:03}', 'start': max(0, r['start']),
                      'end': min(data['source']['duration'], r['end']), 'speaker': 'narrator',
                      'original': r['text'], 'spoken_vi': '', 'direction': '',
                      'kind': 'speech', 'dub': True, 'chosen_take': None,
                      'asr_words': r.get('words', []),
                      'asr_quality': {k: r.get(k) for k in ('avg_logprob', 'no_speech_prob', 'compression_ratio')}}
                     for i, r in enumerate(result['segments'], 1)
                     if r['text'].strip() and r['end'] > r['start']]
    use_single_narrator(data)
    validate_dialogue(data)
    data['asr_provenance'] = {'complete': True, 'model': 'medium',
                            'source_sha256': data['source']['sha256'], 'result_sha256': file_hash(res)}
    atomic_json(root / 'dialogue.json', data)
    review(root, data)
    log('ASR is a draft. All speech uses narrator / Truc Ly, NOT detected source speakers. Review text/language/timing.')


def validate_speech_script(data):
    if not data['language'] or not spoken_rows(data):
        raise ValueError('Confirm language and at least one spoken line.')
    for row in spoken_rows(data):
        validate_spoken(row)
        if row.get('kind') not in ('speech', 'narration'):
            raise ValueError('Only audible speech/narration may be dubbed; set dub=false for labels.')


def approve_script(args):
    root, data = load_job(args.job)
    validate_speech_script(data)
    data['approved_script'] = script_signature(data)
    atomic_json(root / 'dialogue.json', data)
    log('Script approved. Any later wording/speaker/timing edit invalidates this approval.')


def approve_audition(args):
    root, data = load_job(args.job)
    validate_speech_script(data)
    data['approved_audition'] = script_signature(data)
    atomic_json(root / 'dialogue.json', data)
    log('Wording/speakers approved for listening samples only. Timing and final render are NOT approved.')


def audition_approved(data):
    signature = script_signature(data)
    if data.get('approved_script') != signature and data.get('approved_audition') != signature:
        raise ValueError('Review wording/speakers, then run approve-audition. Final timing is not required for samples.')


def voices(args):
    root, _ = load_job(args.job)
    req, res = root / f'{args.engine}.voices.request.json', root / f'{args.engine}.voices.json'
    atomic_json(req, {})
    worker(args.engine, 'voices', req, res)
    log(f'Voice catalog: {res}')
    print(json.dumps(read_json(res), ensure_ascii=False, indent=2))


def cast(args):
    root, data = load_job(args.job)
    safe_id(args.speaker)
    data['cast'][args.speaker] = {'engine': args.engine, 'voice': args.voice,
                                  'rights_reviewed': args.rights_reviewed, 'gain_db': args.gain_db}
    atomic_json(root / 'dialogue.json', data)
    log('Cast updated; old takes with different voices will not be accepted.')


def synthesis_spec(row, engine, voice, take):
    return {'engine': engine, 'sdk_version': VERSIONS[engine], 'voice': voice,
            'text': row['spoken_vi'].strip(), 'direction': row.get('direction', ''),
            'speaker': row['speaker'], 'take': take, 'seed': 104729 + take,
            'backend': 'cpu', 'adapter_version': 1}


def records(root):
    path = root / 'takes.json'
    return read_json(path) if path.exists() else {}


def synthesize(root, requests):
    catalog = records(root)
    for engine in ('vieneu', 'zerotts'):
        pending = []
        for row, voice, take, e, region in requests:
            if e != engine:
                continue
            spec = synthesis_spec(row, engine, voice, take)
            key = row['id'] + '-' + digest(spec)[:20]
            path = root / 'takes' / (key + '.wav')
            old = catalog.get(key)
            if old and old['spec'] == spec and path.exists() and file_hash(path) == old['sha256']:
                log(f'Cached {key}')
                continue
            pending.append({'key': key, 'line_id': row['id'], 'spec': spec,
                            'region': region, 'output': str(path)})
        if not pending:
            continue
        root.joinpath('takes').mkdir(exist_ok=True)
        req, res = root / f'{engine}.tts.request.json', root / f'{engine}.tts.result.json'
        atomic_json(req, {'items': pending})
        # Workers checkpoint their receipts after each successfully saved WAV.
        try:
            worker(engine, 'synthesize', req, res)
        finally:
            if res.exists():
                allowed = {p['key']: p for p in pending}
                for receipt in read_json(res).get('items', []):
                    item = allowed.get(receipt['key'])
                    if item is None or receipt.get('spec') != item['spec']:
                        continue
                    path = Path(item['output'])
                    if path.exists():
                        catalog[item['key']] = {**receipt, 'path': str(path.relative_to(root)),
                                                'sha256': file_hash(path), 'duration': duration(path)}
                atomic_json(root / 'takes.json', catalog)
    review(root, read_json(root / 'dialogue.json'))


def audition_voices(args, root):
    explicit = [getattr(args, engine + '_' + region, None)
                for engine in ('vieneu', 'zerotts') for region in ('north', 'south')]
    if getattr(args, 'voice_set', None):
        if any(explicit):
            raise ValueError('Use --voice-set OR the four legacy region flags, not both.')
        config = read_json(args.voice_set)
        if not isinstance(config, dict) or config.get('type') != 'filmdub-audition-voices-v1':
            raise ValueError('Unsupported audition voice-set schema')
        voices = config.get('voices')
        if not isinstance(voices, list) or len(voices) != 4:
            raise ValueError('Audition voice set must contain exactly four presets.')
    else:
        if not all(explicit):
            raise ValueError('Supply --voice-set or all four North/South preset flags.')
        voices = [{'engine': engine, 'voice': getattr(args, engine + '_' + region), 'region': region}
                  for engine in ('vieneu', 'zerotts') for region in ('north', 'south')]
    seen = set()
    for v in voices:
        if not isinstance(v, dict) or v.get('engine') not in ('vieneu', 'zerotts'):
            raise ValueError('Unsupported audition engine')
        if not isinstance(v.get('voice'), str) or not v['voice'].strip():
            raise ValueError('Preset voice ID must be a non-empty string')
        if v.get('region') not in ('north', 'south', 'unknown'):
            raise ValueError('Voice region must be north, south or unknown; do not infer it from a name.')
        key = (v['engine'], v['voice'])
        if key in seen:
            raise ValueError('Use distinct presets for each engine.')
        seen.add(key)
        catalog_path = root / (v['engine'] + '.voices.json')
        if catalog_path.exists():
            known = {x['id'] for x in read_json(catalog_path).get('voices', [])}
            if v['voice'] not in known:
                raise ValueError(f"Preset absent from cached catalog: {v['engine']}/{v['voice']}")
    for engine in ('vieneu', 'zerotts'):
        if sum(v['engine'] == engine for v in voices) != 2:
            raise ValueError('Choose exactly two presets per engine.')
    return voices


def audition(args):
    root, data = load_job(args.job)
    audition_approved(data)
    if len(set(args.ids)) != 2:
        raise ValueError('Select exactly two different representative line IDs.')
    voices = audition_voices(args, root)
    requests = []
    for key in args.ids:
        row = line(data, key)
        if not row.get('dub', True):
            raise ValueError('Cannot audition a non-spoken label.')
        for v in voices:
            requests.append((row, v['voice'], 1, v['engine'], v['region']))
    synthesize(root, requests)


def sample_voice(args):
    root, data = load_job(args.job)
    audition_approved(data)
    if not 1 <= len(args.ids) <= 4 or len(set(args.ids)) != len(args.ids):
        raise ValueError('Choose one to four distinct sample line IDs.')
    if not args.voice.strip():
        raise ValueError('Supply a preset voice ID.')
    requests = []
    for key in args.ids:
        row = line(data, key)
        if not row.get('dub', True):
            raise ValueError('Cannot audition a non-spoken label.')
        requests.append((row, args.voice, 1, args.engine, 'unknown'))
    synthesize(root, requests)
    log('Samples ready in listen.html. Cast and selected takes are unchanged.')


def generate(args):
    max_tempo = validate_max_tempo(getattr(args, 'max_tempo', DEFAULT_MAX_TEMPO))
    root, data = load_job(args.job)
    if getattr(args, 'for_review', False):
        if data.get('ai_review'):
            # Generating isolated samples is not approval to mix an AI-edited script.
            validate_speech_script(data)
        else:
            audition_approved(data)
    else:
        approved(data)
    requests = []
    for row in spoken_rows(data):
        c = data['cast'].get(row['speaker'])
        if not c:
            raise ValueError(f"Choose a cast voice for {row['speaker']} first")
        requests.append((row, c['voice'], 1, c['engine'], 'cast'))
    synthesize(root, requests)
    select_first_takes(root, data)
    timing_report(root, data, max_tempo=max_tempo)


def checked_take(root, data, row, key):
    record = records(root).get(key)
    c = data['cast'].get(row['speaker'], {})
    if not record or record['line_id'] != row['id']:
        raise ValueError(f"{row['id']}: select a generated take for this line")
    spec = synthesis_spec(row, c.get('engine', 'vieneu'), c.get('voice', ''), record['spec']['take'])
    if record['spec'] != spec:
        raise ValueError(f"{row['id']}: take is stale or differs from locked cast; regenerate")
    path = inside(root, record['path'])
    if not path.exists() or file_hash(path) != record['sha256']:
        raise ValueError('Selected take file is missing or changed')
    return record, path


def select_first_takes(root, data):
    # Validate the entire batch before publishing any automatic selections.
    selections = []
    for row in spoken_rows(data):
        c = data['cast'].get(row['speaker'], {})
        spec = synthesis_spec(row, c.get('engine', 'vieneu'), c.get('voice', ''), 1)
        key = row['id'] + '-' + digest(spec)[:20]
        checked_take(root, data, row, key)
        selections.append((row, key))
    for row, key in selections:
        row['chosen_take'] = key
        row.pop('take_approval', None)
        row.pop('take_review_approval', None)
        row['take_auto_selection'] = {'script': script_signature(data), 'take': key}
    atomic_json(root / 'dialogue.json', data)
    review(root, data)
    log(f'Automatically selected take 1 for {len(selections)} lines, for trial mixing only. Listen before export.')


def choose_first(args):
    root, data = load_job(args.job)
    audition_approved(data)
    select_first_takes(root, data)


def choose(args):
    root, data = load_job(args.job)
    for_review = getattr(args, 'for_review', False)
    (audition_approved if for_review else approved)(data)
    row = line(data, args.line)
    checked_take(root, data, row, args.take)
    row['chosen_take'] = args.take
    row.pop('take_auto_selection', None)
    if for_review:
        row.pop('take_approval', None)
        row['take_review_approval'] = {'script': script_signature(data), 'take': args.take}
    else:
        row['take_approval'] = script_signature(data)
    atomic_json(root / 'dialogue.json', data)
    review(root, data)
    log('Take selected for listening review only.' if for_review else
        'Take selected after listening; timing changes require reapproval.')


def separate(args):
    root, data = load_job(args.job)
    if data.get('background'):
        log('Background already prepared. Use approve-background after listening.')
        return
    req, res = root / 'demucs.request.json', root / 'demucs.result.json'
    atomic_json(req, {'audio': str(root / 'original.wav'), 'output': str(root / 'stems')})
    worker('demucs', 'separate', req, res)
    path = Path(read_json(res)['background']).resolve()
    relative = str(path.relative_to(root.resolve()))
    data['background'] = {'path': relative, 'sha256': file_hash(path), 'approved': False}
    atomic_json(root / 'dialogue.json', data)
    review(root, data)
    log('Listen to no_vocals.wav: check residual speech, water, footsteps and ambience before approval.')


def approve_background(args):
    root, data = load_job(args.job)
    if not (args.no_source_speech and args.effects_ok and args.rights_reviewed):
        raise ValueError('Approval requires --no-source-speech --effects-ok --rights-reviewed after listening.')
    if args.file:
        source = Path(args.file).resolve()
        target = root / ('background-' + file_hash(source)[:20] + '.wav')
        if not target.exists():
            ffmpeg('-i', source, '-ar', '48000', '-ac', '2', '-c:a', 'pcm_s24le', target)
        data['background'] = {'path': target.name}
    bg = data.get('background')
    if not bg:
        raise ValueError('No background prepared')
    path = inside(root, bg['path'])
    if abs(duration(path) - data['source']['duration']) > .1:
        raise ValueError('Background must be aligned at t=0 and cover the whole source duration (+/-100 ms).')
    bg.update(sha256=file_hash(path), approved=True, no_source_speech=True,
              effects_ok=True, rights_reviewed=True)
    atomic_json(root / 'dialogue.json', data)


def review_background(args):
    root, data = load_job(args.job)
    if not (args.no_source_speech and args.effects_ok):
        raise ValueError('Listen first, then supply --no-source-speech --effects-ok for a trial mix.')
    bg = data.get('background') or {}
    if not bg.get('path'):
        raise ValueError('Separate the background first.')
    path = inside(root, bg['path'])
    if abs(duration(path) - data['source']['duration']) > .1:
        raise ValueError('Background must cover the full source timeline (+/-100 ms).')
    sha = file_hash(path)
    # Listening feedback never attests publication rights or final acceptance.
    bg.update(sha256=sha, approved=False, no_source_speech=True, effects_ok=True,
              listening_review={'status': 'user_feedback_received', 'sha256': sha,
                                'comment': 'User confirmed listening via review-background CLI.'})
    data['background'] = bg
    atomic_json(root / 'dialogue.json', data)
    log('Background listening recorded for trial mixes; publication rights are unchanged.')


def validate_max_tempo(value):
    if not math.isfinite(value) or not 1 <= value <= 7.7:
        raise ValueError('max-tempo must be a finite value between 1.0 and 7.7; high speeds require listening review.')
    return value


def pacing_ceiling(profile, value, legacy_default=DEFAULT_MAX_TEMPO):
    if profile not in ('legacy', 'clear'):
        raise ValueError('Unknown pacing profile.')
    ceiling = validate_max_tempo(value if value is not None else (1.6 if profile == 'clear' else legacy_default))
    log(f'Pacing profile: {profile}; effective --max-tempo {ceiling:g}x')
    return ceiling


def fit_ratio(actual, slot, mode='natural', max_tempo=DEFAULT_MAX_TEMPO):
    validate_max_tempo(max_tempo)
    if not math.isfinite(actual) or not math.isfinite(slot) or actual <= 0 or slot <= 0:
        raise ValueError('Invalid audio duration')
    if mode not in ('natural', 'fill'):
        raise ValueError('Timing mode must be natural or fill')
    # Frame-derived slots can differ from WAV duration by floating-point noise.
    # A difference within one output sample must not trigger atempo.
    ratio = (1.0 if actual <= slot + 1/48000 else actual / slot) if mode == 'natural' else actual / slot
    if not .90 - 1e-6 <= ratio <= max_tempo + 1e-6:
        raise ValueError(f'Take duration {actual:.3f}s vs slot {slot:.3f}s needs {ratio:.3f}x; '
                         f'outside 0.90-{max_tempo:.3f}. Rewrite/regenerate or review the turn timing.')
    return min(ratio, max_tempo)


def fit_audio(path, output, slot, gain, mode, max_tempo=DEFAULT_MAX_TEMPO, min_tempo=None):
    actual = duration(path)
    ratio = fit_ratio(actual, slot, mode, max_tempo)
    if min_tempo is not None:
        if not math.isfinite(min_tempo) or not 1 <= min_tempo <= max_tempo:
            raise ValueError('Pacing tempo exceeds the total render ceiling or is invalid.')
        ratio = max(ratio, min_tempo)
    requested_ratio = ratio
    # atempo has finite-window rounding. Measure the result, and only retry
    # within the configured limit; never trim speech to make a slot fit.
    for attempt in range(6):
        filters = [] if ratio == 1 else [f'atempo={ratio:.9f}']
        filters.extend([f'volume={gain}dB', 'alimiter=limit=0.891251:level=false:latency=true'])
        ffmpeg('-i', path, '-af', ','.join(filters), '-ar', '48000', '-ac', '2',
               '-c:a', 'pcm_s24le', output)
        fitted = duration(output)
        expected = actual / ratio
        if abs(fitted - expected) > .1:
            raise ValueError('Fitted audio differs from expected duration by over 100 ms; review take.')
        if fitted <= slot + 1/48000:
            return {'tempo': ratio, 'duration': fitted, 'source_duration': actual,
                    'requested_tempo': requested_ratio, 'max_tempo': max_tempo,
                    'needs_listening_review': ratio > 1.10,
                    'gap_after': max(0, slot - fitted), 'timing_mode': mode}
        revised = ratio * fitted / max(slot - .002, 1/48000)
        if attempt == 5 or ratio >= max_tempo - 1e-9:
            raise ValueError(f'Fitted WAV would overrun its slot ({fitted:.6f}s > {slot:.6f}s '
                             f'at {ratio:.6f}x, ceiling {max_tempo:.6f}x); '
                             'regenerate/review timing. No words were cut.')
        # The proportional correction can overshoot the ceiling even when
        # encoding at the ceiling itself would fit. Measure it before failing.
        ratio = min(revised, max_tempo)
    raise AssertionError('Unreachable fit loop')


def timing_report(root, data, max_tempo=DEFAULT_MAX_TEMPO):
    validate_max_tempo(max_tempo)
    from film_caption_fragments import write_warnings
    fragments = write_warnings(root, data)
    catalog = records(root)
    report = {'type': 'filmdub-timing-review-v1', 'script': script_signature(data),
              'timing_mode': 'natural', 'timing_window': 'following-gap',
              'max_tempo': max_tempo, 'approved': False, 'lines': [],
              'possible_caption_fragments': fragments}
    rows = sorted(spoken_rows(data), key=lambda r: (r['start'], r['end']))
    for index, row in enumerate(rows):
        c = data['cast'].get(row['speaker'], {})
        slot = row['end'] - row['start']
        entry = {'id': row['id'], 'start': row['start'], 'end': row['end'],
                 'slot_seconds': slot, 'text': row['spoken_vi'], 'takes': []}
        for key, item in catalog.items():
            spec = item['spec']
            if item['line_id'] != row['id'] or spec['engine'] != c.get('engine') or spec['voice'] != c.get('voice'):
                continue
            take = {'key': key, 'take': spec['take'], 'selected': key == row.get('chosen_take')}
            try:
                _, path = checked_take(root, data, row, key)
                actual = duration(path)
                take['duration'] = actual
                try:
                    next_start = rows[index+1]['start'] if index+1 < len(rows) else data['source']['duration']
                    window_end = fitting_window_end(row, actual, next_start)
                    available = window_end - row['start']
                    take.update(fitting_window_end=window_end, available_seconds=available,
                                required_speed=max(1.0, actual/available))
                    ratio = fit_ratio(actual, available, max_tempo=max_tempo)
                    take.update(status='fits_naturally' if ratio == 1 else 'needs_speedup',
                                estimated_tempo=ratio, estimated_gap=max(0, available - actual/ratio),
                                fitting_window_end=window_end, needs_listening_review=ratio > 1.10)
                except ValueError as exc:
                    take.update(status='needs_rewrite_or_timing_review', issue=str(exc))
            except (ValueError, OSError, subprocess.CalledProcessError) as exc:
                take.update(status='stale_or_missing', issue=str(exc))
            entry['takes'].append(take)
        entry['takes'].sort(key=lambda t: (t['take'], t['key']))
        report['lines'].append(entry)
        log(f"{row['id']}: " + (', '.join(f"take {t['take']}={t['status']}" for t in entry['takes']) or 'not generated'))
    path = root / 'timing-review.json'
    atomic_json(path, report)
    selected = [take for entry in report['lines'] for take in entry['takes'] if take['selected']]
    failures = [entry['id'] for entry in report['lines'] if any(
        take['selected'] and take['status'] in ('needs_rewrite_or_timing_review', 'stale_or_missing')
        for take in entry['takes']) or not any(take['selected'] for take in entry['takes'])]
    log(f'Timing ceiling: {max_tempo:.3f}x; selected takes checked: {len(selected)}; '
        f'selected missing/failed: {len(failures)}'+(' ('+', '.join(failures)+')' if failures else ''))
    log(f'Timing estimates (not listening approval): {path}')
    return report


def review_timing(args):
    root, data = load_job(args.job)
    timing_report(root, data, max_tempo=args.max_tempo)


def fitting_window_end(row, actual, next_start, policy='following-gap'):
    if policy not in ('strict', 'following-gap'):
        raise ValueError('Unknown timing window policy')
    if policy == 'strict' or actual <= row['end'] - row['start']:
        return row['end']
    # Borrow only the needed trailing silence, with a small resampling margin.
    # Never shift the onset or cross the next spoken turn/video end.
    return min(next_start, max(row['end'], row['start'] + actual + .02))


def take_timing_issue(row, actual, next_start, mode='natural', window_end=None,
                      max_tempo=DEFAULT_MAX_TEMPO):
    validate_max_tempo(max_tempo)
    window_end = row['end'] if window_end is None else window_end
    slot = window_end - row['start']
    try:
        fit_ratio(actual, slot, mode, max_tempo)
        return None
    except ValueError as exc:
        remaining = max(0, next_start - row['start'])
        return {'id': row['id'], 'source_text': row['original'],
                'spoken_vi': row['spoken_vi'], 'start': row['start'], 'end': row['end'],
                'take': row.get('chosen_take'), 'slot_seconds': slot,
                'original_slot_seconds': row['end'] - row['start'], 'fitting_window_end': window_end,
                'take_seconds': actual, 'required_speed': actual / slot,
                'next_turn_start_or_video_end': next_start,
                'gap_after_seconds': max(0, next_start - row['end']),
                'max_tempo': max_tempo,
                'could_fit_before_next_turn_at_max_tempo': actual <= remaining * max_tempo + 1/48000,
                'issue': str(exc)}


def write_render_timing_report(root, data, mode, issues, window_policy='strict', extensions=None,
                              max_tempo=DEFAULT_MAX_TEMPO, planned_takes=None):
    from film_caption_fragments import write_warnings
    fragments = write_warnings(root, data)
    path = root / 'render-timing-issues.json'
    atomic_json(path, {'type': 'filmdub-render-timing-issues-v1',
                      'script': script_signature(data), 'timing_mode': mode,
                      'timing_window': window_policy, 'proposed_gap_extensions': extensions or [],
                      'max_tempo': max_tempo, 'planned_takes': planned_takes or [],
                      'total_lines': len(spoken_rows(data)), 'issue_count': len(issues),
                      'note': 'Diagnostics only. Gap availability is not scene/timing approval; no dialogue or audio was changed.',
                      'issues': issues, 'possible_caption_fragments': fragments})
    if issues:
        summary = '; '.join(f"{item['id']} ({item['take_seconds']:.3f}s / {item['slot_seconds']:.3f}s)"
                            for item in issues[:6])
        raise ValueError(f'{len(issues)} selected takes exceed their timing window: {summary}. '
                         f'Full report: {path}. Review wording/ASR timing; no speech was cut or moved.')


def assemble_dialogue(clips, target, total):
    """Mix bounded groups on a sample clock, then concatenate lossless PCM."""
    target = Path(target)
    rate = 48000
    total_samples = round(total * rate)
    starts = [round(start * rate) for _, start in clips]
    if (not starts or total_samples <= 0 or starts[0] < 0
            or starts[-1] >= total_samples
            or any(b <= a for a, b in zip(starts, starts[1:]))):
        raise ValueError('Dialogue assembly requires ordered, distinct onsets within the video')
    # Bound input handles and command length, including for long Windows paths.
    batch_size = 16
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='dialogue-mix-') as temp:
        folder = Path(temp)
        parts = []
        for offset in range(0, len(clips), batch_size):
            stop = min(offset + batch_size, len(clips))
            begin = starts[offset] if offset else 0
            end = starts[stop] if stop < len(clips) else total_samples
            command, filters, streams = [], [], []
            for i, (path, _) in enumerate(clips[offset:stop]):
                command.extend(['-i', str(path)])
                delay = starts[offset + i] - begin
                filters.append(f'[{i}:a]adelay={delay}S:all=1[a{i}]')
                streams.append(f'[a{i}]')
            filters.append(''.join(streams) + f'amix=inputs={len(streams)}:normalize=0,'
                           f'apad,atrim=end_sample={end-begin}[out]')
            part = folder / f'part-{len(parts):05d}.wav'
            log(f'Assembling dialogue {offset+1}-{stop}/{len(clips)}')
            ffmpeg(*command, '-filter_complex', ';'.join(filters), '-map', '[out]',
                   '-ar', str(rate), '-ac', '2', '-c:a', 'pcm_s24le', part)
            parts.append(part)
        # Only generated ASCII basenames appear in the manifest; the directory
        # itself may contain Unicode, spaces, or apostrophes.
        manifest = folder / 'parts.ffconcat'
        manifest.write_text('ffconcat version 1.0\n' + ''.join(
            f"file '{part.name}'\n" for part in parts), encoding='ascii')
        ffmpeg('-f', 'concat', '-safe', '1', '-i', manifest,
               '-map', '0:a:0', '-c:a', 'copy', target)
        if abs(duration(target) - total_samples / rate) > 1 / rate:
            raise ValueError('Dialogue assembly duration differs from video; render not published')


def render(args):
    profile = getattr(args, 'pacing_profile', 'legacy')
    max_tempo = pacing_ceiling(profile, getattr(args, 'max_tempo', None))
    root, data = load_job(args.job)
    from film_ai_review_gate import require_final
    require_final(data, root)
    for_review = getattr(args, 'for_review', False)
    (audition_approved if for_review else approved)(data)
    bg = data.get('background') or {}
    final_background = all(bg.get(k) for k in ('approved', 'no_source_speech', 'effects_ok', 'rights_reviewed'))
    feedback = bg.get('listening_review') or {}
    reviewed_background = (bg.get('no_source_speech') and bg.get('sha256')
                           and feedback.get('status') == 'user_feedback_received'
                           and feedback.get('sha256') == bg['sha256'])
    if not final_background and not (for_review and reviewed_background):
        raise ValueError('Background has not passed listening/rights review.')
    bg_path = inside(root, bg['path'])
    if file_hash(bg_path) != bg['sha256']:
        raise ValueError('Background changed; approve it again.')
    if abs(duration(bg_path) - data['source']['duration']) > .1:
        raise ValueError('Background does not cover the source duration (+/-100 ms).')
    selected = []
    timing_issues = []
    extensions = []
    planned_takes = []
    mode = getattr(args, 'timing_mode', 'natural')
    window_policy = getattr(args, 'timing_window', 'following-gap')
    if mode == 'fill' and window_policy != 'strict':
        raise ValueError('Use --timing-window strict with --timing-mode fill; following-gap is for natural speech.')
    rows = sorted(spoken_rows(data), key=lambda r: (r['start'], r['end']))
    pacing = {}
    pacing_name = getattr(args, 'pacing', None)
    if profile == 'clear' and (not pacing_name or window_policy != 'following-gap'):
        raise ValueError('Clear profile requires --pacing and --timing-window following-gap.')
    if pacing_name:
        if mode != 'natural':
            raise ValueError('Pacing requires natural timing mode.')
        from film_pacing import load_plan
        pacing = load_plan(root, data, pacing_name, max_tempo, profile=profile, window_policy=window_policy)
    for i, row in enumerate(rows):
        if i and row['start'] < rows[i-1]['end'] - .001:
            raise ValueError('Overlapping dialogue needs manual timing review in this pilot.')
        c = data['cast'].get(row['speaker'], {})
        if not for_review and not c.get('rights_reviewed'):
            raise ValueError(f"Confirm voice rights with cast --rights-reviewed for {row['speaker']}")
        review_selection = {'script': script_signature(data), 'take': row.get('chosen_take')}
        if ((for_review and row.get('take_review_approval') != review_selection
                and row.get('take_auto_selection') != review_selection)
                or (not for_review and row.get('take_approval') != script_signature(data))):
            raise ValueError(f"Listen and choose a take for {row['id']} after the latest script review")
        record, path = checked_take(root, data, row, row.get('chosen_take'))
        next_start = rows[i+1]['start'] if i+1 < len(rows) else data['source']['duration']
        actual = duration(path)
        minimum = pacing.get(row['id'], 1.0) if profile == 'legacy' else 1.0
        window_end = fitting_window_end(row, actual/minimum, next_start, window_policy)
        issue = take_timing_issue(row, actual, next_start, mode, window_end, max_tempo)
        if issue:
            timing_issues.append(issue)
        else:
            ratio = max(minimum, fit_ratio(actual, window_end-row['start'], mode, max_tempo))
            planned_takes.append({'id': row['id'], 'take': row['chosen_take'],
                                  'start': row['start'], 'window_end': window_end,
                                  'source_duration': actual, 'estimated_tempo': ratio,
                                  'needs_listening_review': ratio > 1.10})
            if window_end > row['end'] + 1/48000:
                extensions.append({'id': row['id'], 'original_end': row['end'], 'window_end': window_end,
                                   'take_seconds': actual})
        gain = float(c.get('gain_db', 0))
        if not math.isfinite(gain) or not -24 <= gain <= 12:
            raise ValueError('Cast gain must be between -24 and 12 dB')
        selected.append((row, path, mode, gain, window_end))
    if not selected:
        raise ValueError('No approved speech')
    write_render_timing_report(root, data, mode, timing_issues, window_policy, extensions,
                              max_tempo, planned_takes)
    final = inside(root, 'renders/' + safe_id(args.name))
    if final.exists():
        raise ValueError('Render exists; choose a new --name')
    final.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=final.parent, prefix='render-') as temp:
        out = Path(temp)
        total = data['source']['duration']
        clips, fit = [], []
        for i, (row, path, mode, gain, window_end) in enumerate(selected):
            fitted = out / f"{row['id']}.wav"
            try:
                pace_args = {'min_tempo': pacing[row['id']]} if row['id'] in pacing and profile == 'legacy' else {}
                fitted_info = fit_audio(path, fitted, window_end - row['start'], gain, mode, max_tempo, **pace_args)
            except ValueError as exc:
                raise ValueError(f"{row['id']}: {exc}") from exc
            fitted_duration = fitted_info['duration']
            if i + 1 < len(selected) and row['start'] + fitted_duration > selected[i+1][0]['start'] + 1/48000:
                raise ValueError(f"{row['id']}: fitted WAV overlaps next turn; review take/timing")
            if row['start'] + fitted_duration > total + 1/48000:
                raise ValueError('Final speech extends beyond video; no truncation performed')
            clips.append((fitted, row['start']))
            fit.append({'id': row['id'], 'take': row['chosen_take'], **fitted_info,
                        'start': row['start'], 'end': row['start'] + fitted_duration,
                        'slot_end': window_end, 'original_slot_end': row['end'],
                        'timing_window': window_policy, 'gain_db': gain})
        assemble_dialogue(clips, out / 'dialogue.vi.wav', total)
        if not math.isfinite(args.background_gain_db) or not -40 <= args.background_gain_db <= 6:
            raise ValueError('Background gain outside -40..6 dB')
        mixfilter = (f'[0:a]volume={args.background_gain_db}dB[bg];'
                     '[bg][1:a]amix=inputs=2:normalize=0,'
                     'alimiter=limit=0.891251:level=false:latency=true,'
                     f'apad,atrim=duration={total}[mix]')
        ffmpeg('-i', bg_path, '-i', out / 'dialogue.vi.wav', '-filter_complex', mixfilter,
               '-map', '[mix]', '-ar', '48000', '-ac', '2', '-c:a', 'pcm_s24le', out / 'mix.vi.wav')
        ffmpeg('-copyts', '-i', data['source']['path'], '-i', out / 'mix.vi.wav',
               '-map', '0:v:0', '-map', '1:a:0', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k',
               '-metadata:s:a:0', 'language=vie', '-movflags', '+faststart', out / 'preview.vi.mp4')
        info = probe(out / 'preview.vi.mp4')
        v = next(s for s in info['streams'] if s['codec_type'] == 'video')
        source = data['source']
        if (v['width'] != source['width'] or v['height'] != source['height']
                or v['avg_frame_rate'] != source['fps']
                or int(v.get('nb_frames') or 0) != source['frames']
                or abs(float(info['format']['duration']) - total) > .05
                or abs(float(v.get('start_time', 0)) - source['video_start']) > .001):
            raise ValueError('Mux verification failed; render not published')
        atomic_json(out / 'render.json', {'purpose': 'listening_review' if for_review else 'approved_inputs_mix',
                    'review_only': for_review, 'script': script_signature(data), 'source': source,
                    'max_tempo': max_tempo, 'timing_window': window_policy, 'pacing_profile': profile,
                    'pacing': ({'name': pacing_name, 'minimum_tempos_from_original': pacing} if profile == 'legacy' else
                               {'name': pacing_name, 'profile': profile, 'planned_tempos': pacing,
                                'plan_sha256': file_hash(root/'pacing'/pacing_name/'pacing.json')}) if pacing_name else None,
                    'fits': fit, 'background': bg, 'background_gain_db': args.background_gain_db,
                    'cast': data['cast'], 'output_probe': info, 'mix_sha256': file_hash(out / 'mix.vi.wav')})
        os.rename(out, final)
    log(f'Render ready for listening, not automatically accepted: {final}')


def review(root, data, cast_only=False):
    entries = records(root)
    chunks = ['<!doctype html><meta charset="utf-8"><title>FilmDubLab listening review</title>',
              '<style>body{font:16px system-ui;max-width:1000px;margin:32px auto;padding:0 16px}'
              'section{border-top:1px solid #ccc;padding:16px 0}audio{width:100%}'
              'code{overflow-wrap:anywhere}h2{font-size:20px}</style>', '<h1>FilmDubLab</h1>']
    chunks.append('<h2>Original audio</h2><audio controls preload="none" src="original.wav"></audio>')
    bg = data.get('background')
    if bg:
        chunks.append('<h2>Background</h2><audio controls src="' + quote(bg['path'].replace('\\', '/')) + '"></audio>')
    for row in data['lines']:
        if cast_only and not row.get('dub', True):
            continue
        chunks.append('<section><h2>' + html.escape(f"{row['id']} | {row['start']:.3f}-{row['end']:.3f}s | {row['speaker']}") + '</h2>')
        chunks.append('<p>' + html.escape(row['original']) + '</p><p>' + html.escape(row['spoken_vi']) + '</p>')
        chunks.append('<audio controls preload="none" src="original.wav#t=' +
                      f"{row['start']},{row['end']}" + '"></audio>')
        c = data['cast'].get(row['speaker'], {})
        for key, item in sorted(entries.items(), key=lambda kv: (kv[1]['spec']['take'], kv[0])):
            if item['line_id'] != row['id']:
                continue
            s = item['spec']
            if cast_only and (s['engine'] != c.get('engine') or s['voice'] != c.get('voice')):
                continue
            stale = s['text'] != row['spoken_vi'].strip() or s['direction'] != row.get('direction', '') or s['speaker'] != row['speaker']
            title = f"{s['engine']} | {s['voice']} | {item.get('region')} | take {s['take']} | {item['duration']:.2f}s"
            chunks.append('<p>' + html.escape(title + (' | STALE' if stale else '')) + '</p><code>' + html.escape(key) + '</code>')
            chunks.append('<audio controls preload="none" src="' + quote(item['path'].replace('\\', '/')) + '"></audio>')
        chunks.append('</section>')
    path = root / ('listen.cast.html' if cast_only else 'listen.html')
    path.write_text('\n'.join(chunks), encoding='utf-8')
    log(f'Listening sheet: {path}')
    if not cast_only:
        review(root, data, cast_only=True)


class FilmArgumentParser(argparse.ArgumentParser):
    def parse_args(self, args=None, namespace=None):
        result = super().parse_args(args, namespace)
        # Resolve after both flags are parsed, independent of their order.
        if getattr(result, 'command', None) == 'render' and result.max_tempo is None:
            result.max_tempo = 1.6 if result.pacing_profile == 'clear' else DEFAULT_MAX_TEMPO
        return result


def parser():
    p = FilmArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    for name, fn in [('init', init_job), ('transcribe', transcribe), ('approve-script', approve_script),
                     ('assign-narrator', assign_narrator),
                     ('approve-audition', approve_audition),
                     ('voices', voices), ('cast', cast), ('audition', audition),
                     ('sample-voice', sample_voice), ('generate', generate),
                     ('choose', choose), ('separate', separate), ('approve-background', approve_background),
                     ('choose-first', choose_first),
                     ('review-background', review_background),
                     ('timing', review_timing),
                     ('render', render), ('review', lambda a: review(*load_job(a.job)))]:
        q = sub.add_parser(name)
        q.add_argument('--job', required=True)
        q.set_defaults(fn=fn)
        if name == 'init':
            q.add_argument('video')
        if name == 'transcribe':
            q.add_argument('--language', choices=('auto', 'ko', 'zh'), default='auto',
                           help='Known source language; auto is unchanged. Use auto for uncertain clips.')
        if name in ('voices', 'cast', 'sample-voice'):
            q.add_argument('--engine', choices=('vieneu', 'zerotts'), required=True)
        if name == 'sample-voice':
            q.add_argument('--voice', required=True)
            q.add_argument('--ids', nargs='+', required=True)
        if name == 'cast':
            q.add_argument('--speaker', required=True)
            q.add_argument('--voice', required=True)
            q.add_argument('--rights-reviewed', action='store_true')
            q.add_argument('--gain-db', type=float, default=0)
        if name == 'audition':
            q.add_argument('--ids', nargs=2, required=True)
            q.add_argument('--voice-set', help='UTF-8 preset list; region can be unknown.')
            for engine in ('vieneu', 'zerotts'):
                for region in ('north', 'south'):
                    q.add_argument('--' + engine + '-' + region)
        if name == 'choose':
            q.add_argument('--line', required=True)
            q.add_argument('--take', required=True)
        if name in ('choose', 'render'):
            q.add_argument('--for-review', action='store_true',
                           help='Private trial mix/selection only; does not approve final timing or publication rights.')
        if name == 'generate':
            q.add_argument('--for-review', action='store_true',
                           help='Generate take 1 and auto-select it for trial mixing, without approving timing or listening quality.')
        if name == 'approve-background':
            q.add_argument('--file')
            for flag in ('no-source-speech', 'effects-ok', 'rights-reviewed'):
                q.add_argument('--' + flag, action='store_true')
        if name == 'review-background':
            q.add_argument('--no-source-speech', action='store_true')
            q.add_argument('--effects-ok', action='store_true')
        if name in ('render', 'generate', 'timing'):
            q.add_argument('--max-tempo', type=float, default=None if name == 'render' else DEFAULT_MAX_TEMPO,
                           help='Speed ceiling (default 1.4; clear render 1.6), not a fixed reading speed.')
        if name == 'render':
            q.add_argument('--pacing-profile', choices=('legacy', 'clear'), default='legacy')
            q.add_argument('--pacing', help='Reviewed pacing run name; renders from original takes, not sped-up WAVs.')
            q.add_argument('--name', default='v1')
            q.add_argument('--background-gain-db', type=float, default=-6)
            q.add_argument('--timing-mode', choices=('natural', 'fill'), default='natural')
            q.add_argument('--timing-window', choices=('following-gap', 'strict'), default='following-gap',
                           help='Allow speech into following silence without moving onsets or overlapping turns.')
    return p


def main():
    try:
        args = parser().parse_args()
        args.fn(args)
        return 0
    except KeyboardInterrupt:
        log('Interrupted; completed takes remain cached.')
        return 130
    except (OSError, ValueError, KeyError, StopIteration, subprocess.CalledProcessError) as exc:
        print(f'[film-dub] ERROR: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
