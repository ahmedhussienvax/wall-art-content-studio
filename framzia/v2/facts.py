from copy import deepcopy
from pathlib import Path

from ..storage import digest_json, identifier
from .fact_validation import destination_url, fact_issues, fact_shape
from .registry import pointer_fingerprint
from .review_context import photo_present, photo_reference, review_context
from .store import (decoded_document, immutable_bytes, json_bytes, mutation_lock, output_path, read_document,
                    relative_path, rooted_path, snapshot, update_document, verified_snapshot)
from .validation import content_hash, envelope, object_fields, parsed_sizes


def fact_folder(batch, identity):
    return Path(identifier(batch)) / "product-facts" / content_hash(identity, "product source-photo identity")


def fact_version(root, batch, identity, fingerprint):
    path = output_path(root, fact_folder(batch, identity) / "versions" / f"{fingerprint}.json")
    candidate = read_document(path)
    if digest_json(candidate) != fingerprint:
        raise ValueError("Product-fact version integrity failure; immutable facts were modified.")
    object_fields(candidate, ("schema_version", "kind", "batch", "identity", "sequence", "previous_version",
                              "content_fingerprint", "facts", "catalog_binding", "provenance"), "product-fact version")
    envelope(candidate, "product-fact-version")
    if candidate["batch"] != batch or candidate["identity"] != identity:
        raise ValueError("Product-fact version belongs to another source-photo association.")
    if type(candidate["sequence"]) is not int or candidate["sequence"] < 1:
        raise ValueError("Invalid product-fact version sequence.")
    if candidate["previous_version"] is not None:
        content_hash(candidate["previous_version"], "product-fact previous version")
    if (candidate["sequence"] == 1) != (candidate["previous_version"] is None):
        raise ValueError("Product-fact version has an invalid predecessor.")
    fact_shape(candidate["facts"])
    if candidate["facts"]["source_sha256"] != identity:
        raise ValueError("Product-fact source-photo association was changed.")
    content = {field: candidate[field] for field in ("facts", "catalog_binding")}
    if candidate["content_fingerprint"] != digest_json(content):
        raise ValueError("Product-fact content fingerprint mismatch.")
    validate_fact_provenance(root, candidate)
    return candidate


def validate_fact_provenance(root, candidate):
    if not isinstance(candidate["catalog_binding"], list):
        raise ValueError("Product-fact catalog binding must be a list.")
    provenance = object_fields(candidate["provenance"], ("submission", "catalog", "imported_rows"), "fact provenance")
    for reference in (provenance["submission"], provenance["catalog"]):
        if reference is not None:
            object_fields(reference, ("path", "sha256", "snapshot"), "fact provenance reference")
            rooted_path(root, reference["path"])
            verified_snapshot(root, reference)
    if not isinstance(provenance["imported_rows"], list):
        raise ValueError("Product-fact imported provenance must be a list.")


def fact_chain(root, batch, identity):
    pointer = output_path(root, fact_folder(batch, identity) / "current.json")
    if not pointer.exists():
        return None, None, set()
    fingerprint = pointer_fingerprint(pointer, "version", "product-fact pointer")
    latest_hash, latest, seen, child = fingerprint, None, set(), None
    while fingerprint:
        content_hash(fingerprint, "product-fact previous version")
        if fingerprint in seen:
            raise ValueError("Product-fact version history contains a cycle.")
        seen.add(fingerprint)
        candidate = fact_version(root, batch, identity, fingerprint)
        if child and child["sequence"] != candidate["sequence"] + 1:
            raise ValueError("Product-fact history is incomplete or reordered.")
        latest = candidate if latest is None else latest
        child, fingerprint = candidate, candidate["previous_version"]
    if child["sequence"] != 1:
        raise ValueError("Product-fact version history is incomplete.")
    return latest_hash, latest, seen


def unpublished_fact_versions(root, batch, identity, committed):
    folder = output_path(root, fact_folder(batch, identity) / "versions")
    versions = {content_hash(path.stem, "product-fact version filename") for path in folder.glob("*.json")}
    return versions - committed


def current_facts(root, batch, identity):
    fingerprint, candidate, committed = fact_chain(root, batch, identity)
    if unpublished_fact_versions(root, batch, identity, committed):
        raise ValueError("Product-fact history has a missing, stale or incomplete committed head; readiness is blocked.")
    return fingerprint, candidate


def seeded_field(rows, field):
    choices = {row.get(field, "").strip() for row in rows}
    return choices.pop() if len(choices) == 1 else None


def seed_facts(context, identity):
    rows = context.catalog.get(identity, [])
    raw_sizes = seeded_field(rows, "sizes_cm")
    try:
        sizes = parsed_sizes(raw_sizes or "")
    except ValueError:
        sizes = []
    return {"source_sha256": identity, "product_id": seeded_field(rows, "product_id"),
            "name": seeded_field(rows, "name"), "url": seeded_field(rows, "url"),
            "supported_print_sizes_cm": sizes, "physical_variants": [], "optional_facts": {}, "evidence": {}}


def draft_shape(document, batch):
    object_fields(document, ("schema_version", "kind", "batch", "products"), "product-facts draft")
    envelope(document, "product-facts-draft")
    if document["batch"] != batch or not isinstance(document["products"], list):
        raise ValueError("Product-facts draft requires this batch and a products list.")
    identities = set()
    for facts in document["products"]:
        fact_shape(facts)
        if facts["source_sha256"] in identities:
            raise ValueError("Product-facts draft requires one record per source-photo content identity.")
        identities.add(facts["source_sha256"])


def catalog_conflicts(rows):
    return [f"Imported catalog aliases conflict on {field}; select the actual value with identity/field evidence."
            for field in ("product_id", "name", "url", "sizes_cm")
            if len({row.get(field, "") for row in rows}) > 1]


