"""Read-only audio comparisons and named, explicitly selected replacement takes."""
import argparse
import html
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.parse import quote

import filmdub as f


def selected_rows(data, ids):
    if not ids or len(ids) != len(set(ids)):
        raise ValueError('Supply distinct line IDs.')
    spoken = {r['id']: r for r in f.spoken_rows(data)}
    if not set(ids) <= set(spoken):
        raise ValueError('Unknown or non-spoken line IDs.')
    return [spoken[i] for i in ids]


def compare(args):
    root, data = f.load_job(args.job)
    rows = selected_rows(data, args.ids)
    render = f.inside(root, 'renders/'+f.safe_id(args.render))
    manifest = f.read_json(render/'render.json')
    if manifest['source'] != data['source'] or manifest['script'] != f.script_signature(data):
        raise ValueError('Comparison render does not match current source/script.')
    if f.file_hash(render/'mix.vi.wav') != manifest['mix_sha256']:
        raise ValueError('Rendered mix changed.')
    fits = {x['id']: x for x in manifest['fits']}
    ordered = sorted(fits.values(), key=lambda x: x['start'])
    next_starts = {x['id']: ordered[i+1]['start'] if i+1 < len(ordered) else data['source']['duration']
                   for i, x in enumerate(ordered)}
    final = f.inside(root, 'voice-quality/'+f.safe_id(args.name))
    if final.exists():
        raise ValueError('Comparison exists; choose a new --name.')
    final.parent.mkdir(exist_ok=True)
    sources = []
    for row in rows:
        fit = fits[row['id']]
        record, original = f.checked_take(root, data, row, fit['take'])
        sources.append((row, fit, record, original))
    bg = f.inside(root, manifest['background']['path'])
    if f.file_hash(bg) != manifest['background']['sha256']:
        raise ValueError('Background used by render has changed.')
    page = ['<!doctype html><meta charset="utf-8"><title>Voice comparison</title>',
            '<style>body{font:16px system-ui;max-width:900px;margin:24px auto;padding:16px}'
            'section{border-top:1px solid #ccc;padding:16px 0}audio{width:100%}</style>',
            '<h1>Voice comparison</h1>']
    receipt = {'render': args.render, 'manifest_sha256': f.file_hash(render/'render.json'), 'lines': []}
    with tempfile.TemporaryDirectory(dir=final.parent, prefix='pending-') as temp:
        out = Path(temp)
        for row, fit, record, original in sources:
            key = row['id']
            shutil.copy2(original, out/(key+'-original.wav'))
            start = fit['start']
            end = min(data['source']['duration'], next_starts[key], max(fit['end'], fit['original_slot_end'])+.15)
            for label, source in [('fitted', render/'dialogue.vi.wav'), ('mix', render/'mix.vi.wav'), ('background', bg)]:
                # Extract only a listening copy. No source silence/words are deleted.
                f.ffmpeg('-ss', str(start), '-i', source, '-t', str(end-start), '-vn',
                         '-ar', '48000', '-c:a', 'pcm_s24le', out/(key+'-'+label+'.wav'))
            page.append('<section><h2>'+html.escape(key)+f' | {start:.3f}s | {fit["tempo"]:.3f}x</h2><p>'+
                        html.escape(row['spoken_vi'])+'</p><p>'+html.escape(row['original'])+'</p>')
            for label in ('original', 'fitted', 'mix', 'background'):
                page.append('<p>'+label+'</p><audio controls preload="none" src="'+key+'-'+label+'.wav"></audio>')
            page.append('</section>')
            receipt['lines'].append({'id': key, 'take': fit['take'], 'original_sha256': record['sha256'],
                                     'text': row['spoken_vi'], 'fit': fit, 'excerpt': [start, end]})
        f.atomic_json(out/'comparison.json', receipt)
        (out/'listen.html').write_text('\n'.join(page), encoding='utf-8')
        os.rename(out, final)
    f.log('Comparison ready; no takes or approvals changed: '+str(final/'listen.html'))
    return final


