"""Evaluate operator-supplied pilot evidence without recording approval."""
import json

from ..storage import digest_json, identifier
from .automation_apply import validate_result
from .automation_config import restore_boundary, restore_completed, runtime_status
from .automation_store import automation_path, completion_state, job_record
from .handoff import handoff_record, verify_handoff
from .readiness import readiness
from .snapshots import verify_snapshot
from .transfer_store import (
    DEFAULT_LIMITS,
    direct,
    fingerprint,
    inventory,
    read_manifest,
    require,
    separate,
)


def nonempty(text, label):
    require(isinstance(text, str) and 0 < len(text.strip()) <= 20000, label + " must contain bounded explicit text.")


def acceptance_scope_hash(evidence):
    return digest_json({field: entry for field, entry in evidence.items() if field not in ("owner_acceptance", "content_hash")})


def pilot_document(path):
    evidence = read_manifest(path)
    fields = {"schema_version", "kind", "synthetic_only", "workspace_fingerprint", "code_fingerprint", "operating_scope",
              "owner_acceptance", "batches", "snapshot", "restore", "handoffs", "content_hash"}
    require(set(evidence) == fields and evidence["schema_version"] == 2 and evidence["kind"] == "pilot-evidence", "Invalid pilot evidence envelope.")
    require(evidence["synthetic_only"] is False, "Synthetic evidence cannot establish a real pilot.")
    require(evidence["content_hash"] == digest_json({key: entry for key, entry in evidence.items() if key != "content_hash"}), "Pilot evidence content hash mismatch.")
    require(isinstance(evidence["batches"], list) and 2 <= len(evidence["batches"]) <= 20, "Pilot evidence needs 2..20 distinct batches.")
    names = [identifier(reference["batch"]) for reference in evidence["batches"]]
    require(len(set(names)) == len(names), "Repeated references to one batch are not a repeated-batch pilot.")
    scope = evidence["operating_scope"]
    require(isinstance(scope, dict) and set(scope) == {"description", "batch_ids", "model", "usage_policy"}, "Invalid pilot operating scope.")
    nonempty(scope["description"], "Operating scope description")
    require(scope["batch_ids"] == sorted(names), "Operating scope must name the exact sorted batch identities.")
    acceptance = evidence["owner_acceptance"]
    require(isinstance(acceptance, dict) and set(acceptance) == {"reviewer", "evidence", "reference", "scope_hash"}, "Invalid owner acceptance evidence.")
    for key in ("reviewer", "evidence", "reference"):
        nonempty(acceptance[key], "Operator-supplied " + key)
    require(acceptance["scope_hash"] == acceptance_scope_hash(evidence), "Owner evidence names another exact tested operating scope.")
    return evidence


def selected_readiness(root, reference):
    fields = {"batch", "preparation_revision", "candidate_id", "template_id", "proposal_path", "readiness_fingerprint", "job_ids", "probe_hash"}
    require(isinstance(reference, dict) and set(reference) == fields, "Invalid pilot batch reference.")
    assessment = handoff_record(root, reference["batch"])
    require(assessment["migration"]["migration_ready"] and assessment["migration"]["prepared_revision"] == reference["preparation_revision"],
            "Pilot batch preparation/import evidence is stale.")
    selected = readiness(root, reference["batch"], reference["proposal_path"], reference["template_id"])
    require(selected["proposal_id"] == reference["candidate_id"] and digest_json(selected) == reference["readiness_fingerprint"], "Pilot selected readiness fingerprint changed.")
    require(all(selected.get(field) is True for field in ("source_product_ready", "creative_ready", "template_mockup_ready", "editorial_ready")),
            "Pilot selection lacks exact current source/product/creative/template/mockup/bilingual approvals.")
    require("synthetic" not in json.dumps(selected, ensure_ascii=False).casefold(), "Selected records are explicitly labeled synthetic.")
    return assessment, selected


