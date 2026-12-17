"""Local bilingual exports with exact reviewed media and recoverable publication."""
from pathlib import Path
from tempfile import TemporaryDirectory

from ..editorial import manifest_files
from ..storage import digest_bytes, digest_json
from .article_inputs import LANGUAGES, article_folder, article_scope, language_selection
from .article_pages import article_html, state_shared, verify_presentation
from .article_reviews import current_state, decision_history, decision_status, stored_review
from .artistic_store import committed_records, pending_records, publish_version
from .blockers import EditorialConflictError
from .store import immutable_bytes, json_bytes, mutation_lock, output_path, read_document, relative_path, rooted_path
from .validation import object_fields


def export_request(root, selection):
    editions = {}
    for language in LANGUAGES:
        edition = language_selection(selection, language)
        state = current_state(root, edition)
        history = decision_history(root, edition)
        if state["issues"] or decision_status(state, history) != "approved":
            raise EditorialConflictError(f"Bilingual export requires current {language} approval and unchanged drafts/dependencies: " + " ".join(state["issues"]),
                                diagnostic_code="BILINGUAL_APPROVAL_REQUIRED", stage="article", actor="owner", category="review",
                                identity=edition,
                                remedy="Inspect current upstream inputs and independently approve both exact submitted language editions before exporting.")
        decision = history[-1]
        view = stored_review(root, edition, decision["payload"]["review_hash"])
        if view["state"] != state:
            raise ValueError("Approved article review is stale.")
        editions[language] = {"subject_version": state["subject_version"], "state_hash": digest_json(state),
                              "decision_id": decision["version"], "review_hash": decision["payload"]["review_hash"],
                              "presentation": view["presentation"]}
    return {"selection": selection, "editions": editions}


def verify_package(root, selection, payload):
    object_fields(payload, ("request", "package_path", "files"), "article export")
    if payload["request"]["selection"] != selection:
        raise ValueError("Bilingual export selection differs from its history.")
    folder = rooted_path(root, payload["package_path"])
    expected = output_path(root, article_folder(selection) / "exports" / "packages" / digest_json(payload["request"]))
    if folder != expected or not isinstance(payload["files"], dict):
        raise ValueError("Bilingual export path or manifest is invalid.")
    for filename, fingerprint in payload["files"].items():
        path = rooted_path(root, Path(payload["package_path"]) / filename)
        if not path.is_relative_to(folder) or path.stat().st_nlink > 1 or digest_bytes(path.read_bytes()) != fingerprint:
            raise ValueError("Existing bilingual export was modified or is missing; preserve it for investigation.")
    if manifest_files(folder) != payload["files"]:
        raise ValueError("Bilingual export file inventory was modified.")
    manifest = read_document(folder / "manifest.json")
    if manifest != payload:
        raise ValueError("Bilingual export manifest was modified.")
    return folder


def validate_exports(root, selection, history):
    for record in history:
        payload = record["payload"]
        if digest_json(payload["request"]) != record["content_fingerprint"] or record["request_fingerprint"] != record["content_fingerprint"]:
            raise ValueError("Bilingual export request fingerprint is invalid.")
        verify_package(root, selection, payload)


def export_history(root, selection):
    history = committed_records(root, article_scope(selection, "exports"))
    validate_exports(root, selection, history)
    return history


def copy_reviewed_edition(root, edition, request, destination):
    review = stored_review(root, edition, request["review_hash"])
    source = verify_presentation(root, edition, review["presentation"])
    for filename in review["presentation"]["files"]:
        path = destination / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((source / filename).read_bytes())
    shared = state_shared(root, edition, review["state"])
    media = read_document(source / "media.json")
    destination.joinpath("article.html").write_bytes(article_html(review["state"], shared, media, "public").encode("utf-8"))


def save_package(root, selection, requested):
    relative = article_folder(selection) / "exports" / "packages" / digest_json(requested)
    with TemporaryDirectory(prefix=".export-", dir=output_path(root, article_folder(selection))) as staging:
        package = Path(staging)
        for language in LANGUAGES:
            copy_reviewed_edition(root, language_selection(selection, language), requested["editions"][language], package / language)
        files = manifest_files(package)
        payload = {"request": requested, "package_path": relative_path(root, output_path(root, relative)), "files": files}
        for filename in files:
            immutable_bytes(root, relative / filename, (package / filename).read_bytes())
        immutable_bytes(root, relative / "manifest.json", json_bytes(payload))
    return payload


def pending_export(root, selection, requested):
    path = output_path(root, article_folder(selection) / "exports" / "pending.json")
    if path.exists() and read_document(path) != requested:
        raise ValueError("A bilingual export awaits completion; retry its exact original approved editions and inputs.")
    immutable_bytes(root, article_folder(selection) / "exports" / "pending.json", json_bytes(requested))
    return path


def export_response(root, selection, record, repeated):
    folder = verify_package(root, selection, record["payload"])
    return {**selection, "export_version": record["version"], "export_path": relative_path(root, folder),
            "manifest_path": relative_path(root, folder / "manifest.json"), "record_path": record["record_path"],
            "idempotent": repeated, "publication": "Local export only; no upload or publication occurred.", "production_ready": False}


def export_articles(root, selection):
    with mutation_lock(root):
        requested = export_request(root, selection)
        scope = article_scope(selection, "exports")
        history, pending = pending_records(root, scope)
        validate_exports(root, selection, history + ([pending] if pending else []))
        intent = pending_export(root, selection, requested)
        repeated = next((record for record in history if record["content_fingerprint"] == digest_json(requested)), None)
        if repeated and pending is None:
            intent.unlink()
            return export_response(root, selection, repeated, True)
        payload = save_package(root, selection, requested)
        if export_request(root, selection) != requested:
            raise ValueError("Article inputs changed during export; original request remains pending.")
        fingerprint = digest_json(requested)
        record, repeated = publish_version(root, scope, {"content_fingerprint": fingerprint,
                            "request_fingerprint": fingerprint, "payload": payload})
        verify_package(root, selection, payload)
        intent.unlink()
        return export_response(root, selection, record, repeated)
