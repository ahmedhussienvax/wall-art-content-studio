from copy import deepcopy
from pathlib import Path

from ..storage import digest_json, identifier
from .artistic_store import committed_records, publish_version
from .fact_validation import nullable_text, observation_evidence
from .review_context import review_context
from .review_state import snapshot_description
from .store import (decoded_document, mutation_lock, output_path, read_document, relative_path,
                    rooted_path, snapshot, update_document, verified_snapshot)
from .validation import content_hash, envelope, nonempty_text, object_fields


OBSERVATION_FIELDS = ("source_sha256", "inspector", "method", "inspected_at", "evidence",
                      "visual_description", "interpretation", "disposition", "uncertainties", "exclusion_reason")
INSPECTION_TEXT = ("inspector", "evidence", "visual_description", "interpretation")


def observation_scope(batch, identity):
    return Path(identifier(batch)) / "observations" / content_hash(identity, "observation source identity"), "inspection-version"


def linked_masters(context):
    if context.source_review is None:
        return set()
    photos = {source["sha256"] for source in context.preparation["files"]} & set(context.photos.values())
    linked = set()
    for category in ("proposals", "unsuitable", "ambiguous"):
        for candidate in context.source_review[category]:
            if candidate["photo_sha256"] in photos:
                linked.update(master["master_sha256"] for master in candidate.get("candidates", [candidate]))
    return linked & set(context.masters.values())


def source_information(context, identity):
    content_hash(identity, "inspection source identity")
    image = snapshot_description(context, identity)
    photos = {source["sha256"] for source in context.preparation["files"]}
    available = (identity in photos and identity in context.photos.values()) or identity in linked_masters(context)
    aliases = sorted({path for mapping in (context.photos, context.masters)
                      for path, fingerprint in mapping.items() if fingerprint == identity})
    return {"image": image, "aliases": aliases, "available": available,
            "source_role": "product_photo" if identity in photos else "candidate_master",
            "issues": [] if available else ["Selected image is missing, changed or outside this prepared batch's current linked sources."]}


def observation_shape(observation):
    object_fields(observation, OBSERVATION_FIELDS, "inspection observation")
    content_hash(observation["source_sha256"], "inspection source identity")
    for field in (*INSPECTION_TEXT, "exclusion_reason"):
        nullable_text(observation[field], f"observation.{field}")
    if observation["method"] not in (None, "direct_image_view"):
        raise ValueError("Inspection method must be direct_image_view or null while uninspected.")
    if observation["disposition"] not in (None, "include", "exclude", "uncertain"):
        raise ValueError("Inspection disposition must be include, exclude, uncertain or null.")
    if observation["inspected_at"] is not None:
        observation_evidence({"text": "Date validation", "observed_at": observation["inspected_at"]}, "inspection date")
    if not isinstance(observation["uncertainties"], list):
        raise ValueError("Observation uncertainties must be a list of text.")
    for uncertainty in observation["uncertainties"]:
        nonempty_text(uncertainty, "inspection uncertainty")


def inspection_issues(observation):
    issues = [f"Missing actual inspection {field}." for field in INSPECTION_TEXT if not (observation[field] or "").strip()]
    for field in ("method", "inspected_at", "disposition"):
        if observation[field] is None:
            issues.append(f"Missing actual inspection {field}.")
    if observation["disposition"] == "exclude" and not (observation["exclusion_reason"] or "").strip():
        issues.append("An excluded artwork requires its concrete exclusion reason.")
    if observation["disposition"] == "uncertain" and not observation["uncertainties"]:
        issues.append("An uncertain inspection requires its unresolved questions.")
    return issues


def observation_history(context, identity):
    history = committed_records(context.root, observation_scope(context.batch, identity))
    for record in history:
        payload = object_fields(record["payload"], ("observation", "image", "origin"), "inspection payload")
        observation_shape(payload["observation"])
        if payload["observation"]["source_sha256"] != identity or payload["image"]["sha256"] != identity:
            raise ValueError("Inspection record belongs to another source identity.")
        if digest_json({"observation": payload["observation"], "image": payload["image"]}) != record["content_fingerprint"]:
            raise ValueError("Inspection content fingerprint is invalid.")
        verified_snapshot(context.root, payload["image"])
        verified_snapshot(context.root, payload["origin"])
    return history


def observation_state(context, identity):
    source = source_information(context, identity)
    history = observation_history(context, identity)
    current = history[-1] if history else None
    issues = list(source["issues"])
    if current:
        issues.extend(inspection_issues(current["payload"]["observation"]))
    else:
        issues.append("No saved direct-image inspection exists; imported notes are unverified history.")
    status = "uninspected" if current is None else "stale" if not source["available"] else "incomplete" if issues else "recorded"
    return {"identity": identity, **source, "observation_version": current["version"] if current else None,
            "observation_status": status, "observation": current["payload"]["observation"] if current else None,
            "record_path": current["record_path"] if current else None, "versions": len(history), "issues": issues}


