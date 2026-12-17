"""Canonical product-fact editor operations with revision and lease protection."""
from copy import deepcopy
from pathlib import Path

from ..storage import digest_json, identifier
from .blockers import ConflictError, InvalidInputError
from .draft_leases import check_mutation_authority, save_attempted_mutation
from .fact_validation import FACT_FIELDS, fact_issues
from .facts import (catalog_conflicts, draft_shape, fact_folder, prepare_facts, submit_facts)
from .review_context import review_context
from .store import mutation_lock, output_path, read_document, relative_path, update_document
from .validation import content_hash


def load_editor_draft(root, batch):
    relative = Path(batch) / 'product-facts.draft.json'
    path = output_path(root, relative)
    if not path.exists() and output_path(root, Path(batch) / 'current.json').exists():
        prepare_facts(root, batch)
    if path.exists():
        draft = read_document(path)
        draft_shape(draft, batch)
        return relative, draft, digest_json(draft)
    return relative, {'schema_version': 2, 'kind': 'product-facts-draft',
                      'batch': batch, 'products': []}, '0' * 64


def editor_facts(root, payload):
    batch = identifier(payload['batch'])
    identity = payload.get('identity')
    if identity is not None:
        content_hash(identity, 'product identity')
    with mutation_lock(root):
        relative, draft, revision = load_editor_draft(root, batch)
        selected = next((row for row in draft['products'] if row['source_sha256'] == identity), None)
        sidecar = output_path(root, fact_folder(batch, identity) / 'facts-draft.json') if identity else None
        proposal = read_document(sidecar) if sidecar and sidecar.exists() else None
        return {'ok': True, 'batch': batch, 'identity': identity, 'facts': selected,
                'unsubmitted_proposal': proposal, 'revision': revision,
                'canonical_path': relative.as_posix(), 'products_count': len(draft['products'])}


def merged_facts(previous, incoming, identity):
    if not isinstance(incoming, dict):
        raise InvalidInputError('Product facts must be an object.')
    unknown = set(incoming) - set(FACT_FIELDS) - {'title'}
    if unknown:
        raise InvalidInputError(f'Unknown product fields: {sorted(unknown)}')
    if 'source_sha256' in incoming and incoming['source_sha256'] != identity:
        raise InvalidInputError('Product identity cannot be changed by an editor save.')
    entry = deepcopy(previous) if previous else {
        'source_sha256': identity, 'product_id': None, 'name': None, 'url': None,
        'supported_print_sizes_cm': [], 'physical_variants': [], 'optional_facts': {}, 'evidence': {}}
    entry.update({key: deepcopy(value) for key, value in incoming.items() if key in FACT_FIELDS})
    if 'title' in incoming and 'name' not in incoming:
        entry['name'] = incoming['title']
    sizes = entry['supported_print_sizes_cm']
    if isinstance(sizes, list):
        entry['supported_print_sizes_cm'] = [
            {'width_cm': size[0], 'height_cm': size[1]}
            if isinstance(size, (list, tuple)) and len(size) == 2 else size for size in sizes]
    return entry


def save_editor_facts(root, payload):
    batch = identifier(payload['batch'])
    identity = content_hash(payload['identity'], 'product identity')
    with mutation_lock(root):
        relative, draft, revision = load_editor_draft(root, batch)
        try:
            check_mutation_authority(root, relative.as_posix(), payload.get('expected_revision'),
                                     payload.get('lease_token'), revision, actor='editor')
        except ConflictError:
            save_attempted_mutation(root, relative.as_posix(), payload, reason='facts_authority_conflict')
            raise
        previous = next((row for row in draft['products'] if row['source_sha256'] == identity), None)
        entry = merged_facts(previous, payload.get('facts'), identity)
        if previous is None:
            draft['products'].append(entry)
        else:
            draft['products'][draft['products'].index(previous)] = entry
        draft_shape(draft, batch)
        update_document(root, relative, draft)
        # Legacy sidecar remains a compatibility view; the canonical draft is authoritative.
        sidecar = fact_folder(batch, identity) / 'facts-draft.json'
        sidecar_path = output_path(root, sidecar)
        previous_proposal = read_document(sidecar_path) if sidecar_path.exists() else {}
        update_document(root, sidecar, {**previous_proposal, **entry})
        return {'ok': True, 'saved': True, 'batch': batch, 'identity': identity,
                'facts': entry, 'revision': digest_json(draft)}


def validate_editor_facts(root, payload):
    batch = identifier(payload['batch'])
    identity = payload.get('identity')
    with mutation_lock(root):
        _, draft, revision = load_editor_draft(root, batch)
        selected = [row for row in draft['products'] if identity is None or row['source_sha256'] == identity]
        if not selected:
            return {'ok': True, 'valid': False, 'revision': revision, 'issues': ['No product facts selected.']}
        context = review_context(root, batch)
        issues = [issue for row in selected for issue in
                  fact_issues(row) + catalog_conflicts(context.catalog.get(row['source_sha256'], []))]
        return {'ok': True, 'valid': not issues, 'revision': revision, 'issues': issues,
                'identities': [row['source_sha256'] for row in selected]}


def submit_editor_facts(root, payload):
    batch = identifier(payload['batch'])
    with mutation_lock(root):
        relative, _, revision = load_editor_draft(root, batch)
        check_mutation_authority(root, relative.as_posix(), payload.get('expected_revision', revision),
                                 payload.get('lease_token'), revision, actor='editor')
        result = submit_facts(root, batch, relative_path(root, output_path(root, relative)))
        return {'ok': True, 'submitted': True, 'submission': result}
