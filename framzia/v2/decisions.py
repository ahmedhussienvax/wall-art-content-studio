from datetime import datetime
from pathlib import Path
import re

from ..storage import digest_json, identifier, timestamp
from .review_artifacts import stored_review
from .store import immutable_bytes, json_bytes, output_path, read_document, relative_path, update_document
from .validation import content_hash, envelope, nonempty_text, object_fields


DECISIONS = ("approve", "reject", "request-changes")
DECISION_FIELDS = ("schema_version", "kind", "batch", "stage", "identity", "sequence", "previous_decision",
                   "request_id", "decision", "review_hash", "content_fingerprint", "candidate_version",
                   "reviewer", "evidence", "reviewed_at")


def decision_folder(scope):
    batch, stage, identity = scope
    if stage not in ("source", "product"):
        raise ValueError("Decision stage must be source or product.")
    return Path(identifier(batch)) / "decisions" / stage / content_hash(identity, "decision photo identity")


def decision_request(request):
    if request.decision not in DECISIONS:
        raise ValueError("Decision must be approve, reject or request-changes.")
    return {"batch": identifier(request.batch), "stage": request.stage,
            "identity": content_hash(request.identity, "decision source-photo identity"), "decision": request.decision,
            "expected_hash": content_hash(request.expected_hash, "exact expected review hash"),
            "reviewer": nonempty_text(request.reviewer, "reviewer").strip(),
            "evidence": nonempty_text(request.evidence, "decision evidence/feedback").strip()}


def request_fingerprint(record):
    return digest_json({"batch": record["batch"], "stage": record["stage"], "identity": record["identity"],
                        "decision": record["decision"], "expected_hash": record["review_hash"],
                        "reviewer": record["reviewer"], "evidence": record["evidence"]})


def decision_shape(record, scope):
    object_fields(record, DECISION_FIELDS, "V2 decision record")
    envelope(record, "review-decision")
    if (record["batch"], record["stage"], record["identity"]) != scope or record["decision"] not in DECISIONS:
        raise ValueError("V2 decision has an invalid scope or outcome.")
    if type(record["sequence"]) is not int or record["sequence"] < 1:
        raise ValueError("V2 decision sequence must be a positive integer.")
    for field in ("request_id", "review_hash", "content_fingerprint"):
        content_hash(record[field], f"decision.{field}")
    for field in ("reviewer", "evidence", "reviewed_at"):
        nonempty_text(record[field], f"decision.{field}")
    try:
        reviewed = datetime.fromisoformat(record["reviewed_at"])
    except ValueError as error:
        raise ValueError("Decision reviewed_at must be an ISO date and time.") from error
    if reviewed.tzinfo is None or request_fingerprint(record) != record["request_id"]:
        raise ValueError("V2 decision timestamp or request fingerprint is invalid.")


def decision_records(root, scope):
    folder = output_path(root, decision_folder(scope))
    if not folder.exists():
        return []
    history, requests = [], set()
    for path in sorted(folder.glob("*.json")):
        if path.name == "current.json":
            continue
        match = re.fullmatch(r"(\d{8})-([0-9a-f]{64})\.json", path.name)
        if not match:
            raise ValueError("Unexpected or malformed decision record; history cannot be trusted.")
        path = output_path(root, decision_folder(scope) / path.name)
        record = read_document(path)
        decision_shape(record, scope)
        fingerprint = digest_json(record)
        if fingerprint != match[2] or int(match[1]) != record["sequence"]:
            raise ValueError("Decision integrity failure; immutable history was modified.")
        validate_history_entry(root, scope, record, history)
        if record["request_id"] in requests:
            raise ValueError("Duplicate request in decision history.")
        requests.add(record["request_id"])
        history.append({**record, "decision_id": fingerprint, "record_path": relative_path(root, path)})
    return history


def committed_head(root, scope):
    path = output_path(root, decision_folder(scope) / "current.json")
    if not path.exists():
        return None
    head = object_fields(read_document(path), ("decision_id", "sequence"), "committed decision head")
    content_hash(head["decision_id"], "committed decision identity")
    if type(head["sequence"]) is not int or head["sequence"] < 1:
        raise ValueError("Committed decision sequence must be a positive integer.")
    return head


def history_head(history):
    return {field: history[-1][field] for field in ("decision_id", "sequence")} if history else None


def decision_history(root, scope):
    history = decision_records(root, scope)
    if committed_head(root, scope) != history_head(history):
        raise ValueError("Decision history has a missing, stale or incomplete committed head; readiness is blocked.")
    return history


def requested_history(root, request):
    scope = (request["batch"], request["stage"], request["identity"])
    history = decision_records(root, scope)
    head = committed_head(root, scope)
    if head == history_head(history):
        return history, None
    if (history and head == history_head(history[:-1])
            and history[-1]["request_id"] == digest_json(request)):
        return history[:-1], history[-1]
    raise ValueError("Decision publication is incomplete or the committed head was changed; retry only the exact interrupted request.")


def publish_decision(root, record):
    scope = (record["batch"], record["stage"], record["identity"])
    update_document(root, decision_folder(scope) / "current.json",
                    {field: record[field] for field in ("decision_id", "sequence")})


def validate_history_entry(root, scope, record, history):
    previous = history[-1] if history else None
    if record["sequence"] != len(history) + 1 or record["previous_decision"] != (previous["decision_id"] if previous else None):
        raise ValueError("Decision history is incomplete, reordered or has a stale predecessor.")
    view = stored_review(root, scope, record["review_hash"])
    if view["current_decision"] != previous or view["history"] != history:
        raise ValueError("Decision did not review the preceding decision state.")
    if any(record[field] != view[field] for field in ("content_fingerprint", "candidate_version")):
        raise ValueError("Decision does not match the displayed selected-content version.")
    if record["decision"] == "approve" and (view["can_approve"] is not True or view["issues"]):
        raise ValueError("Decision claims approval of an incomplete or blocked review.")


def append_decision(root, request, view, history):
    scope = (request["batch"], request["stage"], request["identity"])
    record = {"schema_version": 2, "kind": "review-decision", "batch": request["batch"], "stage": request["stage"],
              "identity": request["identity"], "sequence": len(history) + 1,
              "previous_decision": history[-1]["decision_id"] if history else None,
              "request_id": digest_json(request), "decision": request["decision"],
              "review_hash": request["expected_hash"], "content_fingerprint": view["content_fingerprint"],
              "candidate_version": view["candidate_version"], "reviewer": request["reviewer"],
              "evidence": request["evidence"], "reviewed_at": timestamp()}
    fingerprint = digest_json(record)
    path = immutable_bytes(root, decision_folder(scope) / f"{record['sequence']:08d}-{fingerprint}.json", json_bytes(record))
    published = {**record, "decision_id": fingerprint, "record_path": relative_path(root, path)}
    publish_decision(root, published)
    return published
