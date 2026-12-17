from copy import deepcopy
from pathlib import Path

from ..storage import digest_json, identifier
from .artistic_store import committed_records, publish_version
from .fact_validation import nullable_text
from .observations import observation_state
from .readiness import selected_dependencies
from .review_context import review_context
from .store import decoded_document, mutation_lock, relative_path, rooted_path, snapshot, verified_snapshot
from .validation import envelope, object_fields, selected_source, validate


CURATION_FIELDS = ("idea", "room_relationship", "hierarchy", "coherence", "tension", "distinctiveness", "roles")


def candidate_scope(batch, candidate_id):
    return Path(identifier(batch)) / "creative" / "candidates" / identifier(candidate_id), "creative-candidate-version"


def selected_images(proposal):
    return sorted(assignment["source_sha256"] for assignment in proposal["assignments"])


def curation_shape(curation, identities):
    object_fields(curation, CURATION_FIELDS, "artistic curation")
    for field in CURATION_FIELDS[:-1]:
        nullable_text(curation[field], f"curation.{field}")
    if not isinstance(curation["roles"], dict) or set(curation["roles"]) != set(identities):
        raise ValueError("Curation requires a role and replacement challenge for every selected source identity, and no others.")
    for identity, role in curation["roles"].items():
        object_fields(role, ("role", "replacement_challenge"), f"curation role {identity}")
        for field in role:
            nullable_text(role[field], f"curation role.{field}")


def candidate_shape(candidate):
    object_fields(candidate, ("candidate_id", "proposal", "curation"), "artistic candidate")
    identifier(candidate["candidate_id"])
    validate(candidate["proposal"])
    if candidate["proposal"]["kind"] != "proposal" or candidate["proposal"]["proposal_id"] != candidate["candidate_id"]:
        raise ValueError("Candidate requires a V2 proposal with proposal_id matching candidate_id.")
    if any(assignment["presentation"]["crop"] is not None for assignment in candidate["proposal"]["assignments"]):
        raise ValueError("Artistic comparison preserves complete sources; crop must be null. Mirroring and unsupported fits are not supported.")
    curation_shape(candidate["curation"], selected_images(candidate["proposal"]))


def artistic_proposal(proposal):
    identities = selected_images(proposal)
    products = {assignment["product_id"] for assignment in proposal["assignments"] if assignment["product_id"] is not None}
    selected = {field: deepcopy(proposal[field]) for field in (
        "schema_version", "kind", "proposal_id", "name", "rationale", "room", "layout")}
    selected["assignments"] = sorted(deepcopy(proposal["assignments"]), key=lambda assignment: assignment["slot_id"])
    selected["sources"] = {identity: selected_source(proposal["sources"][identity], identity) for identity in identities}
    selected["observations"] = {identity: proposal["observations"][identity] for identity in identities}
    selected["products"] = {product_id: {"product_id": product_id, "verification": "unverified",
                                         "supported_print_sizes_cm": None, "facts": {}} for product_id in sorted(products)}
    return selected


def curation_issues(curation):
    issues = [f"Missing agent-authored artistic {field}." for field in CURATION_FIELDS[:-1]
              if not (curation[field] or "").strip()]
    for identity, role in curation["roles"].items():
        issues.extend(f"Artwork {identity} needs an explicit {field}." for field, text in role.items() if not (text or "").strip())
    return issues


def candidate_content(context, candidate):
    identities = selected_images(candidate["proposal"])
    states = {identity: observation_state(context, identity) for identity in identities}
    if any(not state["available"] for state in states.values()):
        raise ValueError("Candidate images must be current sources in this prepared batch or its explicit linked master set.")
    return {"candidate": {**candidate, "proposal": artistic_proposal(candidate["proposal"])},
            "images": {identity: state["image"] for identity, state in states.items()},
            "observation_versions": {identity: state["observation_version"] for identity, state in states.items()}}