def selected_job_output(job, selected):
    summary, inputs = job["result"]["summary"], job["spec"]["inputs"]
    creative = selected["creative_dependencies"]
    if job["kind"] == "observations":
        observed = {entry["identity"]: entry["observation_version"] for entry in summary["observations"]}
        matching = {identity for identity, version in observed.items() if creative["observation_versions"].get(identity) == version}
        require(matching, "Pilot observation job does not supply any selected current inspection.")
        return matching, set()
    if job["kind"] == "candidates":
        require(any(entry["candidate_id"] == creative["candidate_id"] and entry["candidate_version"] == creative["candidate_version"]
                    for entry in summary["candidates"]), "Pilot candidate job supplied another candidate/version.")
        return set(), set()
    selection = inputs["selection"]
    require(selection["candidate_id"] == creative["candidate_id"] and selection["template_id"] == selected["editorial_status"]["template_id"],
            "Pilot job names another selected candidate/template.")
    if job["kind"] == "article":
        language = selection["language"]
        require(summary["submitted"]["subject_version"] == selected["editorial_status"]["articles"][language]["subject_version"],
                "Pilot article job supplied another edition version.")
        return set(), {language}
    require(inputs["render_version"] == selected["template_mockup_dependencies"]["render_version"], "Pilot visual check inspected another rendered version.")
    return set(), set()


def successful_jobs(root, reference, runtime, selected):
    identifiers = reference["job_ids"]
    require(isinstance(identifiers, list) and 1 <= len(identifiers) <= 10000 and len(set(identifiers)) == len(identifiers), "Pilot job references must be bounded and distinct.")
    tasks, observations, languages = set(), set(), set()
    marker = completion_state(root, reference["batch"])
    require(marker["input_current"], "Pilot requires a current explicit completed-input marker.")
    for identity in identifiers:
        job = job_record(root, identity)
        require(job["batch"] == reference["batch"] and job["state"] == "completed" and job["result"] is not None, "Pilot job is not completed for this exact batch.")
        require(job["spec"]["runtime_fingerprint"] == runtime["config_fingerprint"]
                and job["spec"]["runtime_probe_fingerprint"] == reference["probe_hash"], "Pilot runtime configuration/probe changed.")
        require(job["spec"]["inputs"]["batch_fingerprint"] == marker["input_fingerprint"], "Pilot job ran against another batch inventory.")
        require(job["attempts"] and any(attempt["status"] in ("completed", "needs-review") and attempt["finished_at"] for attempt in job["attempts"]), "Pilot job has no completed subprocess attempt.")
        retained = read_manifest(automation_path(root, "jobs/" + identity + "/result.json"))
        validate_result(job, retained["draft"])
        receipt = read_manifest(automation_path(root, "jobs/" + identity + "/applied.json"))
        require(receipt == job["result"] and receipt["result_fingerprint"] == digest_json(retained["draft"]), "Pilot applied-result receipt differs from retained output.")
        require("synthetic" not in json.dumps(retained, ensure_ascii=False).casefold(), "Runtime result is explicitly labeled synthetic.")
        inspected, written = selected_job_output(job, selected)
        observations.update(inspected)
        languages.update(written)
        tasks.add(job["kind"])
    require({"observations", "candidates", "article", "visual-check"} <= tasks, "Pilot needs completed inspection, creative, article and visual-check runtime work.")
    require(set(selected["creative_dependencies"]["observation_versions"]) <= observations and languages == {"ar", "en"},
            "Pilot jobs must cover every selected current inspection and both exact approved article editions.")


def transfer_evidence(root, evidence, workspace_fingerprint):
    snapshot = evidence["snapshot"]
    require(isinstance(snapshot, dict) and set(snapshot) == {"path", "manifest_hash"}, "Invalid pilot snapshot reference.")
    verified = verify_snapshot(snapshot["path"])
    require(verified["manifest_hash"] == snapshot["manifest_hash"] and verified["workspace_fingerprint"] == workspace_fingerprint, "Pilot snapshot names another workspace version.")
    restored = evidence["restore"]
    require(isinstance(restored, dict) and set(restored) == {"destination", "manifest_hash"}, "Invalid pilot restore reference.")
    destination = direct(restored["destination"])
    separate(root, destination)
    boundary = restore_boundary(destination)
    require(boundary and restore_completed(destination, boundary), "Pilot restore boundary/completion is missing or invalid.")
    completion = read_manifest(destination / ".tmp/framzia-restore-complete.json")
    require(completion.get("kind") == "restore-completion" and completion.get("passed") is True
            and completion.get("manifest_hash") == restored["manifest_hash"] == verified["manifest_hash"], "Pilot restore completion is stale or missing.")
    require(fingerprint(inventory(destination, DEFAULT_LIMITS)) == workspace_fingerprint, "Restored pilot rehearsal differs from current workspace.")
    handoffs = evidence["handoffs"]
    require(isinstance(handoffs, list) and len(handoffs) == len(evidence["batches"]), "Pilot needs a handoff for every batch.")
    require({entry["batch"] for entry in handoffs} == {entry["batch"] for entry in evidence["batches"]}, "Pilot handoff batch coverage differs.")
    for entry in handoffs:
        require(set(entry) == {"batch", "path", "content_hash"}, "Invalid pilot handoff reference.")
        saved = read_manifest(entry["path"])
        require(saved["batch"] == entry["batch"] and saved["content_hash"] == entry["content_hash"], "Pilot handoff identity changed.")
        verify_handoff(root, entry["path"])
        verify_handoff(destination, entry["path"])
    return {"snapshot_verified": True, "restore_verified": True, "handoffs_verified": len(handoffs), "external_backup_verified": False}


