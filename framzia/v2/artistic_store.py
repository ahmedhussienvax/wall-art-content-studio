from datetime import datetime
from pathlib import Path
import re

from ..storage import digest_json, timestamp
from .store import immutable_bytes, json_bytes, output_path, read_document, relative_path, update_document
from .validation import content_hash, envelope, nonempty_text, object_fields


RECORD_FIELDS = ("schema_version", "kind", "sequence", "previous_version", "content_fingerprint",
                 "request_fingerprint", "recorded_at", "payload")


def journal_records(root, scope):
    folder, kind = scope
    history = []
    for path in sorted(output_path(root, folder / "versions").glob("*.json")):
        match = re.fullmatch(r"(\d{8})-([0-9a-f]{64})\.json", path.name)
        if not match:
            raise ValueError("Malformed artistic history filename.")
        path = output_path(root, folder / "versions" / path.name)
        record = read_document(path)
        object_fields(record, RECORD_FIELDS, "artistic history record")
        envelope(record, kind)
        previous = history[-1]["version"] if history else None
        if (type(record["sequence"]) is not int or record["sequence"] != len(history) + 1
                or int(match[1]) != record["sequence"] or record["previous_version"] != previous
                or digest_json(record) != match[2]):
            raise ValueError("Artistic history integrity failure: missing, modified or reordered version.")
        for field in ("content_fingerprint", "request_fingerprint"):
            content_hash(record[field], f"artistic record.{field}")
        nonempty_text(record["recorded_at"], "artistic record.recorded_at")
        if datetime.fromisoformat(record["recorded_at"]).tzinfo is None:
            raise ValueError("Artistic history timestamps must include their timezone.")
        if not isinstance(record["payload"], dict):
            raise ValueError("Artistic record payload must be an object.")
        history.append({**record, "version": match[2], "record_path": relative_path(root, path)})
    return history


def journal_head(root, scope):
    path = output_path(root, scope[0] / "current.json")
    if not path.exists():
        return None
    head = object_fields(read_document(path), ("version", "sequence"), "artistic committed head")
    content_hash(head["version"], "artistic committed version")
    if type(head["sequence"]) is not int or head["sequence"] < 1:
        raise ValueError("Artistic committed sequence must be positive.")
    return head


def history_head(history):
    return {field: history[-1][field] for field in ("version", "sequence")} if history else None


def committed_records(root, scope):
    history = journal_records(root, scope)
    if journal_head(root, scope) != history_head(history):
        raise ValueError("Artistic history has a missing, stale or incomplete committed head; review is blocked.")
    return history


def pending_records(root, scope):
    history = journal_records(root, scope)
    head = journal_head(root, scope)
    if head == history_head(history):
        return history, None
    if history and head == history_head(history[:-1]):
        return history[:-1], history[-1]
    raise ValueError("Artistic committed history is incomplete or was changed; preserve its evidence for review.")


def publish_head(root, scope, record):
    update_document(root, scope[0] / "current.json", {field: record[field] for field in ("version", "sequence")})


def publish_version(root, scope, proposed):
    history, pending = pending_records(root, scope)
    if pending:
        if any(pending[field] != proposed[field] for field in ("content_fingerprint", "request_fingerprint", "payload")):
            raise ValueError("An artistic version awaits publication; retry the exact original request and inputs.")
        publish_head(root, scope, pending)
        return pending, True
    if history and history[-1]["content_fingerprint"] == proposed["content_fingerprint"]:
        return history[-1], True
    record = {"schema_version": 2, "kind": scope[1], "sequence": len(history) + 1,
              "previous_version": history[-1]["version"] if history else None,
              "recorded_at": timestamp(), **proposed}
    version = digest_json(record)
    path = immutable_bytes(root, scope[0] / "versions" / f"{record['sequence']:08d}-{version}.json", json_bytes(record))
    saved = {**record, "version": version, "record_path": relative_path(root, path)}
    publish_head(root, scope, saved)
    return saved, False


def journal_ids(root, relative):
    folder = output_path(root, Path(relative))
    return sorted(path.name for path in folder.iterdir() if path.is_dir()) if folder.exists() else []
