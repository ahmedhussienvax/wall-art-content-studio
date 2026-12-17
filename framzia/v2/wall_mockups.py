from pathlib import Path

from ..storage import digest_json, identifier
from .artistic_candidates import candidate_state, provisional_facts
from .artistic_progress import creative_readiness
from .artistic_store import committed_records, pending_records, publish_version
from .review_context import review_context
from .store import mutation_lock, rooted_path, verified_snapshot
from .validation import object_fields
from .wall_raster import RENDERER_VERSION, compose_wall
from .wall_templates import save_artifacts, template_state, verified_artifacts


def mockup_scope(batch, candidate_id, template_id):
    return Path(identifier(batch)) / "mockups" / identifier(candidate_id) / identifier(template_id), "wall-mockup-version"


def mockup_inputs(context, candidate_id, template_id):
    from .wall_reviews import template_authority

    template = template_state(context, template_id)
    candidate = candidate_state(context, candidate_id)
    proposal = candidate["candidate"]["proposal"]
    layout_matches = proposal["layout"] == template["content"]["template"]["layout"]
    source_product = provisional_facts(context, candidate["candidate"])
    creative = creative_readiness(context, proposal)
    authority = template_authority(context, template_id)
    issues = list(dict.fromkeys(candidate["issues"] + source_product["blockers"] + creative["creative_blockers"] + template["issues"]))
    if not layout_matches:
        issues.append("Candidate layout differs from the submitted template geometry; submit and creatively review the matching layout.")
    if authority["decision_status"] != "approved":
        issues.append("Template requires a current exact-version approval.")
    selected = {dependency["slot_id"]: dependency for dependency in source_product["dependencies"]}
    for assignment in proposal["assignments"]:
        if selected[assignment["slot_id"]].get("master_sha256") != assignment["source_sha256"]:
            issues.append(f"Slot {assignment['slot_id']}: supplied photo is retained as supplied, including existing frames/shadows; select and inspect its approved clean artwork master for production.")
    return {"candidate_id": candidate_id, "candidate_version": candidate["candidate_version"],
            "candidate": candidate["candidate"], "images": candidate["images"],
            "observation_versions": {identity: state["observation_version"] for identity, state in candidate["observations"].items()},
            "source_roles": {identity: state["source_role"] for identity, state in candidate["observations"].items()},
            "sources_available": all(state["available"] for state in candidate["observations"].values()),
            "layout_matches": layout_matches,
            "template_id": template_id, "template_version": template["template_version"], "template_content": template["content"],
            "template_authority": authority, "source_product": source_product, "creative": creative,
            "renderer_version": RENDERER_VERSION, "issues": list(dict.fromkeys(issues))}


def validate_mockup_records(context, selection, history):
    candidate_id, template_id = selection
    for record in history:
        payload = object_fields(record["payload"], ("inputs", "artifacts"), "mockup version")
        inputs = payload["inputs"]
        if (inputs["candidate_id"] != candidate_id or inputs["template_id"] != template_id
                or digest_json(inputs) != record["content_fingerprint"]):
            raise ValueError("Mockup history identity or content fingerprint mismatch.")
        verified_snapshot(context.root, inputs["template_content"]["background"])
        for reference in inputs["images"].values():
            verified_snapshot(context.root, reference)
        verified_artifacts(context.root, payload["artifacts"])


def mockup_history(context, candidate_id, template_id):
    history = committed_records(context.root, mockup_scope(context.batch, candidate_id, template_id))
    validate_mockup_records(context, (candidate_id, template_id), history)
    return history


def mockup_state(context, candidate_id, template_id):
    history = mockup_history(context, candidate_id, template_id)
    if not history:
        raise ValueError("No submitted mockup render; render this candidate with its template first.")
    current = mockup_inputs(context, candidate_id, template_id)
    record = history[-1]
    issues = list(current["issues"])
    if record["payload"]["inputs"] != current:
        issues.append("Selected render dependencies changed; render and review the current version before approval.")
    return {"candidate_id": candidate_id, "template_id": template_id,
            "subject_version": record["version"], "render_version": record["version"],
            "content_fingerprint": record["content_fingerprint"], **record["payload"], "current_inputs": current,
            "issues": issues, "scale": record["payload"]["inputs"]["template_content"]["template"]["layout"]["wall"]["scale"]}


def render_mockup(root, batch, candidate_id, template_id):
    root = Path(root).resolve()
    with mutation_lock(root):
        context = review_context(root, batch)
        inputs = mockup_inputs(context, candidate_id, template_id)
        if not inputs["layout_matches"]:
            raise ValueError("Candidate layout differs from template geometry; rendering cannot reposition an approved candidate.")
        if not inputs["sources_available"]:
            raise ValueError("Selected source bytes are missing or changed; submit a current candidate before rendering.")
        scope = mockup_scope(batch, candidate_id, template_id)
        history, pending = pending_records(root, scope)
        validate_mockup_records(context, (candidate_id, template_id), history + ([pending] if pending else []))
        if pending and pending["payload"]["inputs"] != inputs:
            raise ValueError("A mockup awaits publication; retry its identical original selected inputs.")
        template = inputs["template_content"]
        references = list(inputs["images"].values()) + [template["background"]]
        if sum(rooted_path(root, reference["snapshot"]).stat().st_size for reference in references) > 128 * 1024 * 1024:
            raise ValueError("Selected raster bytes exceed the aggregate 128 MiB render limit.")
        artworks = {assignment["slot_id"]: verified_snapshot(root, inputs["images"][assignment["source_sha256"]])
                    for assignment in inputs["candidate"]["proposal"]["assignments"]}
        rendered = compose_wall(template["template"], verified_snapshot(root, template["background"]), artworks)
        fingerprint = digest_json(inputs)
        artifacts = save_artifacts(root, scope[0] / "artifacts" / fingerprint, rendered)
        if mockup_inputs(review_context(root, batch), candidate_id, template_id) != inputs:
            raise ValueError("Selected inputs changed during rendering; retry with stable inputs.")
        proposed = {"content_fingerprint": fingerprint, "request_fingerprint": fingerprint,
                    "payload": {"inputs": inputs, "artifacts": artifacts}}
        record, repeated = publish_version(root, scope, proposed)
        return render_response(batch, record, repeated)


def render_response(batch, record, repeated):
    inputs, artifacts = record["payload"]["inputs"], record["payload"]["artifacts"]
    return {"schema_version": 2, "kind": "wall-mockup-render", "batch": batch,
            "candidate_id": inputs["candidate_id"], "template_id": inputs["template_id"],
            "render_version": record["version"], "render_hash": record["content_fingerprint"],
            "record_path": record["record_path"], "idempotent": repeated,
            "full_path": artifacts["files"]["full.png"]["path"],
            "details": [{"slot_id": slot["slot_id"], **artifacts["files"][f"detail-{slot['slot_id']}.png"]}
                        for slot in inputs["candidate"]["proposal"]["layout"]["slots"]],
            "scale": inputs["template_content"]["template"]["layout"]["wall"]["scale"],
            "provisional": bool(inputs["issues"]), "eligible_for_approval": not inputs["issues"],
            "issues": inputs["issues"], "new_approvals": 0, "production_ready": False}
