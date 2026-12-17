from pathlib import Path

from ..storage import digest_bytes, digest_json, identifier
from .artistic_candidates import candidate_history, candidate_state, provisional_facts
from .artistic_pages import comparison_page, review_page
from .artistic_store import committed_records, pending_records, publish_version
from .review_context import review_context
from .store import (decoded_document, immutable_bytes, json_bytes, mutation_lock, output_path, read_document,
                    relative_path, rooted_path, snapshot, verified_snapshot)
from .validation import content_hash, envelope, nonempty_text, object_fields


DECISION_FIELDS = ("batch", "candidate_id", "decision", "review_hash", "candidate_version",
                   "content_fingerprint", "reviewer", "evidence")


def creative_scope(batch, candidate_id):
    return Path(identifier(batch)) / "creative" / "decisions" / identifier(candidate_id), "creative-decision"


def review_folder(batch, candidate_id, review_hash):
    return Path(identifier(batch)) / "creative" / "reviews" / identifier(candidate_id) / content_hash(review_hash, "creative review hash")


def stored_creative_review(context, candidate_id, review_hash):
    folder = review_folder(context.batch, candidate_id, review_hash)
    manifest = object_fields(read_document(output_path(context.root, folder / "review.json")), ("view", "html_sha256"), "creative review manifest")
    view = manifest["view"]
    if digest_json(view) != review_hash or view["batch"] != context.batch or view["candidate_id"] != candidate_id:
        raise ValueError("Creative review integrity failure or mismatched candidate.")
    if digest_bytes(output_path(context.root, folder / "review.html").read_bytes()) != manifest["html_sha256"]:
        raise ValueError("Creative review page was modified.")
    candidates = candidate_history(context, candidate_id)
    match = next((record for record in candidates if record["version"] == view["candidate_version"]), None)
    if match is None or match["content_fingerprint"] != view["content_fingerprint"] or match["payload"]["candidate"] != view["candidate"]:
        raise ValueError("Creative review does not match its immutable candidate version.")
    for reference in view["images"].values():
        verified_snapshot(context.root, reference)
    return view


def validate_creative_history(context, candidate_id, history):
    requests = set()
    for index, record in enumerate(history):
        decision = object_fields(record["payload"], DECISION_FIELDS, "creative decision")
        if decision["batch"] != context.batch or decision["candidate_id"] != candidate_id:
            raise ValueError("Creative decision belongs to another candidate.")
        if decision["decision"] not in ("approve", "reject", "request-changes"):
            raise ValueError("Invalid creative decision outcome.")
        for field in ("reviewer", "evidence"):
            nonempty_text(decision[field], f"creative decision.{field}")
        request = {field: content for field, content in decision.items() if field not in ("candidate_version", "content_fingerprint")}
        if (digest_json(decision) != record["content_fingerprint"] or record["request_fingerprint"] in requests
                or digest_json(request) != record["request_fingerprint"]):
            raise ValueError("Creative decision fingerprint or request history is invalid.")
        view = stored_creative_review(context, candidate_id, decision["review_hash"])
        if (view["history"] != history[:index] or view["candidate_version"] != decision["candidate_version"]
                or view["content_fingerprint"] != decision["content_fingerprint"]):
            raise ValueError("Creative decision did not review its predecessor and exact selected content.")
        if decision["decision"] == "approve" and (view["can_approve"] is not True or view["issues"]):
            raise ValueError("Creative decision claims approval of incomplete inspection or reasoning.")
        requests.add(record["request_fingerprint"])


def creative_history(context, candidate_id):
    history = committed_records(context.root, creative_scope(context.batch, candidate_id))
    validate_creative_history(context, candidate_id, history)
    return history


def creative_status(state, history):
    if not history:
        return "unreviewed"
    latest = history[-1]["payload"]
    if (latest["candidate_version"] != state["candidate_version"] or latest["content_fingerprint"] != state["content_fingerprint"]
            or (latest["decision"] == "approve" and state["issues"])):
        return "stale"
    return {"approve": "approved", "reject": "rejected", "request-changes": "changes_requested"}[latest["decision"]]


def creative_view(context, candidate_id, history):
    state = candidate_state(context, candidate_id)
    return {"schema_version": 2, "kind": "creative-review", "batch": context.batch, **state,
            "source_product": provisional_facts(context, state["candidate"]), "history": history,
            "current_decision": history[-1] if history else None, "decision_status": creative_status(state, history),
            "can_approve": not state["issues"], "production_ready": False}


def save_creative_review(context, view):
    fingerprint = digest_json(view)
    folder = review_folder(context.batch, view["candidate_id"], fingerprint)
    report = review_page(context.root, folder, {**view, "review_hash": fingerprint})
    manifest = {"view": view, "html_sha256": digest_bytes(report)}
    page = immutable_bytes(context.root, folder / "review.html", report)
    record = immutable_bytes(context.root, folder / "review.json", json_bytes(manifest))
    return {**view, "review_hash": fingerprint, "review_path": relative_path(context.root, page),
            "record_path": relative_path(context.root, record)}


def review_creative(root, batch, candidate_id):
    root = Path(root).resolve()
    with mutation_lock(root):
        context = review_context(root, batch)
        return save_creative_review(context, creative_view(context, candidate_id, creative_history(context, candidate_id)))


