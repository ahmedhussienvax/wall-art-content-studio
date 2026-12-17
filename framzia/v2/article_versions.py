"""Editable language drafts and independently submitted immutable editions."""
import json
from urllib.parse import unquote, urlsplit

from ..seo import MARKDOWN_LINK, REQUIRED_FIELDS, _public_https, _same_site, audit_article
from ..seo_inventory import audit_unique_metadata
from ..storage import digest_json
from .article_inputs import (LANGUAGES, article_scope, brief_document, current_shared,
                             draft_folder, language_selection, shared_history, shared_inputs)
from .artistic_store import committed_records, pending_records, publish_version
from .blockers import EditorialConflictError
from .store import (decoded_document, json_bytes, mutation_lock, output_path, read_document, rooted_path,
                    snapshot, verified_snapshot)
from .validation import object_fields


def edition_scope(selection):
    return article_scope(selection, "editions/" + selection["language"])


def bounded_text(path):
    if path.stat().st_nlink > 1 or not 0 < path.stat().st_size <= 1024 * 1024:
        raise ValueError("Article inputs must be nonempty files within one MiB, without hard links.")
    try:
        return path.read_bytes().decode("utf-8-sig")
    except UnicodeError as error:
        raise ValueError("Article input must use UTF-8 text.") from error


def unique_metadata_fields(pairs):
    metadata = dict(pairs)
    if len(metadata) != len(pairs):
        raise ValueError("Article metadata cannot contain duplicate JSON keys.")
    return metadata


def metadata_object(path):
    try:
        metadata = json.loads(bounded_text(path), object_pairs_hook=unique_metadata_fields)
    except (json.JSONDecodeError, RecursionError) as error:
        raise ValueError(f"Article metadata must be valid UTF-8 JSON: {error}") from error
    json_bytes(metadata)
    if not isinstance(metadata, dict):
        raise ValueError("Article metadata must be an object.")
    return metadata


def metadata_document(path):
    metadata = metadata_object(path)
    for field in (*REQUIRED_FIELDS, "author", "robots"):
        if field in metadata and not isinstance(metadata[field], str):
            raise ValueError(f"Article metadata.{field} must be text.")
    return metadata


def read_draft(root, selection, shared):
    with mutation_lock(root):
        folder = draft_folder(selection)
        folder_path = output_path(root, folder)
        from .safe_io import recover_coherent_draft_state
        recover_coherent_draft_state(folder_path)

        brief = read_document(output_path(root, folder / "article-brief.json"))
        if brief != brief_document(shared, selection["language"]):
            raise ValueError("Draft brief is missing, changed or stale; explicitly prepare/refresh its shared inputs.")

        art_path = folder_path / "article.md"
        meta_path = folder_path / "metadata.json"
        article = bounded_text(art_path)
        metadata = metadata_document(meta_path)
        return {"article": article, "metadata": metadata}


def edition_content(root, record):
    payload = record["payload"]
    article = verified_snapshot(root, payload["article"]).decode("utf-8")
    metadata = decoded_document(verified_snapshot(root, payload["metadata"]), "submitted metadata")
    if not isinstance(metadata, dict):
        raise ValueError("Submitted article metadata must be an object.")
    return {"article": article, "metadata": metadata}


def validate_edition_records(root, selection, history):
    shared = {record["version"]: record for record in shared_history(root, selection)}
    for record in history:
        payload = object_fields(record["payload"], ("selection", "shared_version", "article", "metadata", "draft_fingerprint"), "submitted article")
        if payload["selection"] != selection or payload["shared_version"] not in shared:
            raise ValueError("Submitted article selection or shared brief version is invalid.")
        if digest_json(payload) != record["content_fingerprint"] or record["request_fingerprint"] != record["content_fingerprint"]:
            raise ValueError("Submitted article fingerprint is invalid.")
        if digest_json(edition_content(root, record)) != payload["draft_fingerprint"]:
            raise ValueError("Submitted article bytes differ from their immutable fingerprint.")


def edition_history(root, selection):
    history = committed_records(root, edition_scope(selection))
    validate_edition_records(root, selection, history)
    return history


def submit_edition(root, selection):
    with mutation_lock(root):
        shared = current_shared(root, selection)
        if shared["payload"] != shared_inputs(root, selection):
            raise EditorialConflictError("Shared editorial inputs changed; inspect and run brief --refresh before submitting.",
                                diagnostic_code="STALE_SHARED_INPUTS", stage="article", actor="owner",
                                identity=selection,
                                remedy="Inspect the changed shared inputs, explicitly refresh the brief, then submit both affected language editions.")
        content = read_draft(root, selection, shared)
        history, pending = pending_records(root, edition_scope(selection))
        validate_edition_records(root, selection, history + ([pending] if pending else []))
        payload = {"selection": selection, "shared_version": shared["version"],
                   "article": snapshot(root, content["article"].encode("utf-8")),
                   "metadata": snapshot(root, json_bytes(content["metadata"])),
                   "draft_fingerprint": digest_json(content)}
        if read_draft(root, selection, shared) != content or shared_inputs(root, selection) != shared["payload"]:
            raise ValueError("Article inputs changed during submission; retry with stable original inputs.")
        fingerprint = digest_json(payload)
        record, repeated = publish_version(root, edition_scope(selection), {
            "content_fingerprint": fingerprint, "request_fingerprint": fingerprint, "payload": payload})
        return {**selection, "subject_version": record["version"], "article_version": record["version"],
                "record_path": record["record_path"], "idempotent": repeated, "new_approvals": 0, "production_ready": False}


