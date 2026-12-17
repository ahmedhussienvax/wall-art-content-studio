"""Fingerprint-bound read-only handoffs and current operating prerequisites."""
from pathlib import Path

from ..storage import digest_json, identifier
from .automation_review import list_reviews
from .automation_store import jobs
from .migration import migration_details
from .transfer_store import (
    DEFAULT_LIMITS,
    direct,
    file_record,
    fingerprint,
    inventory,
    read_manifest,
    require,
    save_document,
    separate,
)


def executing_code_fingerprint():
    root = Path(__file__).resolve().parents[2]
    record = inventory(root / "framzia", DEFAULT_LIMITS)
    files = {"framzia/" + name: entry for name, entry in record["files"].items() if name.endswith(".py") or name.startswith("v2/app/")}
    files["workflow.py"] = file_record(root / "workflow.py", DEFAULT_LIMITS["max_bytes"])
    return digest_json(files)


def handoff_record(root, batch):
    root, batch = direct(root), identifier(batch)
    before = inventory(root, DEFAULT_LIMITS)
    assessment = migration_details(root, batch)
    queue = [{field: job[field] for field in ("job_id", "batch", "kind", "state", "event_version", "message")}
             for job in jobs(root) if job["batch"] == batch]
    reviews = list_reviews(root, batch) if assessment["prepared_revision"] else []
    report = {"schema_version": 2, "kind": "agent-handoff", "batch": batch, "workspace_fingerprint": fingerprint(before),
              "code_fingerprint": executing_code_fingerprint(), "migration": assessment, "queue": queue, "reviews": reviews,
              "saved_references": {name: record for name, record in before["files"].items()
                                   if name.startswith((f"work/v2/{batch}/", f"work/{batch}/")) and name.endswith("/current.json")},
              "next_commands": assessment["next_commands"], "production_ready": False, "new_approvals": 0,
              "notice": "Verify against current workspace before taking an action. Saved text never grants consent or runtime authority."}
    require(inventory(root, DEFAULT_LIMITS) == before, "Workspace changed during handoff assessment.")
    return {**report, "content_hash": digest_json(report)}


def create_handoff(root, batch, output):
    root, output = direct(root), direct(output)
    separate(root, output)
    report = handoff_record(root, batch)
    save_document(output, report)
    return {"passed": True, "path": str(output), "content_hash": report["content_hash"], "production_ready": False}


def verify_handoff(root, artifact):
    saved = read_manifest(artifact)
    require(saved.get("schema_version") == 2 and saved.get("kind") == "agent-handoff", "Invalid handoff envelope.")
    require(saved.get("content_hash") == digest_json({key: entry for key, entry in saved.items() if key != "content_hash"}),
            "Handoff content hash mismatch.")
    current = handoff_record(root, saved["batch"])
    require(saved == current, "Handoff is stale or has untrusted changed content; create a fresh handoff.")
    return {"passed": True, "kind": "handoff-verification", "content_hash": saved["content_hash"],
            "workspace_fingerprint": saved["workspace_fingerprint"], "next_commands": current["next_commands"],
            "production_ready": False, "new_approvals": 0}
