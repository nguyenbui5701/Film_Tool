"""UI adapter for the offline review exchange; no shell/model execution here."""
from pathlib import Path
import filmdub as f


def directory(app, config, name):
    audit = app.audit(config)
    if audit is None or not isinstance(name, str) or not name.startswith('ai-review-'):
        raise ValueError('Choose an exported AI review from this audit.')
    path = f.inside(audit, f.safe_id(name))
    manifest = f.read_json(path/'manifest.json')
    if Path(manifest['audit']).resolve() != audit.resolve():
        raise ValueError('Review belongs to another audit.')
    if Path(manifest['config_path']).resolve() != app.config_path.resolve():
        raise ValueError('Open the config used to export this review first.')
    return path


def state(app, config, data):
    from film_ai_review_gate import pending, require_final
    result = {'ai_exports': [], 'ai_review': None}
    audit = app.audit(config)
    if audit:
        for path in sorted(audit.glob('ai-review-*/manifest.json'), reverse=True)[:8]:
            manifest = f.read_json(path)
            if Path(manifest['config_path']).resolve() != app.config_path.resolve():
                continue
            root = path.parent
            entry = {'name': root.name, 'batches': [], 'prompt': app.asset(root/'Prompt_film_ocr_review_v1.txt'),
                     'zip': app.asset(root/'review-package.zip'), 'selection': manifest.get('selection'),
                     'uploads': [{**b, 'url': app.asset(root/b['file'])} for b in manifest.get('uploads', [])]}
            for batch in manifest['batches']:
                entry['batches'].append({'id': batch['id'],
                    'received': (root/'responses'/(batch['id']+'.json')).is_file(),
                    'request': app.asset(f.inside(root, batch['request'])),
                    'images': [app.asset(f.inside(root, p)) for p in batch['files']]})
            if (root/'published.json').is_file():
                entry['published_config'] = f.read_json(root/'published.json')['config']
            result['ai_exports'].append(entry)
    if data and data.get('ai_review'):
        _, root = app.roots(config)
        approved, message = True, ''
        try:
            require_final(data, root)
        except ValueError as exc:
            approved, message = False, str(exc)
        result['ai_review'] = {'pending': pending(data), 'approved': approved, 'message': message,
                               'groups': data['ai_review']['groups']}
    return result


def start(app, config, body):
    action = body['action']
    if action == 'ai-review-export':
        audit = app.audit(config)
        if not audit:
            raise ValueError('Complete OCR / select an existing audit first.')
        command = app.command('film_ai_review.py', 'export', '--config', app.config_path, '--audit-dir', audit)
        scope, uploads = body.get('scope', 'warnings'), body.get('uploads', 2)
        if scope not in ('warnings', 'all') or type(uploads) is not int or uploads not in (1, 2):
            raise ValueError('Invalid review scope/upload count.')
        command += ['--scope', scope, '--uploads', str(uploads)]
        command[0] = str(app.root/'.venvs/capcut/Scripts/python.exe')
        if not Path(command[0]).is_file():
            raise ValueError('Set up the capcut environment (Pillow) before exporting evidence.')
    else:
        path = directory(app, config, body.get('request_dir'))
        name = f.safe_id(body['new_job'])
        command = app.command('film_ai_review.py', 'import', '--request-dir', path, '--new-job', name)
    return app.tasks.start(action, [command], {'config': str(app.config_path),
        'job': config['ocr_job'], 'revision': app.revision(config)})


def mutate(app, config, route, body):
    if route == 'ai-review-import':
        from film_ai_review import store_response
        path = directory(app, config, body.get('request_dir'))
        store_response(path, body['response'])
        return {'message': 'Review response validated and stored.'}
    if body.get('confirmed') is not True:
        raise ValueError('Confirm your source/listening review before applying.')
    _, root = app.roots(config)
    data = f.read_json(root/'dialogue.json')
    from film_ai_review_gate import resolve_rows, restore_group, approve_final
    if route == 'ai-review-resolve':
        resolve_rows(root, data, body['ids'])
    elif route == 'ai-review-restore':
        restore_group(root, data, body['group_id'])
    elif route == 'ai-review-approve':
        approve_final(root, data)
    else:
        raise ValueError('Unknown AI review action.')
    return {'message': 'Saved review. Previous outputs remain unchanged.'}