def candidate_history(context, candidate_id):
    history = committed_records(context.root, candidate_scope(context.batch, candidate_id))
    for record in history:
        payload = object_fields(record["payload"], ("candidate", "images", "observation_versions", "origin"), "candidate payload")
        candidate_shape(payload["candidate"])
        identities = set(selected_images(payload["candidate"]["proposal"]))
        if (payload["candidate"]["candidate_id"] != candidate_id or set(payload["images"]) != identities
                or set(payload["observation_versions"]) != identities):
            raise ValueError("Candidate history has a mismatched identity or selected dependency.")
        content = {field: payload[field] for field in ("candidate", "images", "observation_versions")}
        if digest_json(content) != record["content_fingerprint"]:
            raise ValueError("Candidate content fingerprint is invalid.")
        for identity, reference in payload["images"].items():
            if reference["sha256"] != identity:
                raise ValueError("Candidate image identity does not match its snapshot.")
            verified_snapshot(context.root, reference)
        verified_snapshot(context.root, payload["origin"])
    return history


def candidate_state(context, candidate_id):
    history = candidate_history(context, candidate_id)
    if not history:
        raise ValueError(f"No submitted creative candidate {candidate_id}; submit an agent-authored candidate first.")
    current = history[-1]
    payload = current["payload"]
    candidate = payload["candidate"]
    observations = {identity: observation_state(context, identity) for identity in selected_images(candidate["proposal"])}
    issues = curation_issues(candidate["curation"])
    for identity, state in observations.items():
        issues.extend(state["issues"])
        if state["observation_version"] != payload["observation_versions"][identity]:
            issues.append(f"Selected observation {identity} changed; resubmit this candidate against its current inspection.")
        if state["observation"] and state["observation"]["disposition"] == "exclude":
            issues.append(f"Selected inspection excludes artwork {identity}; resolve its exclusion before creative approval.")
    return {"candidate_id": candidate_id, "candidate_version": current["version"],
            "content_fingerprint": current["content_fingerprint"], **payload,
            "observations": observations, "issues": list(dict.fromkeys(issues))}


def candidate_draft(document, batch):
    object_fields(document, ("schema_version", "kind", "batch", "candidates"), "creative candidates draft")
    envelope(document, "creative-candidates-draft")
    if document["batch"] != batch or not isinstance(document["candidates"], list) or not document["candidates"]:
        raise ValueError("Candidate submission requires this batch and a nonempty candidates list.")
    identities = set()
    for candidate in document["candidates"]:
        candidate_shape(candidate)
        if candidate["candidate_id"] in identities:
            raise ValueError("Candidate IDs must be distinct within a submission.")
        identities.add(candidate["candidate_id"])


def submit_candidates(root, batch, relative):
    root = Path(root).resolve()
    with mutation_lock(root):
        path = rooted_path(root, relative)
        if path.suffix.lower() != ".json":
            raise ValueError("Creative submission requires a workspace-relative JSON draft.")
        raw = path.read_bytes()
        draft = decoded_document(raw, path.name)
        candidate_draft(draft, batch)
        context = review_context(root, batch)
        contents = [candidate_content(context, candidate) for candidate in draft["candidates"]]
        origin = {"path": relative_path(root, path), **snapshot(root, raw)}
        summaries = [publish_candidate(context, content, origin) for content in contents]
        return {"schema_version": 2, "kind": "creative-candidate-submission", "batch": batch,
                "candidates": summaries, "new_approvals": 0, "production_ready": False}


def publish_candidate(context, content, origin):
    candidate = content["candidate"]
    refreshed = candidate_content(review_context(context.root, context.batch), candidate)
    if refreshed != content:
        raise ValueError("Selected creative inputs changed during submission; retry after inspection inputs settle.")
    proposed = {"content_fingerprint": digest_json(content), "request_fingerprint": digest_json({"origin": origin, "content": content}),
                "payload": {**content, "origin": origin}}
    record, repeated = publish_version(context.root, candidate_scope(context.batch, candidate["candidate_id"]), proposed)
    state = candidate_state(context, candidate["candidate_id"])
    return {"candidate_id": candidate["candidate_id"], "candidate_version": record["version"],
            "content_fingerprint": record["content_fingerprint"], "record_path": record["record_path"],
            "idempotent": repeated, "issues": state["issues"], "eligible_for_review": not state["issues"]}


def provisional_facts(context, candidate):
    dependencies, blockers = selected_dependencies(context, candidate["proposal"])
    return {"source_product_ready": not blockers, "dependencies": dependencies, "blockers": blockers}