def regenerate(args):
    root, data = f.load_job(args.job)
    f.audition_approved(data)
    rows = selected_rows(data, args.ids)
    name = f.safe_id(args.name)
    folder = f.inside(root, 'voice-retries/'+name)
    signature = f.digest({'script': f.script_signature(data), 'source': data['source'],
                          'cast': data['cast'], 'ids': args.ids, 'name': name})
    receipt_path = folder/'retry.json'
    catalog = f.records(root)
    if receipt_path.exists():
        receipt = f.read_json(receipt_path)
        if receipt['signature'] != signature:
            raise ValueError('Retry session is stale/different. Use a new --name.')
    else:
        if folder.exists():
            raise ValueError('Retry folder exists without a receipt; inspect it or choose another name.')
        items = []
        reserved = [item for p in (root/'voice-retries').glob('*/retry.json')
                    for item in f.read_json(p)['items']]
        for row in rows:
            cast = data['cast'].get(row['speaker'])
            if not cast:
                raise ValueError('Lock a voice for '+row['speaker']+' first.')
            take = 1+max([1]+[r['spec']['take'] for r in catalog.values() if r['line_id'] == row['id']]+
                         [r['take'] for r in reserved if r['id'] == row['id']])
            spec = f.synthesis_spec(row, cast['engine'], cast['voice'], take)
            items.append({'id': row['id'], 'take': take, 'spec': spec,
                          'key': row['id']+'-'+f.digest(spec)[:20]})
        folder.mkdir(parents=True)
        f.atomic_json(folder/'dialogue.before.json', data)
        f.atomic_json(folder/'takes.before.json', catalog)
        receipt = {'signature': signature, 'name': name, 'items': items, 'selected_automatically': False}
        f.atomic_json(receipt_path, receipt)
    requests = []
    for row, item in zip(rows, receipt['items']):
        cast = data['cast'][row['speaker']]
        spec = f.synthesis_spec(row, cast['engine'], cast['voice'], item['take'])
        if item['id'] != row['id'] or item['spec'] != spec or item['key'] != row['id']+'-'+f.digest(spec)[:20]:
            raise ValueError('Retry receipt does not match requested takes.')
        if item['key'] in catalog:
            f.checked_take(root, data, row, item['key'])
        requests.append((row, cast['voice'], item['take'], cast['engine'], 'retry-'+name))
    f.log('Generating one alternative per ID; current selections stay unchanged. '+str(folder))
    f.synthesize(root, requests)
    page = ['<!doctype html><meta charset="utf-8"><title>Replacement takes</title>',
            '<h1>Replacement takes (not selected)</h1>']
    for row, item in zip(rows, receipt['items']):
        record, path = f.checked_take(root, data, row, item['key'])
        page.append('<h2>'+html.escape(row['id']+' '+row['spoken_vi'])+'</h2><p>'+html.escape(item['key'])+'</p>'+
                    '<audio controls src="'+quote(os.path.relpath(path, folder).replace('\\', '/'))+'"></audio>')
        f.log('Listen, then select explicitly: .\\run.cmd choose --job '+args.job+' --line '+row['id']+
              ' --take '+item['key']+' --for-review')
    (folder/'listen.html').write_text('\n'.join(page), encoding='utf-8')
    f.log('Replacement listening sheet: '+str(folder/'listen.html'))
    return folder


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('compare', 'regenerate'))
    p.add_argument('--job', required=True)
    p.add_argument('--ids', nargs='+', required=True)
    p.add_argument('--name', required=True)
    p.add_argument('--render', default='review_pace_v1')
    args = p.parse_args()
    try:
        (compare if args.action == 'compare' else regenerate)(args)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        p.exit(2, f'Voice quality failed: {exc}\n')


if __name__ == '__main__':
    main()
