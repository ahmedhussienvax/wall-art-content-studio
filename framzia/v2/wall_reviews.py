from pathlib import Path

from ..storage import digest_bytes, digest_json, identifier
from .artistic_store import committed_records, pending_records, publish_version
from .review_context import review_context
from .store import immutable_bytes, json_bytes, mutation_lock, output_path, read_document, relative_path
from .validation import content_hash, nonempty_text, object_fields
from .wall_pages import wall_review_page
from .wall_templates import template_history, template_state, verified_artifacts


DECISION_FIELDS = ("batch", "stage", "template_id", "candidate_id", "decision", "review_hash", "reviewer", "evidence",
                   "subject_version", "state_hash")


def wall_selection(request, stage):
    return {"batch": identifier(request.batch), "stage": stage, "template_id": identifier(request.template_id),
            "candidate_id": identifier(request.candidate_id) if stage == "mockup" else None}


def decision_scope(selection):
    folder = Path(selection["batch"]) / "wall-decisions" / selection["stage"]
    if selection["candidate_id"]:
        folder /= selection["candidate_id"]
    return folder / selection["template_id"], f"wall-{selection['stage']}-decision"


def wall_review_folder(selection, fingerprint):
    return decision_scope(selection)[0] / "reviews" / content_hash(fingerprint, "wall review hash")


def wall_state(context, selection):
    if selection["stage"] == "template":
        return template_state(context, selection["template_id"])
    from .wall_mockups import mockup_state
    return mockup_state(context, selection["candidate_id"], selection["template_id"])


def wall_history_versions(context, selection):
    if selection["stage"] == "template":
        return template_history(context.root, context.batch, selection["template_id"])
    from .wall_mockups import mockup_history
    return mockup_history(context, selection["candidate_id"], selection["template_id"])


def stored_wall_review(context, selection, fingerprint):
    folder = wall_review_folder(selection, fingerprint)
    manifest = object_fields(read_document(output_path(context.root, folder / "review.json")), ("view", "html_sha256"), "wall review manifest")
    view = manifest["view"]
    if digest_json(view) != fingerprint or any(view[field] != selected for field, selected in selection.items()):
        raise ValueError("Wall review content identity or selection mismatch.")
    if digest_bytes(output_path(context.root, folder / "review.html").read_bytes()) != manifest["html_sha256"]:
        raise ValueError("Wall review HTML was modified.")
    versions = wall_history_versions(context, selection)
    match = next((record for record in versions if record["version"] == view["subject_version"]), None)
    if match is None or match["content_fingerprint"] != view["content_fingerprint"]:
        raise ValueError("Wall review subject version is missing or differs from committed history.")
    if any(view[field] != payload for field, payload in match["payload"].items()):
        raise ValueError("Wall review does not match its exact immutable render or template.")
    verified_artifacts(context.root, view["artifacts"])
    return view


def validate_wall_decisions(context, selection, history):
    requests = set()
    for index, record in enumerate(history):
        decision = object_fields(record["payload"], DECISION_FIELDS, "wall decision")
        if any(decision[field] != selected for field, selected in selection.items()):
            raise ValueError("Wall decision belongs to another selected subject.")
        if decision["decision"] not in ("approve", "reject", "request-changes"):
            raise ValueError("Invalid wall decision outcome.")
        for field in ("reviewer", "evidence"):
            nonempty_text(decision[field], f"wall decision.{field}")
        requested = {field: content for field, content in decision.items() if field not in ("subject_version", "state_hash")}
        if (digest_json(decision) != record["content_fingerprint"] or digest_json(requested) != record["request_fingerprint"]
                or record["request_fingerprint"] in requests):
            raise ValueError("Wall decision fingerprint or duplicate request integrity failure.")
        view = stored_wall_review(context, selection, decision["review_hash"])
        if (view["history"] != history[:index] or view["subject_version"] != decision["subject_version"]
                or view["state_hash"] != decision["state_hash"]):
            raise ValueError("Wall decision did not review its exact version and predecessor history.")
        if decision["decision"] == "approve" and (view["can_approve"] is not True or view["issues"]):
            raise ValueError("Wall decision claims approval despite recorded prerequisite blockers.")
        requests.add(record["request_fingerprint"])


