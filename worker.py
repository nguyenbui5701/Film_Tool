"""Model adapters; launched only inside their dedicated CPU environments."""
from __future__ import annotations

import importlib.metadata
import os
from pathlib import Path
import random
import sys
import time

from filmdub import ROOT, VERSIONS, atomic_json, environment, log, read_json


def load_tts(engine):
    if engine == 'vieneu':
        from vieneu import Vieneu
        return Vieneu(mode='v3turbo', backend='onnx', device='cpu', precision='fp32', threads=4)
    from zerotts import ZeroTTS
    return ZeroTTS.from_pretrained('zeroweight-ai/ZeroTTS',
                                  providers=['CPUExecutionProvider'], intra_op_num_threads=4)


def voice_catalog(engine, model):
    if engine == 'vieneu':
        return [{'id': key, 'description': label} for label, key in model.list_preset_voices()]
    result = []
    for name in model.list_voices():
        voice = model.load_voice(name)
        result.append({'id': name, 'description': getattr(voice, 'display_name', name),
                       'gender': getattr(voice, 'gender', None), 'tags': getattr(voice, 'tags', [])})
    return result


def tts(engine, action, request, response):
    import numpy as np
    import soundfile as sf

    if action not in ('voices', 'synthesize'):
        raise ValueError('Unsupported TTS action')
    result = {'engine': engine, 'sdk_version': VERSIONS[engine], 'items': []}
    atomic_json(response, result)
    model = load_tts(engine)
    try:
        catalog = voice_catalog(engine, model)
        if action == 'voices':
            atomic_json(response, {**result, 'voices': catalog,
                                  'note': 'Verify region by listening and review voice rights before publishing.'})
            return
        valid = {v['id'] for v in catalog}
        for i, item in enumerate(request['items'], 1):
            spec = item['spec']
            if spec['engine'] != engine or spec['voice'] not in valid:
                raise ValueError(f"Unknown preset voice: {spec['voice']}")
            started = time.monotonic()
            log(f"{engine} {i}/{len(request['items'])}: {item['line_id']}, take {spec['take']}")
            random.seed(spec['seed'])
            np.random.seed(spec['seed'])
            # ONNX random operators may have their own RNG. This is NOT a promise
            # of bit-identical re-generation or reliably different performances.
            if engine == 'vieneu':
                audio = model.infer(text=spec['text'], voice=spec['voice'])
            else:
                audio = model.synthesize(spec['text'], voice=spec['voice'])
            audio = np.asarray(audio).squeeze()
            if audio.ndim != 1 or not audio.size or not np.all(np.isfinite(audio)) or np.max(np.abs(audio)) < 1e-7:
                raise ValueError('Model returned invalid or silent audio')
            target = Path(item['output'])
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_suffix('.pending.wav')
            # Float WAV preserves generated peaks without silently clipping words.
            sf.write(str(temp), audio, model.sample_rate, subtype='FLOAT')
            os.replace(temp, target)
            result['items'].append({k: item[k] for k in ('key', 'line_id', 'spec', 'region')})
            atomic_json(response, result)
            log(f"Saved {target.name} ({time.monotonic() - started:.1f}s)")
    finally:
        if hasattr(model, 'close'):
            model.close()


def transcribe(request, response):
    from faster_whisper import WhisperModel
    language = request.get('language')
    if language not in (None, 'zh', 'ko'):
        raise ValueError('ASR language must be null (auto), zh or ko')
    model = WhisperModel('medium', device='cpu', compute_type='int8', cpu_threads=4,
                         num_workers=1, download_root=str(ROOT / 'cache/whisper'))
    segments, info = model.transcribe(request['audio'], language=language, beam_size=5,
                                     word_timestamps=True, vad_filter=True)
    # With a forced language, Whisper reports 1.0 without detecting it. Do not
    # present that number as measured confidence in the language identification.
    result = {'language': info.language,
              'language_probability': info.language_probability if language is None else None,
              'language_mode': 'auto' if language is None else 'specified',
              'requested_language': language,
              'segments': [], 'complete': False}
    for segment in segments:
        result['segments'].append({'start': segment.start, 'end': segment.end, 'text': segment.text,
                                  'avg_logprob': segment.avg_logprob,
                                  'no_speech_prob': segment.no_speech_prob,
                                  'compression_ratio': segment.compression_ratio,
                                  'words': [{'word': w.word, 'start': w.start, 'end': w.end,
                                             'probability': w.probability} for w in (segment.words or [])]})
        atomic_json(response, result)
        log(f'ASR {segment.start:.2f}-{segment.end:.2f}s: {segment.text}')
    result['complete'] = True
    atomic_json(response, result)


def separate(request, response):
    from demucs.separate import main
    main(['-n', 'htdemucs', '--two-stems', 'vocals', '-d', 'cpu', '--float32',
          '-o', request['output'], request['audio']])
    folder = Path(request['output']) / 'htdemucs' / Path(request['audio']).stem
    if not (folder / 'no_vocals.wav').is_file():
        raise ValueError('Demucs did not produce a background stem')
    atomic_json(response, {'background': str(folder / 'no_vocals.wav'),
                          'vocals': str(folder / 'vocals.wav'), 'review_required': True})


def main():
    os.environ.update(environment())
    try:
        engine, action, req, res = sys.argv[1:]
        expected = ROOT / '.venvs' / engine
        if Path(sys.prefix).resolve() != expected.resolve():
            raise ValueError(f'Use the dedicated environment: {expected}')
        package = 'faster-whisper' if engine == 'asr' else engine
        if importlib.metadata.version(package) != VERSIONS[engine]:
            raise ValueError('Unexpected SDK version; rerun setup.ps1 for this component')
        request = read_json(req)
        if engine in ('vieneu', 'zerotts'):
            tts(engine, action, request, res)
        elif engine == 'asr' and action == 'transcribe':
            transcribe(request, res)
        elif engine == 'demucs' and action == 'separate':
            separate(request, res)
        else:
            raise ValueError('Unsupported worker action')
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f'[film-worker] {type(exc).__name__}: {exc}', file=sys.stderr, flush=True)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