def creative_request(request):
    if request.decision not in ("approve", "reject", "request-changes"):
        raise ValueError("Creative decision must be approve, reject or request-changes.")
    return {"batch": identifier(request.batch), "candidate_id": identifier(request.candidate_id),
            "decision": request.decision, "review_hash": content_hash(request.expected_hash, "expected creative review hash"),
            "reviewer": nonempty_text(request.reviewer, "creative reviewer").strip(),
            "evidence": nonempty_text(request.evidence, "creative evidence/feedback").strip()}


def creative_response(view, record, history, repeated):
    active = history[-1]["version"] == record["version"] and creative_status(view, history) in (
        "approved", "rejected", "changes_requested")
    return {**record, **record["payload"], "decision_id": record["version"], "idempotent": repeated,
            "active": active, "history": history, "current_decision": history[-1], "production_ready": False}


def decide_creative(root, request):
    root = Path(root).resolve()
    requested = creative_request(request)
    scope = creative_scope(requested["batch"], requested["candidate_id"])
    with mutation_lock(root):
        context = review_context(root, requested["batch"])
        history, pending = pending_records(root, scope)
        validate_creative_history(context, requested["candidate_id"], history + ([pending] if pending else []))
        view = creative_view(context, requested["candidate_id"], history)
        repeated = next((record for record in history if record["request_fingerprint"] == digest_json(requested)), None)
        if repeated and pending is None:
            return creative_response(view, repeated, history, True)
        shown = stored_creative_review(context, requested["candidate_id"], requested["review_hash"])
        if digest_json(view) != requested["review_hash"] or shown != view:
            raise ValueError("Stale creative review: show the current candidate, inspections and decision before deciding.")
        if requested["decision"] == "approve" and not view["can_approve"]:
            raise ValueError("Creative approval blocked: " + " ".join(view["issues"]))
        if creative_view(review_context(root, context.batch), requested["candidate_id"], history) != view:
            raise ValueError("Creative inputs changed during the decision; review again.")
        payload = {**requested, "candidate_version": view["candidate_version"], "content_fingerprint": view["content_fingerprint"]}
        proposed = {"content_fingerprint": digest_json(payload), "request_fingerprint": digest_json(requested), "payload": payload}
        record, repeated = publish_version(root, scope, proposed)
        return creative_response(view, record, history + [record], repeated)


def shortlist_shape(manifest, batch):
    object_fields(manifest, ("schema_version", "kind", "batch", "title", "reason", "candidates"), "creative shortlist")
    envelope(manifest, "creative-shortlist")
    if manifest["batch"] != batch or not isinstance(manifest["candidates"], list) or not 2 <= len(manifest["candidates"]) <= 6:
        raise ValueError("A creative shortlist requires this batch and 2–6 alternatives.")
    for field in ("title", "reason"):
        nonempty_text(manifest[field], f"shortlist.{field}")
    for candidate_id in manifest["candidates"]:
        identifier(candidate_id)
    if len(set(manifest["candidates"])) != len(manifest["candidates"]):
        raise ValueError("A creative shortlist requires distinct candidate IDs.")


def compare_candidates(root, batch, relative):
    root = Path(root).resolve()
    with mutation_lock(root):
        path = rooted_path(root, relative)
        if path.suffix.lower() != ".json":
            raise ValueError("Creative comparison requires a workspace-relative JSON shortlist.")
        raw = path.read_bytes()
        manifest = decoded_document(raw, path.name)
        shortlist_shape(manifest, batch)
        context = review_context(root, batch)
        views = [creative_view(context, candidate_id, creative_history(context, candidate_id)) for candidate_id in manifest["candidates"]]
        ideas = [(view["candidate"]["curation"]["idea"] or "").strip().casefold() for view in views]
        if len(set(ideas)) != len(ideas) or any(not idea for idea in ideas):
            raise ValueError("A shortlist needs distinct agent-authored artistic ideas; repeated labels are not alternatives.")
        reviews = [save_creative_review(context, view) for view in views]
        origin = {"path": relative_path(root, path), **snapshot(root, raw)}
        return save_comparison(context, manifest, reviews, origin)


def save_comparison(context, manifest, reviews, origin):
    content = {"shortlist": manifest, "origin": origin,
               "reviews": [{"candidate_id": view["candidate_id"], "review_hash": view["review_hash"]} for view in reviews]}
    fingerprint = digest_json(content)
    folder = Path(context.batch) / "creative" / "comparisons" / fingerprint
    report = comparison_page(context.root, folder, manifest, reviews)
    record = {**content, "html_sha256": digest_bytes(report)}
    page = immutable_bytes(context.root, folder / "comparison.html", report)
    document = immutable_bytes(context.root, folder / "comparison.json", json_bytes(record))
    return {"schema_version": 2, "kind": "creative-comparison", "batch": context.batch,
            "comparison_hash": fingerprint, "comparison_path": relative_path(context.root, page),
            "record_path": relative_path(context.root, document),
            "candidates": [{field: view[field] for field in ("candidate_id", "candidate_version", "review_hash", "review_path", "can_approve", "decision_status")} for view in reviews],
            "production_ready": False}