def evaluate_pilot(root, batch, path, assessment):
    separate(root, path)
    evidence = pilot_document(path)
    require(batch in evidence["operating_scope"]["batch_ids"], "Requested batch is outside the supplied operating scope.")
    require(evidence["workspace_fingerprint"] == assessment["workspace_fingerprint"] and evidence["code_fingerprint"] == assessment["code_fingerprint"], "Pilot workspace or executing code changed.")
    runtime = runtime_status(root)
    require(runtime["ready"] is True, "Actual current runtime/image capability is not ready.")
    require(evidence["operating_scope"]["model"] == runtime["model"] and evidence["operating_scope"]["usage_policy"] == runtime["usage_policy"], "Pilot operating scope names another runtime policy.")
    selected = []
    for reference in evidence["batches"]:
        require(reference["probe_hash"] == digest_json(runtime["probe"]), "Pilot probe evidence is stale.")
        _, readiness_report = selected_readiness(root, reference)
        successful_jobs(root, reference, runtime, readiness_report)
        selected.append({"batch": reference["batch"], "candidate_id": reference["candidate_id"], "template_id": reference["template_id"],
                         "readiness_fingerprint": digest_json(readiness_report)})
    transfer = transfer_evidence(root, evidence, assessment["workspace_fingerprint"])
    require(handoff_record(root, batch)["content_hash"] == assessment["content_hash"], "Workspace changed during pilot evaluation.")
    return {"accepted_scope_ready": True, "evidence_hash": evidence["content_hash"], "scope": evidence["operating_scope"],
            "tested_scope_hash": evidence["owner_acceptance"]["scope_hash"],
            "owner_acceptance": {**evidence["owner_acceptance"], "provenance": "operator-supplied; reviewer identity is not independently authenticated"},
            "selected_batches": selected, "transfer": transfer, "blockers": [],
            "provenance_limits": ["Local hashes validate retained records, not remote provider attestations or reviewer identity.",
                                  "Exact operating-scope acceptance does not authorize publication or alter stage decisions."]}


def pilot(root, batch, evidence_path=None):
    assessment = handoff_record(root, batch)
    runtime = runtime_status(root)
    blockers = assessment["migration"]["blockers"] + runtime["issues"]
    pending = assessment["reviews"].get("reviews", []) if isinstance(assessment["reviews"], dict) else []
    blockers += [f"{entry['stage']}: {entry['decision_status']}" for entry in pending if entry["decision_status"] != "approved"]
    blockers.extend(["Supply exact current snapshot/restore/handoff references and successful runtime jobs for at least two distinct real batches.",
                     "Supply operator-recorded owner acceptance of the exact tested scope in a pilot-evidence document."])
    evaluation = {"accepted_scope_ready": False, "blockers": list(dict.fromkeys(blockers))}
    if evidence_path is not None:
        evaluation = evaluate_pilot(root, batch, direct(evidence_path), assessment)
    return {"schema_version": 2, "kind": "pilot-assessment", "passed": True, "batch": batch,
            "workspace_fingerprint": assessment["workspace_fingerprint"], "code_fingerprint": assessment["code_fingerprint"],
            "runtime": runtime, "migration_ready": assessment["migration"]["migration_ready"],
            "queue": assessment["queue"], "reviews": assessment["reviews"], **evaluation,
            "production_ready": False, "new_approvals": 0, "synthetic_evidence_establishes_real_pilot": False}
