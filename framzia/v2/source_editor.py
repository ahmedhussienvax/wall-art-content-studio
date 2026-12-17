"""Read-only canonical draft fallback from validated source-review mappings."""
from copy import deepcopy
from pathlib import Path

from ..storage import digest_json, identifier
from .editor_reads import editor_document
from .review_context import review_context
from .store import output_path


def source_editor_draft(root, batch):
    batch = identifier(batch)
    relative = Path(batch) / 'source-mapping.draft.json'
    legacy = Path(batch) / 'sources-draft.json'
    existing = next((path for path in (relative, legacy) if output_path(root, path).is_file()), None)
    if existing:
        draft = editor_document(root, Path('work/v2') / existing)
        if not isinstance(draft, dict) or draft.get('batch') != batch or not isinstance(draft.get('mappings'), list):
            raise ValueError('Source draft must contain this batch and a mappings list.')
        return draft, digest_json(draft)
    draft = {'schema_version': 2, 'kind': 'source-mapping-draft', 'batch': batch, 'mappings': []}
    if output_path(root, Path(batch) / 'source-review-current.json').exists():
        context = review_context(root, batch)
        if context.source_review:
            draft['masters'] = context.source_review['masters']
            draft['mappings'] = [{key: deepcopy(row[key]) for key in
                                  ('photo', 'master', 'photo_sha256', 'master_sha256')}
                                 for row in context.source_review['proposals']]
    # No editable file was created: the first save still requires initial authority.
    return draft, '0' * 64
