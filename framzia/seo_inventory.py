"""Compare current set articles, excluding previews, exports and historical versions."""

import unicodedata
from urllib.parse import unquote, urlsplit

from .storage import identifier, read_json


def _normalized_text(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _canonical_key(address):
    parsed = urlsplit(address)
    return ((parsed.hostname or "").removeprefix("www."), unquote(parsed.path).rstrip("/"))


def _current_editions(root):
    for pointer in sorted((root / "work").glob("*/current.json")):
        revision = identifier(read_json(pointer)["revision"])
        batch_folder = pointer.parent / revision
        active = batch_folder / "active_sets.json"
        if not active.exists():
            continue
        for set_id in read_json(active):
            set_folder = batch_folder / "sets" / identifier(set_id)
            version = identifier(read_json(set_folder / "current.json")["proposal_hash"])
            for language in ("ar", "en"):
                metadata = set_folder / version / "articles" / language / "metadata.json"
                if metadata.is_file():
                    yield metadata


def audit_unique_metadata(root, edition_path, metadata):
    findings = {"errors": [], "warnings": []}
    for candidate_path in _current_editions(root):
        if candidate_path.parent.resolve() == edition_path.resolve():
            continue
        candidate = read_json(candidate_path)
        label = candidate_path.relative_to(root).as_posix()
        canonical = metadata.get("canonical_url")
        if isinstance(canonical, str) and canonical and isinstance(candidate.get("canonical_url"), str) and candidate["canonical_url"] and (
            _canonical_key(canonical) == _canonical_key(candidate["canonical_url"])
        ):
            findings["errors"].append(f"Canonical URL is already assigned to another current article: {label}")
        if metadata.get("language") != candidate.get("language"):
            continue
        for field in ("seo_title", "meta_description"):
            if isinstance(metadata.get(field), str) and metadata[field].strip() and isinstance(candidate.get(field), str):
                if _normalized_text(metadata[field]) == _normalized_text(candidate[field]):
                    findings["warnings"].append(f"Repeated {field} in the same language; review whether these sets offer distinct value: {label}")
    return findings
