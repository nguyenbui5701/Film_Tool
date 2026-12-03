"""Read-only ASR comparison for the pilot's uncertain 5.8-8.9 second turn."""
import os
from pathlib import Path
import sys

from filmdub import ROOT, atomic_json, environment, ffmpeg, load_job, log


def main():
    os.environ.update(environment())
    expected = (ROOT / '.venvs/asr').resolve()
    if Path(sys.prefix).resolve() != expected:
        raise ValueError(f'Run with {expected / "Scripts/python.exe"}')
    from faster_whisper import WhisperModel

    root, _ = load_job('test_ai_film_v1')
    start, stop = 5.8, 8.9
    clip = root / 'probe-5.8-8.9.wav'
    ffmpeg('-i', root / 'original.wav', '-ss', str(start), '-t', str(stop - start),
           '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', clip)
    model = WhisperModel('medium', device='cpu', compute_type='int8', cpu_threads=4,
                         num_workers=1, download_root=str(ROOT / 'cache/whisper'),
                         local_files_only=True)
    output = root / 'asr.mixed-language-probe.json'
    result = {'range': [start, stop], 'complete': False, 'comparisons': [],
              'note': 'Hypotheses only. Compare original audio before changing dialogue.json.'}
    for language in (None, 'zh', 'ko'):
        log(f'Comparing language={language or "auto"}; CPU medium, cached weights')
        segments, info = model.transcribe(str(clip), language=language, beam_size=5,
                                         word_timestamps=True, vad_filter=False,
                                         condition_on_previous_text=False)
        rows = []
        for segment in segments:
            row = {'start': start + segment.start, 'end': start + segment.end,
                   'text': segment.text, 'avg_logprob': segment.avg_logprob,
                   'no_speech_prob': segment.no_speech_prob,
                   'words': [{'word': w.word, 'start': start + w.start,
                              'end': start + w.end, 'probability': w.probability}
                             for w in (segment.words or [])]}
            rows.append(row)
            log(f'{row["start"]:.2f}-{row["end"]:.2f}: {row["text"]}')
        result['comparisons'].append({'requested_language': language,
                                      'detected_language': info.language,
                                      'language_probability': info.language_probability,
                                      'segments': rows})
        atomic_json(output, result)
    result['complete'] = True
    atomic_json(output, result)
    log(f'Wrote {output}. Original transcript and source media are unchanged.')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130)
    except Exception as exc:
        print(f'[film-probe] {exc}', file=sys.stderr)
        raise SystemExit(2)
