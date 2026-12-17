"""Exact-language decisions bound to submitted text, rendered bytes and history."""
from pathlib import Path

from ..storage import digest_json
from .article_inputs import (
    LANGUAGES,
    article_folder,
    article_output_contract,
    article_scope,
    language_selection,
)
from .article_pages import review_page, save_presentation, verify_presentation
from .article_versions import edition_content, edition_history, edition_state
from .artistic_store import committed_records, pending_records, publish_version
from .store import (
    immutable_bytes,
    json_bytes,
    mutation_lock,
    output_path,
    read_document,
    relative_path,
)
from .validation import content_hash, envelope, nonempty_text, object_fields

DECISION_FIELDS = ("selection", "decision", "review_hash", "reviewer", "evidence", "subject_version", "state_hash")


def decision_scope(selection):
    return article_scope(selection, "decisions/" + selection["language"])


def review_folder(selection, fingerprint):
    return article_folder(selection) / "reviews" / selection["language"] / content_hash(fingerprint, "article review hash")


def current_state(root, selection):
    return {**edition_state(root, selection), "output_contract": article_output_contract()}


def decision_status(state, history):
    if not history:
        return "unreviewed"
    current = history[-1]["payload"]
    if current["subject_version"] != state["subject_version"] or current["state_hash"] != digest_json(state):
        return "stale"
    return {"approve": "approved", "reject": "rejected", "request-changes": "changes_requested"}[current["decision"]]


def stored_review(root, selection, fingerprint):
    view = read_document(output_path(root, review_folder(selection, fingerprint) / "review.json"))
    object_fields(view, ("schema_version", "kind", "selection", "state", "state_hash", "history", "presentation",
                         "can_approve", "issues", "decision_status", "production_ready"), "article review")
    envelope(view, "article-review")
    if view["selection"] != selection or digest_json(view) != fingerprint or digest_json(view["state"]) != view["state_hash"]:
        raise ValueError("Article review identity or content hash was modified.")
    versions = edition_history(root, selection)
    record = next((record for record in versions if record["version"] == view["state"]["subject_version"]), None)
    if record is None or view["state"]["content"] != edition_content(root, record):
        raise ValueError("Article review no longer matches its exact submitted edition.")
    if view["state"]["content_fingerprint"] != record["content_fingerprint"] or view["state"]["shared_version"] != record["payload"]["shared_version"]:
        raise ValueError("Article review's selected immutable version differs from history.")
    if view["issues"] != view["state"]["issues"] or view["can_approve"] is not (not view["issues"]):
        raise ValueError("Article review eligibility differs from its saved blockers.")
    folder = review_folder(selection, fingerprint)
    if output_path(root, folder / "review.html").read_bytes() != review_page(root, folder, view, fingerprint):
        raise ValueError("Article review page was modified or is missing.")
    verify_presentation(root, selection, view["presentation"])
    return view


def validate_decisions(root, selection, history):
    requests = set()
    for index, record in enumerate(history):
        decision = object_fields(record["payload"], DECISION_FIELDS, "article decision")
        if decision["selection"] != selection or decision["decision"] not in ("approve", "reject", "request-changes"):
            raise ValueError("Article decision has an invalid selection or outcome.")
        for field in ("reviewer", "evidence"):
            nonempty_text(decision[field], "article decision." + field)
        requested = {key: entry for key, entry in decision.items() if key not in ("subject_version", "state_hash")}
        if digest_json(decision) != record["content_fingerprint"] or digest_json(requested) != record["request_fingerprint"] or record["request_fingerprint"] in requests:
            raise ValueError("Article decision fingerprint or duplicate request integrity failure.")
        view = stored_review(root, selection, decision["review_hash"])
        if view["history"] != history[:index] or view["state"]["subject_version"] != decision["subject_version"] or view["state_hash"] != decision["state_hash"]:
            raise ValueError("Article decision did not review its exact version and predecessor history.")
        if decision["decision"] == "approve" and not view["can_approve"]:
            raise ValueError("Article decision claims approval despite recorded blockers.")
        requests.add(record["request_fingerprint"])


def decision_history(root, selection):
    history = committed_records(root, decision_scope(selection))
    validate_decisions(root, selection, history)
    return history