def locale_destinations(root, selection):
    destinations, issues = {}, []
    for language in LANGUAGES:
        path = output_path(root, draft_folder(language_selection(selection, language)) / "metadata.json")
        metadata = metadata_object(path)
        address = metadata.get("canonical_url", "")
        if not safe_editorial_url(address) or not _same_site(address, "https://framzia.com") or urlsplit(address).query or urlsplit(address).fragment:
            issues.append(f"{language}: supply the actual intended HTTPS canonical destination.")
        else:
            destinations[language] = address
        if not safe_editorial_url(metadata.get("og_image_url", "")):
            issues.append(f"{language}: supply the actual intended HTTPS OG image destination.")
    if len(destinations) == 2 and canonical_key(destinations["ar"]) == canonical_key(destinations["en"]):
        issues.append("Arabic and English need distinct canonical destinations.")
    return destinations, issues


def canonical_key(address):
    parsed = urlsplit(address)
    return ((parsed.hostname or "").removeprefix("www."), unquote(parsed.path).rstrip("/"))


def safe_editorial_url(address):
    if not _public_https(address):
        return False
    decoded = unquote(unquote(address))
    if any(ord(char) <= 32 or char in "\\<>\"" for char in decoded):
        return False
    return not any(part in (".", "..") for part in urlsplit(decoded).path.split("/"))


def unsafe_encoded_links(content):
    links = [match[3] for match in MARKDOWN_LINK.finditer(content["article"])]
    links.extend(content["metadata"].get(field, "") for field in ("canonical_url", "og_image_url"))
    issues = []
    for address in links:
        decoded = unquote(unquote(address))
        if any(ord(char) <= 32 or char in "\\<>\"" for char in decoded):
            issues.append("Article URLs must not contain encoded control characters, spaces or unsafe delimiters.")
        if any(part in (".", "..") for part in urlsplit(decoded).path.split("/")):
            issues.append("Article URLs must not contain parent or current-directory traversal segments.")
    return list(dict.fromkeys(issues))


def v2_uniqueness(root, selection, metadata):
    canonical = metadata.get("canonical_url", "")
    if not _public_https(canonical):
        return []
    current = output_path(root, draft_folder(selection) / "metadata.json")
    issues = []
    for candidate in sorted(output_path(root, ".").glob("*/articles/*/*/drafts/*/metadata.json")):
        candidate = rooted_path(root, candidate.relative_to(root))
        if candidate == current:
            continue
        other = read_document(candidate)
        address = other.get("canonical_url") if isinstance(other, dict) else None
        if isinstance(address, str) and _public_https(address) and canonical_key(address) == canonical_key(canonical):
            issues.append("Canonical URL is already assigned to another current V2 article: " + candidate.relative_to(root).as_posix())
    return issues


def audit_content(root, selection, shared, content):
    config = shared["payload"]["configuration"]
    report = audit_article(content["article"], content["metadata"], shared["payload"]["products"], config["site_url"])
    report["errors"].extend(unsafe_encoded_links(content))
    if content["metadata"].get("language") != selection["language"]:
        report["errors"].append("metadata.language must match the selected edition.")
    unique = audit_unique_metadata(root, output_path(root, draft_folder(selection)), content["metadata"])
    report["errors"].extend(unique["errors"] + v2_uniqueness(root, selection, content["metadata"]))
    report["warnings"].extend(unique["warnings"])
    report["passed"] = not report["errors"]
    return report


def draft_drift(root, selection, shared, record):
    try:
        content = read_draft(root, selection, shared)
    except (OSError, ValueError) as error:
        return [f"Editable draft is unavailable or invalid: {error}"]
    if digest_json(content) != record["payload"]["draft_fingerprint"]:
        return ["Editable language draft changed; submit and review its new immutable version."]
    return []


def edition_state(root, selection):
    history = edition_history(root, selection)
    if not history:
        raise ValueError("Submit this language draft before requesting an article review.")
    record = history[-1]
    latest_shared = current_shared(root, selection)
    shared = next(entry for entry in shared_history(root, selection) if entry["version"] == record["payload"]["shared_version"])
    content = edition_content(root, record)
    current = shared_inputs(root, selection)
    alternates, issues = locale_destinations(root, selection)
    issues.extend(current["issues"])
    if shared["payload"] != current or shared["version"] != latest_shared["version"]:
        issues.append("Shared brief dependencies changed; explicitly refresh, then submit both affected editions.")
    issues.extend(draft_drift(root, selection, latest_shared, record))
    audit = audit_content(root, selection, shared, content)
    issues.extend(audit["errors"])
    return {"subject_version": record["version"], "content_fingerprint": record["content_fingerprint"],
            "shared_version": shared["version"], "current_shared_version": latest_shared["version"], "shared_fingerprint": digest_json(current),
            "content": content, "alternate_urls": alternates, "issues": list(dict.fromkeys(issues))}


def audit_edition(root, selection):
    shared = current_shared(root, selection)
    content = read_draft(root, selection, shared)
    report = audit_content(root, selection, shared, content)
    _, destinations = locale_destinations(root, selection)
    report["errors"].extend(destinations)
    if shared["payload"] != shared_inputs(root, selection):
        report["errors"].append("Shared brief is stale; inspect and adopt changed inputs with brief --refresh.")
    report["passed"] = not report["errors"]
    return {**selection, **report, "production_ready": False}
