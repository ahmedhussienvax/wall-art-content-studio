"""Evidence preparation helper for operator pilot review (Task I13)."""
import json
from pathlib import Path

from ..storage import digest_json, identifier
from .automation_config import runtime_status
from .automation_store import completion_state, jobs
from .handoff import handoff_record, verify_handoff
from .pilot import acceptance_scope_hash
from .readiness import readiness
from .safe_io import atomic_write_text, safe_report_destination
from .snapshots import verify_snapshot
from .transfer_store import direct, read_manifest, require, separate

PILOT_COLLECTION_CHECKLIST = [
    "1. Complete inbox copying and verify input completion marker for all pilot batches.",
    "2. Record exact source/product evidence reviews and approvals without skipping uninspected files.",
    "3. Record candidate selection, room template, and wall mockup approvals.",
    "4. Record bilingual Arabic and English article reviews for each batch.",
    "5. Confirm successful runtime jobs covering observations, candidates, articles (ar and en), and visual checks.",
    "6. Create a snapshot to an external destination outside workspace and verify it.",
    "7. Restore snapshot into a clean separate destination outside workspace, then verify restore completion.",
    "8. Create handoff artifacts outside workspace for each batch and verify against workspace and restored copy.",
    "9. Run pilot evidence preparation to build the immutable operating scope hash and draft outside workspace.",
    "10. Present the calculated operating scope hash and checklist to the owner for explicit decision.",
    "11. Record owner acceptance (reviewer, evidence, reference) into the draft using the exact scope hash.",
]


def build_batch_reference(root, batch_spec, runtime, synthetic_only=False):
    if isinstance(batch_spec, str):
        batch = identifier(batch_spec)
        proposal_path = f"work/v2/{batch}/candidates/proposals.json"
        template_id = None
        job_ids = None
        supplied_candidate_id = None
        supplied_readiness_fp = None
    elif isinstance(batch_spec, dict):
        batch = identifier(batch_spec["batch"])
        proposal_path = batch_spec.get("proposal_path", f"work/v2/{batch}/candidates/proposals.json")
        template_id = batch_spec.get("template_id")
        job_ids = batch_spec.get("job_ids")
        supplied_candidate_id = batch_spec.get("candidate_id")
        supplied_readiness_fp = batch_spec.get("readiness_fingerprint")
    else:
        raise ValueError("Batch reference must be a batch name or dictionary specification.")

    assessment = handoff_record(root, batch)
    prep_rev = assessment["migration"]["prepared_revision"]
    probe_hash = digest_json(runtime.get("probe", {}))

    prop_file = direct(root / proposal_path)
    if prop_file.exists():
        readiness_report = readiness(root, batch, proposal_path, template_id)
        candidate_id = readiness_report["proposal_id"]
        readiness_fingerprint = digest_json(readiness_report)
        if supplied_candidate_id and supplied_candidate_id != candidate_id:
            raise ValueError(
                f"Batch '{batch}' proposal candidate ID '{candidate_id}' does not match expected '{supplied_candidate_id}'."
            )
        if supplied_readiness_fp and supplied_readiness_fp != readiness_fingerprint:
            raise ValueError(
                f"Batch '{batch}' readiness fingerprint mismatch: computed '{readiness_fingerprint}' vs supplied '{supplied_readiness_fp}'."
            )
        if not template_id:
            template_id = readiness_report.get("editorial_status", {}).get("template_id", "default")
    else:
        if not synthetic_only:
            raise FileNotFoundError(f"Proposal file for batch '{batch}' is missing at '{proposal_path}'. Non-synthetic pilot requires actual saved proposals.")
        candidate_id = supplied_candidate_id or "synthetic-candidate"
        readiness_fingerprint = supplied_readiness_fp or "0" * 64
        if not template_id:
            template_id = "default"

    valid_completed_jobs = {
        j["job_id"]: j for j in jobs(root)
        if j.get("batch") == batch and j.get("state") == "completed"
    }
    if job_ids is None:
        job_ids = sorted(valid_completed_jobs.keys())
    else:
        if not isinstance(job_ids, list):
            raise ValueError(f"Batch '{batch}' job_ids must be a list.")
        for jid in job_ids:
            if jid not in valid_completed_jobs:
                raise ValueError(
                    f"Batch '{batch}' specifies nonexistent, unrelated, or incomplete runtime job '{jid}'."
                )
        job_ids = sorted(job_ids)

    return {
        "batch": batch,
        "preparation_revision": prep_rev,
        "candidate_id": candidate_id,
        "template_id": template_id or "default",
        "proposal_path": str(proposal_path).replace("\\", "/"),
        "readiness_fingerprint": readiness_fingerprint,
        "job_ids": job_ids,
        "probe_hash": probe_hash,
    }