def article_view(root, selection, history):
    state = current_state(root, selection)
    presentation = save_presentation(root, selection, state)
    return {"schema_version": 2, "kind": "article-review", "selection": selection, "state": state,
            "state_hash": digest_json(state), "history": history, "presentation": presentation,
            "decision_status": decision_status(state, history), "can_approve": not state["issues"],
            "issues": state["issues"], "production_ready": False}


def review_response(root, selection, view):
    fingerprint = digest_json(view)
    folder = review_folder(selection, fingerprint)
    page = immutable_bytes(root, folder / "review.html", review_page(root, folder, view, fingerprint))
    path = immutable_bytes(root, folder / "review.json", json_bytes(view))
    return {**selection, **view, "review_hash": fingerprint, "content_hash": fingerprint,
            "subject_version": view["state"]["subject_version"], "record_path": relative_path(root, path),
            "review_path": relative_path(root, page),
            "preview_path": (Path(view["presentation"]["folder"]) / "article.html").as_posix()}


def review_edition(root, selection):
    with mutation_lock(root):
        history = decision_history(root, selection)
        view = article_view(root, selection, history)
        if current_state(root, selection) != view["state"]:
            raise ValueError("Article inputs changed during review; show a new stable preview.")
        return review_response(root, selection, view)


def decision_request(selection, request):
    if request.decision not in ("approve", "reject", "request-changes"):
        raise ValueError("Article decision must be approve, reject or request-changes.")
    return {"selection": selection, "decision": request.decision,
            "review_hash": content_hash(request.expected_hash, "expected article review hash"),
            "reviewer": nonempty_text(request.reviewer, "article reviewer").strip(),
            "evidence": nonempty_text(request.evidence, "article decision evidence").strip()}


def decision_response(state, record, history, repeated):
    active = history[-1]["version"] == record["version"] and record["payload"]["state_hash"] == digest_json(state)
    return {**record, **record["payload"], "decision_id": record["version"], "idempotent": repeated,
            "active": active, "decision_status": decision_status(state, history), "production_ready": False}


def decide_edition(root, selection, request):
    requested = decision_request(selection, request)
    with mutation_lock(root):
        history, pending = pending_records(root, decision_scope(selection))
        validate_decisions(root, selection, history + ([pending] if pending else []))
        state = current_state(root, selection)
        repeated = next((record for record in history if record["request_fingerprint"] == digest_json(requested)), None)
        if repeated and pending is None:
            return decision_response(state, repeated, history, True)
        shown = stored_review(root, selection, requested["review_hash"])
        if shown["history"] != history or shown["state"] != state:
            raise ValueError("Stale article review: show the current exact edition, destinations, dependencies and feedback before deciding.")
        if requested["decision"] == "approve" and not shown["can_approve"]:
            raise ValueError("Article approval blocked: " + " ".join(shown["issues"]))
        if current_state(root, selection) != state:
            raise ValueError("Article inputs changed during decision; review again.")
        payload = {**requested, "subject_version": state["subject_version"], "state_hash": digest_json(state)}
        record, repeated = publish_version(root, decision_scope(selection), {
            "content_fingerprint": digest_json(payload), "request_fingerprint": digest_json(requested), "payload": payload})
        return decision_response(state, record, history + [record], repeated)


def language_status(root, selection):
    try:
        state = current_state(root, selection)
        history = decision_history(root, selection)
        return {"subject_version": state["subject_version"], "state_hash": digest_json(state),
                "decision_status": decision_status(state, history), "issues": state["issues"],
                "can_approve": not state["issues"], "decisions": len(history)}
    except (OSError, ValueError) as error:
        return {"decision_status": "blocked", "issues": [str(error)], "can_approve": False, "decisions": None}


def article_status(root, selection):
    from .article_exports import export_history

    articles = {language: language_status(root, language_selection(selection, language)) for language in LANGUAGES}
    ready = all(edition["decision_status"] == "approved" and not edition["issues"] for edition in articles.values())
    export_issues = []
    try:
        exports = len(export_history(root, selection))
    except (OSError, ValueError) as error:
        exports = None
        export_issues.append(str(error))
    pending = output_path(root, article_folder(selection) / "exports" / "pending.json").exists()
    if pending:
        export_issues.append("A local export request is pending; retry its exact original approved inputs.")
    return {**selection, "articles": articles, "bilingual_export_ready": ready and not export_issues, "editorial_ready": ready,
            "exports": exports, "export_issues": export_issues,
            "production_ready": False, "remaining_stages": ["Real repeated-batch pilot evidence", "Owner acceptance of exact tested operating scope"]}
