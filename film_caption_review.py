"""Read-only caption warnings; missing ASR is not proof of silence."""
import math

import filmdub as f
from film_hybrid_review import quality


def load_asr_reference(data):
    parent = data.get('ocr_provenance', {}).get('parent_job')
    if not parent:
        return None
    try:
        path = f.inside(f.JOBS, f.safe_id(parent))/'dialogue.json'
        return f.read_json(path) if path.is_file() else None
    except (OSError, ValueError):
        return None


def valid_interval(row):
    return all(isinstance(row.get(k), (int, float)) and not isinstance(row[k], bool)
               and math.isfinite(row[k]) for k in ('start', 'end')) and row['start'] < row['end']


def warnings(data, asr_data=None):
    if data.get('speech_reference_policy') == 'disabled-external-captions':
        issues = [{'id': row['id'], 'code': 'source_needs_review',
                   'issue': row['source_review'].get('reason', 'Review external caption.')}
                  for row in f.spoken_rows(data)
                  if row.get('source_review', {}).get('status') == 'needs_review']
        return issues, {'available': False, 'disabled': True, 'language': None,
                        'note': 'ASR comparison intentionally disabled for imported timed captions.'}
    source = data['source']
    provenance = (asr_data or {}).get('asr_provenance', {})
    available = bool(asr_data and asr_data.get('source') == source
                     and provenance.get('complete') is True and source.get('sha256')
                     and provenance.get('source_sha256') == source['sha256'])
    status = {'available': available, 'language': (asr_data or {}).get('language'),
              'note': 'ASR timestamps only; absence is not proof of silence. No automatic reclassification.'
                      if available else 'No complete matching ASR reference; speech presence was not checked.'}
    refs = []
    if available:
        for ref in f.spoken_rows(asr_data):
            if not valid_interval(ref) or not ref.get('original', '').strip():
                continue
            words = ref.get('asr_words') or []
            usable = [w for w in words if valid_interval(w) and w.get('word', '').strip()
                      and ref['start']-.05 <= w['start'] < w['end'] <= ref['end']+.05]
            # Incomplete word timing must not erase an otherwise valid ASR turn.
            spans = usable if words and len(usable) == len(words) else [ref]
            refs.extend((span['start'], span['end'], quality(ref), ref['id']) for span in spans)
    issues = []
    for row in f.spoken_rows(data):
        if row.get('source_review', {}).get('status') == 'needs_review':
            issues.append({'id': row['id'], 'code': 'source_needs_review',
                           'issue': row['source_review'].get('reason', 'Verify OCR source.')})
        if not available or not (row.get('ocr_segment_ids') or row.get('transcript_source', '').startswith('paddle')):
            continue
        # Allow small ASR boundary errors, independently of Chinese/Korean wording.
        nearby = [(a, b, good, rid) for a, b, good, rid in refs
                  if a < row['end']+.2 and b > row['start']-.2]
        if not nearby:
            issues.append({'id': row['id'], 'code': 'ocr_without_speech_reference',
                'start': row['start'], 'end': row['end'],
                'issue': 'OCR caption has no nearby ASR speech reference. Listen to the original; '
                         'it may be screen text or speech missed by ASR. Do not automatically discard it.'})
        elif not any(good for _, _, good, _ in nearby):
            issues.append({'id': row['id'], 'code': 'weak_speech_reference',
                'asr_ids': list(dict.fromkeys(rid for _, _, _, rid in nearby)),
                'issue': 'Only low-quality or unverified ASR overlaps this caption. Check the original audio.'})
    return issues, status