def prepare_facts(root, batch):
    root = Path(root).resolve()
    with mutation_lock(root):
        context = review_context(root, batch)
        relative = Path(batch) / "product-facts.draft.json"
        path = output_path(root, relative)
        draft = read_document(path) if path.exists() else {
            "schema_version": 2, "kind": "product-facts-draft", "batch": batch, "products": []}
        draft_shape(draft, batch)
        known = {facts["source_sha256"] for facts in draft["products"]}
        for identity in sorted({photo["sha256"] for photo in context.preparation["files"]} - known):
            _, current = current_facts(root, batch, identity)
            draft["products"].append(deepcopy(current["facts"]) if current else seed_facts(context, identity))
        update_document(root, relative, draft)
        return {"schema_version": 2, "kind": "product-facts-draft", "batch": batch,
                "draft_path": relative_path(root, path), "products": draft_summaries(context, draft),
                "new_approvals": 0, "production_ready": False}


def draft_summaries(context, draft):
    return [{"identity": facts["source_sha256"], "product_id": facts["product_id"],
             "issues": fact_issues(facts), "catalog_issues": catalog_conflicts(context.catalog.get(facts["source_sha256"], []))}
            for facts in draft["products"]]


def fact_provenance(context, origin, identity):
    catalog_path = rooted_path(context.root, Path("inbox") / context.batch / "products.csv")
    catalog = ({"path": relative_path(context.root, catalog_path), **snapshot(context.root, catalog_path.read_bytes())}
               if catalog_path.exists() else None)
    rows = [row for row in context.preparation["catalog"]["records"] if row.get("source_sha256") == identity]
    return {"submission": origin, "catalog": catalog, "imported_rows": rows}


def candidate_record(context, facts, origin):
    identity = facts["source_sha256"]
    previous_hash, previous, committed = fact_chain(context.root, context.batch, identity)
    unpublished = unpublished_fact_versions(context.root, context.batch, identity, committed)
    selected = {"facts": facts, "catalog_binding": context.catalog.get(identity, [])}
    fingerprint = digest_json(selected)
    if unpublished:
        return pending_fact_candidate(context, selected, origin, (previous_hash, previous, unpublished))
    if previous and previous["content_fingerprint"] == fingerprint:
        return previous_hash, previous
    candidate = {"schema_version": 2, "kind": "product-fact-version", "batch": context.batch, "identity": identity,
                 "sequence": previous["sequence"] + 1 if previous else 1, "previous_version": previous_hash,
                 "content_fingerprint": fingerprint, **selected,
                 "provenance": fact_provenance(context, origin, identity)}
    return digest_json(candidate), candidate


def pending_fact_candidate(context, selected, origin, publication):
    previous_hash, previous, unpublished = publication
    if len(unpublished) != 1:
        raise ValueError("Product-fact publication history is incomplete or was changed; preserve its files for review.")
    fingerprint = next(iter(unpublished))
    candidate = fact_version(context.root, context.batch, selected["facts"]["source_sha256"], fingerprint)
    if (candidate["previous_version"] != previous_hash
            or candidate["sequence"] != (previous["sequence"] + 1 if previous else 1)
            or candidate["content_fingerprint"] != digest_json(selected)
            or candidate["provenance"]["submission"] != origin):
        raise ValueError("An uncommitted product-fact version exists; retry its exact original submitted draft.")
    return fingerprint, candidate


def submit_facts(root, batch, relative):
    root = Path(root).resolve()
    with mutation_lock(root):
        path = rooted_path(root, relative)
        if path.suffix.lower() != ".json":
            raise ValueError("Product-facts draft must name a workspace-relative JSON file.")
        raw = path.read_bytes()
        draft = decoded_document(raw, path.name)
        draft_shape(draft, batch)
        if not draft["products"]:
            raise ValueError("Submit at least one product-fact candidate.")
        context = review_context(root, batch)
        for facts in draft["products"]:
            if facts["url"] and not destination_url(facts["url"]):
                raise ValueError("Product destination must be a safe HTTPS Framzia product URL.")
            photo_reference(context, facts["source_sha256"])
            if not photo_present(context, facts["source_sha256"]):
                raise ValueError("Selected photo bytes changed; prepare and review the current photo before submitting facts.")
        origin = {"path": relative_path(root, path), **snapshot(root, raw)}
        candidates = [candidate_record(context, facts, origin) for facts in draft["products"]]
        return publish_facts(context, candidates)


def publish_facts(context, candidates):
    refreshed = review_context(context.root, context.batch)
    for _, candidate in candidates:
        identity = candidate["identity"]
        if not photo_present(refreshed, identity) or refreshed.catalog.get(identity, []) != candidate["catalog_binding"]:
            raise ValueError("Selected source/product inputs changed during facts submission; retry after inputs settle.")
    summaries = []
    for fingerprint, candidate in candidates:
        folder = fact_folder(context.batch, candidate["identity"])
        manifest = immutable_bytes(context.root, folder / "versions" / f"{fingerprint}.json", json_bytes(candidate))
        update_document(context.root, folder / "current.json", {"version": fingerprint})
        summaries.append({"identity": candidate["identity"], "product_id": candidate["facts"]["product_id"],
                          "content_fingerprint": candidate["content_fingerprint"], "candidate_version": fingerprint,
                          "record_path": relative_path(context.root, manifest), "issues": fact_issues(candidate["facts"]),
                          "catalog_issues": catalog_conflicts(candidate["catalog_binding"])})
    return {"schema_version": 2, "kind": "product-facts-submission", "batch": context.batch,
            "products": summaries, "new_approvals": 0, "production_ready": False}
