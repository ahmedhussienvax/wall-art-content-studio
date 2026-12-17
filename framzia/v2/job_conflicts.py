"""Read-only comparison of a retained worker result and its exact editable targets."""
import base64
import hashlib
from pathlib import Path

from ..storage import digest_json, identifier
from .automation_apply import output_targets, validate_result
from .automation_store import job_record
from .editor_reads import editor_bytes, editor_document
from .store import json_bytes, mutation_lock, rooted_path
from .validation import content_hash

MAX_CONFLICT_BYTES = 16 * 1024 * 1024
MAX_DISPLAY_BYTES = 64 * 1024


def bytes_projection(content):
    preview = content[:MAX_DISPLAY_BYTES]
    try:
        text = preview.decode('utf-8')
        encoding = 'utf-8'
    except UnicodeDecodeError:
        text = base64.b64encode(preview).decode('ascii')
        encoding = 'base64'
    return {'sha256': hashlib.sha256(content).hexdigest(), 'size_bytes': len(content),
            'text': text, 'encoding': encoding, 'truncated': len(content) > MAX_DISPLAY_BYTES}


def conflict_comparison(root, batch, job_id):
    batch = identifier(batch)
    job_id = content_hash(job_id, 'conflict job ID')
    with mutation_lock(root):
        folder = Path('work/v2/automation/jobs') / job_id
        history = rooted_path(root, folder / 'events/versions')
        members = [folder / 'spec.json', folder / 'events/current.json',
                   *(folder / 'events/versions' / path.name for path in history.glob('*.json'))]
        if len(members) > 2048:
            raise ValueError('Conflict job history exceeds its projection record limit.')
        checked_bytes = sum(len(editor_bytes(root, name, MAX_CONFLICT_BYTES)) for name in members)
        if checked_bytes > MAX_CONFLICT_BYTES:
            raise ValueError('Conflict job history exceeds its projection byte limit.')
        job = job_record(root, job_id)
        if job['batch'] != batch:
            raise ValueError('Retained comparison belongs to another batch.')
        conflict_path = rooted_path(root, folder / 'apply-conflict.json')
        if not conflict_path.is_file():
            return {'ok': True, 'available': False, 'job_id': job_id, 'batch': batch,
                    'event_version': job['event_version'], 'notice': 'This job has no retained apply conflict.'}
        conflict = editor_document(root, folder / 'apply-conflict.json', MAX_CONFLICT_BYTES)
        retained = editor_document(root, folder / 'result.json', MAX_CONFLICT_BYTES)
        draft = retained['draft']
        validate_result(job, draft)
        if (conflict.get('job_id') != job_id or conflict.get('batch') != batch
                or conflict.get('task') != job['spec']['task']
                or conflict.get('retained_draft') != draft
                or conflict.get('incoming_draft_fingerprint') != digest_json(draft)):
            raise ValueError('Retained conflict identity or exact result binding is invalid.')
        generated = output_targets(job, draft['payload'])
        prefix = f'work/v2/{batch}/'
        if len(generated) > 8 or any(not path.startswith(prefix) for path in generated):
            raise ValueError('Conflict targets must be bounded editable outputs of this batch.')
        if job['spec']['task'] == 'candidates' and set(generated) != {prefix + 'candidates.automation.draft.json'}:
            raise ValueError('Candidate conflict must target its canonical editable draft.')
        if job['spec']['task'] == 'article':
            from .article_inputs import draft_folder
            selection = job['spec']['inputs']['selection']
            expected = {str(Path('work/v2') / draft_folder(selection) / name).replace('\\', '/')
                        for name in ('article.md', 'metadata.json')}
            if selection['batch'] != batch or set(generated) != expected:
                raise ValueError('Article conflict target identity is invalid.')
        targets = []
        total = 0
        for relative, incoming in generated.items():
            path = rooted_path(root, relative)
            current = editor_bytes(root, relative, MAX_CONFLICT_BYTES) if path.exists() else None
            total += len(incoming) + (len(current) if current is not None else 0)
            if total > MAX_CONFLICT_BYTES:
                raise ValueError('Conflict comparison exceeds its total byte limit.')
            targets.append({'path': relative, 'queued_sha256': job['spec']['inputs']['targets'].get(relative),
                            'current': bytes_projection(current) if current is not None else None,
                            'incoming': bytes_projection(incoming)})
        return {'ok': True, 'available': True, 'job_id': job_id, 'batch': batch,
                'event_version': job['event_version'], 'input_fingerprint': job['spec']['input_fingerprint'],
                'runtime_fingerprint': job['spec']['runtime_fingerprint'], 'state': job['state'],
                'reason': conflict['reason'], 'incoming_draft_fingerprint': digest_json(draft),
                'incoming_payload': bytes_projection(json_bytes(draft['payload'])), 'targets': targets,
                'notice': 'Read-only comparison. Preserve both versions, reconcile explicitly, then resume the intact retained result. No new model call is made by comparison.'}