def wall_decision_history(context, selection):
    history = committed_records(context.root, decision_scope(selection))
    validate_wall_decisions(context, selection, history)
    return history


def wall_decision_status(state, history):
    if not history:
        return "unreviewed"
    decision = history[-1]["payload"]
    if decision["subject_version"] != state["subject_version"] or decision["state_hash"] != digest_json(state):
        return "stale"
    return {"approve": "approved", "reject": "rejected", "request-changes": "changes_requested"}[decision["decision"]]


def template_authority(context, template_id):
    selection = {"batch": context.batch, "stage": "template", "template_id": template_id, "candidate_id": None}
    state = template_state(context, template_id)
    history = wall_decision_history(context, selection)
    return {"template_version": state["template_version"], "decision_id": history[-1]["version"] if history else None,
            "decision_status": wall_decision_status(state, history)}


def wall_view(context, selection, history):
    state = wall_state(context, selection)
    return {"schema_version": 2, "kind": f"wall-{selection['stage']}-review", **selection, **state,
            "state_hash": digest_json(state), "history": history, "current_decision": history[-1] if history else None,
            "decision_status": wall_decision_status(state, history), "can_approve": not state["issues"],
            "production_ready": False}


def save_wall_review(context, selection, view):
    fingerprint = digest_json(view)
    folder = wall_review_folder(selection, fingerprint)
    page_bytes = wall_review_page(context.root, folder, {**view, "review_hash": fingerprint})
    page = immutable_bytes(context.root, folder / "review.html", page_bytes)
    manifest = immutable_bytes(context.root, folder / "review.json", json_bytes({"view": view, "html_sha256": digest_bytes(page_bytes)}))
    return {**view, "review_hash": fingerprint, "review_path": relative_path(context.root, page),
            "record_path": relative_path(context.root, manifest)}


def review_wall(root, selection):
    root = Path(root).resolve()
    with mutation_lock(root):
        context = review_context(root, selection["batch"])
        history = wall_decision_history(context, selection)
        return save_wall_review(context, selection, wall_view(context, selection, history))


def wall_request(request, selection):
    if request.decision not in ("approve", "reject", "request-changes"):
        raise ValueError("Wall decision must be approve, reject or request-changes.")
    return {**selection, "decision": request.decision, "review_hash": content_hash(request.expected_hash, "expected wall review hash"),
            "reviewer": nonempty_text(request.reviewer, "wall reviewer").strip(),
            "evidence": nonempty_text(request.evidence, "wall evidence/feedback").strip()}


def wall_decision_response(view, record, history, repeated):
    active = history[-1]["version"] == record["version"] and history[-1]["payload"]["state_hash"] == view["state_hash"]
    return {**record, **record["payload"], "decision_id": record["version"], "idempotent": repeated,
            "active": active, "history": history, "current_decision": history[-1], "production_ready": False}


def decide_wall(root, request, selection):
    root = Path(root).resolve()
    requested = wall_request(request, selection)
    scope = decision_scope(selection)
    with mutation_lock(root):
        context = review_context(root, selection["batch"])
        history, pending = pending_records(root, scope)
        validate_wall_decisions(context, selection, history + ([pending] if pending else []))
        view = wall_view(context, selection, history)
        repeated = next((record for record in history if record["request_fingerprint"] == digest_json(requested)), None)
        if repeated and pending is None:
            return wall_decision_response(view, repeated, history, True)
        shown = stored_wall_review(context, selection, requested["review_hash"])
        if digest_json(view) != requested["review_hash"] or shown != view:
            raise ValueError("Stale wall review: show the current exact template/render, dependencies and feedback before deciding.")
        if requested["decision"] == "approve" and not view["can_approve"]:
            raise ValueError("Wall approval blocked: " + " ".join(view["issues"]))
        if wall_view(review_context(root, context.batch), selection, history) != view:
            raise ValueError("Selected wall inputs changed during the decision; review again.")
        payload = {**requested, "subject_version": view["subject_version"], "state_hash": view["state_hash"]}
        proposed = {"content_fingerprint": digest_json(payload), "request_fingerprint": digest_json(requested), "payload": payload}
        record, repeated = publish_version(root, scope, proposed)
        return wall_decision_response(view, record, history + [record], repeated)
