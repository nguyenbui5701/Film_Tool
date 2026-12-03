"""Exchange dialogue with ChatGPT without letting translations edit media/timing."""
import argparse
import copy
from datetime import datetime
from pathlib import Path
import unicodedata

import filmdub as f


def request_payload(data):
    lines = []
    rows = [r for r in data['lines'] if r.get('dub', True) or
            (data.get('ai_review') and r.get('kind') == 'screen-text')]
    for row in rows:
        if row.get('speaker') in (None, '', 'unassigned'):
            raise ValueError(f"{row['id']}: speaker is unassigned in dialogue.json (not listen.html). "
                             'Run run.cmd assign-narrator --job <job> before export.')
        if row.get('kind') not in ('speech', 'narration') and not (data.get('ai_review') and row.get('kind') == 'screen-text'):
            raise ValueError('Exclude labels with dub=false before exporting dialogue.')
        lines.append({'id': row['id'], 'sourceText': row['original'],
                      'start': row['start'], 'end': row['end'],
                      'availableSeconds': round(row['end'] - row['start'], 6),
                      'speaker': row['speaker'], 'kind': row['kind'],
                      'sourceTextCandidate': row.get('source_text_proposed'),
                      'sourceReviewNote': row.get('review_note', '')})
        if row.get('transcript_source'):
            lines[-1].update(transcriptSource=row['transcript_source'],
                             sourceConfidence=row.get('ocr_confidence', 'unknown'),
                             captionBBox=row.get('caption_bbox'),
                             asrReferences=row.get('asr_references', []))
        if row.get('source_review'):
            lines[-1]['sourceReview'] = copy.deepcopy(row['source_review'])
        if row.get('hybrid_review'):
            lines[-1]['hybridReview'] = copy.deepcopy(row['hybrid_review'])
        if data.get('ai_review'):
            lines[-1]['dub'] = row.get('dub', True)
    if not lines or not data.get('language'):
        raise ValueError('Review source language and speech before export.')
    payload = {'type': 'filmdub-translation-request-v1', 'video': {
        'filename': Path(data['source']['path']).name, 'sha256': data['source']['sha256'],
        'totalFrames': data['source']['frames'], 'language': data['language']},
        'context': data.get('translation_context', {}), 'lines': lines}
    payload['request_id'] = f.digest(payload)
    return payload


def capitalized(text):
    result = []
    for part in unicodedata.normalize('NFC', text).splitlines():
        part = part.strip()
        for i, char in enumerate(part):
            if char.isalpha():
                part = part[:i] + char.upper() + part[i+1:]
                break
        if part:
            result.append(part)
    return '\n'.join(result)


def imported_dialogue(data, payload):
    request = request_payload(data)
    if (payload.get('type') != 'filmdub-translations-v1'
            or payload.get('request_id') != request['request_id']
            or payload.get('video') != request['video']):
        raise ValueError('Translation belongs to another video or transcript revision.')
    items = payload.get('translations')
    expected = [row['id'] for row in request['lines']]
    if not isinstance(items, list) or [r.get('id') for r in items] != expected:
        raise ValueError('Translation IDs must match all speech IDs, exactly once and in order.')
    updated = copy.deepcopy(data)
    review_ids = []
    for item in items:
        row = f.line(updated, item['id'])
        if item.get('sourceText') != row['original']:
            raise ValueError(f"{row['id']}: sourceText does not exactly match exported source.")
        for key in ('spoken_vi', 'subtitle_vi', 'direction'):
            if not isinstance(item.get(key), str):
                raise ValueError(f"{row['id']}: missing string {key}.")
        spoken = capitalized(item['spoken_vi'])
        subtitle = capitalized(item['subtitle_vi'])
        if '\n' in spoken or not subtitle or len(subtitle.splitlines()) > 2:
            raise ValueError(f"{row['id']}: spoken_vi must be one paragraph; subtitle_vi needs 1-2 lines.")
        if item.get('confidence') not in ('high', 'medium', 'low') or not isinstance(item.get('needs_review'), bool):
            raise ValueError('Every item needs confidence and a boolean needs_review.')
        if row.get('dub', True):
            f.validate_spoken({**row, 'spoken_vi': spoken})
        elif spoken:
            raise ValueError('Screen text must have empty spoken_vi; translate subtitle_vi only.')
        # Subtitle is also Vietnamese; dotted censor is not inherited from meme.
        f.validate_spoken({**row, 'spoken_vi': subtitle})
        changed = spoken != row.get('spoken_vi') or item['direction'] != row.get('direction', '')
        row.update(spoken_vi=spoken, subtitle_vi=subtitle, direction=item['direction'])
        row['translation_review'] = {k: item[k] for k in ('confidence', 'needs_review')}
        row['translation_review']['note'] = str(item.get('review_note', ''))
        if row.get('source_review', {}).get('status') == 'needs_review':
            row['translation_review']['needs_review'] = True
        if changed:
            row['chosen_take'] = None
            row.pop('take_approval', None)
            row.pop('take_review_approval', None)
        if row['translation_review']['needs_review'] or item['confidence'] != 'high':
            review_ids.append(row['id'])
            if updated.get('ai_review'):
                row.setdefault('ai_review', {}).update(needs_review=True, reason='Translation needs listening/source review.')
                row['ai_review'].pop('resolved_revision', None)
    if f.script_signature(updated) != f.script_signature(data):
        updated['approved_script'] = None
        updated['approved_audition'] = None
    updated['translation_import'] = {'request_id': request['request_id'], 'review_ids': review_ids,
                                     'human_review_required': True}
    if updated.get('ai_review'):
        updated['ai_review']['final_approval'] = None
    return updated


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    export = sub.add_parser('export')
    export.add_argument('--job', required=True)
    export.add_argument('--output', required=True)
    imp = sub.add_parser('import')
    imp.add_argument('--job', required=True)
    imp.add_argument('--translations', required=True)
    args = p.parse_args()
    try:
        root, data = f.load_job(args.job)
        if args.command == 'export':
            output = Path(args.output).resolve()
            if not output.is_relative_to(f.ROOT) or output.exists():
                raise ValueError('Use a new output path within FilmDubLab.')
            f.atomic_json(output, request_payload(data))
            f.log(f'Send this JSON and Prompt_film_translation_v1.txt to ChatGPT: {output}')
        else:
            payload = f.read_json(args.translations)
            updated = imported_dialogue(data, payload)
            # Preserve reviewed pilot state, timing and the original transcript.
            backup = root / ('dialogue.before-translation-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.json')
            f.atomic_json(backup, data)
            f.atomic_json(root/'dialogue.json', updated)
            f.review(root, updated)
            f.log('Imported, NOT approved for speech. Review wording, then approve-audition.')
            f.log('Review IDs: ' + ', '.join(updated['translation_import']['review_ids']))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        p.exit(2, f'Film translation failed: {exc}\n')


if __name__ == '__main__':
    main()