def selected_identities(context, request):
    if not 1 <= request.limit <= 50 or request.offset < 0:
        raise ValueError("Inspection context limit must be 1–50 and offset must be nonnegative.")
    identities = request.identities or sorted({photo["sha256"] for photo in context.preparation["files"]})
    if len(set(identities)) != len(identities):
        raise ValueError("Inspection selections cannot contain duplicate identities.")
    selected = identities[request.offset:request.offset + request.limit]
    for identity in selected:
        if not source_information(context, identity)["available"]:
            raise ValueError("Context selection is not a current prepared photo or explicitly linked master.")
    return selected, len(identities)


def context_item(context, identity):
    state = observation_state(context, identity)
    historical = [note for note in context.preparation["legacy"]["observations"] if note.get("source_sha256") == identity]
    observation = state["observation"]
    shortened = False
    if observation:
        observation = {field: content[:600] if isinstance(content, str) else content for field, content in observation.items()}
        observation["uncertainties"] = [text[:200] for text in observation["uncertainties"][:3]]
        shortened = observation != state["observation"]
    return {**state, "observation": observation, "aliases": state["aliases"][:5], "alias_count": len(state["aliases"]),
            "observation_truncated": shortened,
            "uncertainty_count": len(state["observation"]["uncertainties"]) if state["observation"] else 0,
            "historical_notes": [{"text": note["text"][:600], "classification": "unverified_imported_history",
                                  "origin": note["origin"]} for note in historical[:3]]}


def inspection_context(root, request):
    context = review_context(Path(root).resolve(), request.batch)
    selected, total = selected_identities(context, request)
    return {"schema_version": 2, "kind": "inspection-context", "batch": request.batch,
            "items": [context_item(context, identity) for identity in selected], "total": total,
            "offset": request.offset, "limit": request.limit,
            "next_offset": request.offset + len(selected) if request.offset + len(selected) < total else None,
            "production_ready": False,
            "warning": "Open the exact images. Saved records describe the inspector's statement, not algorithmic proof of visual inspection."}


def blank_observation(identity):
    return {"source_sha256": identity, **{field: None for field in OBSERVATION_FIELDS if field not in ("source_sha256", "uncertainties")},
            "uncertainties": []}


def observation_draft(document, batch):
    object_fields(document, ("schema_version", "kind", "batch", "observations"), "observations draft")
    envelope(document, "observations-draft")
    if document["batch"] != batch or not isinstance(document["observations"], list):
        raise ValueError("Observation draft requires this batch and an observations list.")
    identities = set()
    for observation in document["observations"]:
        observation_shape(observation)
        if observation["source_sha256"] in identities:
            raise ValueError("Observation draft contains duplicate source identities.")
        identities.add(observation["source_sha256"])


def prepare_observations(root, request):
    root = Path(root).resolve()
    with mutation_lock(root):
        context = review_context(root, request.batch)
        selected, _ = selected_identities(context, request)
        relative = Path(request.batch) / "observations.draft.json"
        path = output_path(root, relative)
        draft = read_document(path) if path.exists() else {
            "schema_version": 2, "kind": "observations-draft", "batch": request.batch, "observations": []}
        observation_draft(draft, request.batch)
        known = {entry["source_sha256"] for entry in draft["observations"]}
        for identity in selected:
            if identity not in known:
                saved = observation_state(context, identity)["observation"]
                draft["observations"].append(deepcopy(saved) if saved else blank_observation(identity))
        update_document(root, relative, draft)
        return {**inspection_context(root, request), "draft_path": relative_path(root, path), "draft_observations": len(draft["observations"])}


def submit_observations(root, batch, relative):
    root = Path(root).resolve()
    with mutation_lock(root):
        path = rooted_path(root, relative)
        if path.suffix.lower() != ".json":
            raise ValueError("Observation submission requires a workspace-relative JSON draft.")
        raw = path.read_bytes()
        draft = decoded_document(raw, path.name)
        observation_draft(draft, batch)
        if not draft["observations"]:
            raise ValueError("Submit at least one observation candidate.")
        context = review_context(root, batch)
        for observation in draft["observations"]:
            if not source_information(context, observation["source_sha256"])["available"]:
                raise ValueError("Cannot inspect missing, changed or unrelated source bytes.")
        origin = {"path": relative_path(root, path), **snapshot(root, raw)}
        summaries = [publish_observation(context, observation, origin) for observation in draft["observations"]]
        return {"schema_version": 2, "kind": "observation-submission", "batch": batch, "observations": summaries,
                "new_approvals": 0, "production_ready": False}


def publish_observation(context, observation, origin):
    identity = observation["source_sha256"]
    refreshed = review_context(context.root, context.batch)
    source = source_information(refreshed, identity)
    if not source["available"]:
        raise ValueError("Selected image changed during observation submission.")
    content = {"observation": observation, "image": source["image"]}
    proposed = {"content_fingerprint": digest_json(content), "request_fingerprint": digest_json({"origin": origin, "content": content}),
                "payload": {**content, "origin": origin}}
    record, repeated = publish_version(context.root, observation_scope(context.batch, identity), proposed)
    return {"identity": identity, "observation_version": record["version"], "record_path": record["record_path"],
            "content_fingerprint": record["content_fingerprint"], "idempotent": repeated, "issues": inspection_issues(observation)}