def prepare_pilot_evidence(
    root,
    batch_specs,
    destination_path,
    snapshot_path=None,
    restore_destination=None,
    handoff_paths=None,
    description="Local staged pilot execution across verified batches",
    synthetic_only=False,
    allow_overwrite=False,
):
    root = direct(root)
    destination = safe_report_destination(root, destination_path, allow_existing_external=allow_overwrite, allow_existing_scratch=allow_overwrite)

    if not isinstance(batch_specs, list) or len(batch_specs) < 2:
        raise ValueError("Pilot evidence preparation requires at least two distinct batches.")

    raw_names = [identifier(s if isinstance(s, str) else s["batch"]) for s in batch_specs]
    if len(set(raw_names)) != len(raw_names):
        raise ValueError("Pilot evidence requires distinct batches; duplicate batch reference found.")

    runtime = runtime_status(root)
    batch_entries = [build_batch_reference(root, spec, runtime, synthetic_only=synthetic_only) for spec in batch_specs]
    batch_names = [b["batch"] for b in batch_entries]

    primary_batch = batch_names[0]
    assessment = handoff_record(root, primary_batch)

    # Snapshot reference
    snapshot_entry = {}
    if snapshot_path:
        snap_path = direct(snapshot_path)
        verified_snap = verify_snapshot(snap_path)
        snapshot_entry = {
            "path": str(snap_path).replace("\\", "/"),
            "manifest_hash": verified_snap["manifest_hash"],
        }

    # Restore reference
    restore_entry = {}
    if restore_destination:
        rest_dest = direct(restore_destination)
        separate(root, rest_dest)
        completion_file = rest_dest / ".tmp/framzia-restore-complete.json"
        require(completion_file.exists(), "Restore completion marker missing in restore destination.")
        completion = read_manifest(completion_file)
        restore_entry = {
            "destination": str(rest_dest).replace("\\", "/"),
            "manifest_hash": completion["manifest_hash"],
        }

    # Handoff references
    handoff_entries = []
    if handoff_paths:
        for hp in handoff_paths:
            hp_path = direct(hp)
            saved = read_manifest(hp_path)
            verify_handoff(root, hp_path)
            if restore_destination:
                verify_handoff(direct(restore_destination), hp_path)
            handoff_entries.append({
                "batch": saved["batch"],
                "path": str(hp_path).replace("\\", "/"),
                "content_hash": saved["content_hash"],
            })

    scope = {
        "description": description,
        "batch_ids": sorted(batch_names),
        "model": runtime.get("model", ""),
        "usage_policy": runtime.get("usage_policy", ""),
    }

    ready_for_acceptance = (not synthetic_only) and bool(snapshot_entry) and bool(restore_entry) and bool(handoff_entries)

    draft = {
        "schema_version": 2,
        "kind": "pilot-evidence",
        "synthetic_only": synthetic_only,
        "workspace_fingerprint": assessment["workspace_fingerprint"],
        "code_fingerprint": assessment["code_fingerprint"],
        "operating_scope": scope,
        "batches": batch_entries,
        "snapshot": snapshot_entry,
        "restore": restore_entry,
        "handoffs": handoff_entries,
    }

    scope_hash = acceptance_scope_hash(draft)

    # Owner acceptance left unfilled for operator review
    draft["owner_acceptance"] = {
        "reviewer": "",
        "evidence": "",
        "reference": "",
        "scope_hash": scope_hash,
    }
    draft["content_hash"] = digest_json({k: v for k, v in draft.items() if k != "content_hash"})

    atomic_write_text(destination, json.dumps(draft, ensure_ascii=False, indent=2) + "\n", allow_overwrite=allow_overwrite, exclusive=not allow_overwrite)

    return {
        "prepared": True,
        "ready_for_acceptance": ready_for_acceptance,
        "destination": str(destination),
        "scope_hash": scope_hash,
        "operating_scope": scope,
        "checklist": PILOT_COLLECTION_CHECKLIST,
        "explanation": (
            "The operating scope hash binds workspace fingerprint, code fingerprint, runtime model and policy, "
            "batches, readiness reports, runtime jobs, and verified snapshot/restore/handoff artifacts. "
            "To complete pilot evidence, the owner must review this exact scope and record their explicit "
            "acceptance (reviewer, evidence, reference) without altering any scope field."
        ),
        "draft": draft,
    }


def record_pilot_acceptance(draft_path, expected_scope_hash, reviewer, evidence, reference, destination_path=None, allow_overwrite=False):
    draft_file = direct(draft_path)
    document = read_manifest(draft_file)

    require(document.get("schema_version") == 2 and document.get("kind") == "pilot-evidence", "Invalid pilot evidence document.")
    require(isinstance(document.get("owner_acceptance"), dict), "Missing owner_acceptance block in draft.")

    require(isinstance(expected_scope_hash, str) and len(expected_scope_hash) == 64
            and all(c in "0123456789abcdef" for c in expected_scope_hash),
            "Supply the explicit 64-character lowercase SHA256 operating scope hash shown to the owner.")

    calculated_scope_hash = acceptance_scope_hash(document)
    current_scope_hash = document["owner_acceptance"].get("scope_hash")
    require(
        calculated_scope_hash == expected_scope_hash == current_scope_hash,
        f"Operating scope hash mismatch: expected {expected_scope_hash}, but draft scope computes to {calculated_scope_hash}. Scope may have been regenerated or modified since owner review.",
    )

    require(isinstance(reviewer, str) and 0 < len(reviewer.strip()) <= 20000, "Reviewer must be explicit non-empty text.")
    require(isinstance(evidence, str) and 0 < len(evidence.strip()) <= 20000, "Evidence must be explicit non-empty text.")
    require(isinstance(reference, str) and 0 < len(reference.strip()) <= 20000, "Reference must be explicit non-empty text.")

    document["owner_acceptance"]["reviewer"] = reviewer.strip()
    document["owner_acceptance"]["evidence"] = evidence.strip()
    document["owner_acceptance"]["reference"] = reference.strip()
    document["owner_acceptance"]["scope_hash"] = expected_scope_hash
    document["content_hash"] = digest_json({k: v for k, v in document.items() if k != "content_hash"})

    if destination_path:
        out_file = direct(destination_path)
        is_overwrite = allow_overwrite
    else:
        out_file = draft_file
        is_overwrite = True  # Updating the reviewed draft in place
    atomic_write_text(out_file, json.dumps(document, ensure_ascii=False, indent=2) + "\n", allow_overwrite=is_overwrite, exclusive=not is_overwrite)

    return {
        "accepted": True,
        "path": str(out_file),
        "content_hash": document["content_hash"],
        "scope_hash": expected_scope_hash,
        "document": document,
    }
