import csv
import io
from pathlib import Path

from ..intake import EXTENSIONS
from ..storage import digest_bytes, digest_json, identifier
from .store import (decoded_document, image_record, immutable_bytes, json_bytes, mutation_lock, output_path, read_document,
                    relative_path, rooted_path, snapshot, source_image_paths, update_document, verified_snapshot)
from .validation import content_hash, envelope, nonempty_text, object_fields, parsed_sizes, record_id, selected_source


def batch_folder(root, batch):
    path = rooted_path(root, Path("inbox") / identifier(batch))
    if not path.is_dir():
        raise ValueError(f"Batch folder is missing: inbox/{batch}")
    return path


def batch_paths(root, batch):
    folder = batch_folder(root, batch)
    return [rooted_path(root, relative_path(root, path)) for path in sorted(folder.iterdir())
            if path.is_file() and (path.suffix.lower() in EXTENSIONS or path.name == "products.csv")]


def input_signatures(root, batch):
    return {path.name: digest_bytes(path.read_bytes()) for path in batch_paths(root, batch)}


def registry_for_batch(root, batch):
    path = output_path(root, Path(identifier(batch)) / "registry.json")
    if not path.exists():
        return {"schema_version": 2, "kind": "source-registry", "batch": batch, "sources": {}}
    registry = read_document(path)
    object_fields(registry, ("schema_version", "kind", "batch", "sources"), "V2 source registry")
    envelope(registry, "source-registry")
    if registry["batch"] != batch or not isinstance(registry["sources"], dict):
        raise ValueError("Invalid V2 source registry.")
    for fingerprint, source in registry["sources"].items():
        content_hash(fingerprint, "registry source identity")
        object_fields(source, ("sha256", "snapshot", "aliases", "media_type", "width_px", "height_px",
                               "source_kind", "review_status"), "V2 registry source")
        selected_source(source, fingerprint)
        verified_snapshot(root, source)
    return registry


def merge_sources(registry, sources):
    for source in sources:
        fingerprint = source["sha256"]
        if fingerprint not in registry["sources"]:
            registry["sources"][fingerprint] = source
        else:
            existing = registry["sources"][fingerprint]
            existing["aliases"] = sorted(set(existing["aliases"]) | set(source["aliases"]))


def imported_catalog(root, path, files):
    if path is None:
        return {"origin": None, "records": [], "issues": ["No product catalog supplied; physical facts remain unresolved."]}
    raw = path.read_bytes()
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    if not reader.fieldnames or "filename" not in reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError("products.csv requires unique column names including filename.")
    records, issues, filenames = [], [], set()
    for row in reader:
        if None in row:
            raise ValueError("products.csv contains more cells than its header declares.")
        facts = {field: (entry or "").strip() for field, entry in row.items()}
        filename = facts["filename"]
        if not filename or filename in filenames:
            raise ValueError("products.csv requires unique nonempty filenames.")
        filenames.add(filename)
        try:
            sizes = parsed_sizes(facts.get("sizes_cm", ""))
        except ValueError as error:
            issues.append(f"{filename}: {error}")
            sizes = []
        if filename not in files:
            issues.append(f"{filename}: catalog row has no current source file.")
        records.append({"filename": filename, "source_sha256": files.get(filename),
                        "product_id": facts.get("product_id", ""), "facts": facts,
                        "supported_print_sizes_cm": sizes, "verification": "unverified", "provenance": "imported_catalog"})
    return {"origin": {"path": relative_path(root, path), **snapshot(root, raw)}, "records": records, "issues": issues}


def legacy_document(root, path, references):
    path = rooted_path(root, relative_path(root, path))
    raw = path.read_bytes()
    origin = {"path": relative_path(root, path), **snapshot(root, raw)}
    references.append(origin)
    return decoded_document(raw, path.name), origin


def legacy_observations(root, destination, inventory, references):
    path = destination / "proposals.draft.json"
    if not path.exists():
        return []
    draft, origin = legacy_document(root, path, references)
    if not isinstance(draft, dict):
        raise ValueError("Legacy proposals.draft.json must contain an object.")
    lookup = legacy_source_lookup(inventory)
    notes = draft.get("visual_notes", {})
    if not isinstance(notes, dict) or not all(isinstance(note, str) for note in notes.values()):
        raise ValueError("Legacy visual_notes must be an object containing text observations.")
    return [{"artwork_id": artwork_id, "source_sha256": lookup.get(artwork_id), "text": note,
             "provenance": "legacy_observation_unverified", "origin": origin}
            for artwork_id, note in notes.items()]


def legacy_source_lookup(inventory):
    if not isinstance(inventory, dict) or not isinstance(inventory.get("artworks"), list):
        raise ValueError("Legacy inventory must contain an artworks list.")
    lookup = {}
    for artwork in inventory["artworks"]:
        if not isinstance(artwork, dict):
            raise ValueError("Legacy inventory artworks must be objects.")
        artwork_id = record_id(artwork.get("artwork_id"), "legacy artwork_id")
        lookup[artwork_id] = content_hash(artwork.get("sha256"), "legacy artwork SHA256")
    return lookup


def legacy_sets(root, destination, references):
    active_path = destination / "active_sets.json"
    if not active_path.exists():
        return [], []
    active, _ = legacy_document(root, active_path, references)
    if not isinstance(active, list):
        raise ValueError("Legacy active_sets.json must contain a list.")
    active = [record_id(set_id, "legacy set_id") for set_id in active]
    if len(set(active)) != len(active):
        raise ValueError("Legacy active_sets.json must contain distinct set IDs.")
    sets, decisions = [], []
    for set_id in active:
        set_root = destination / "sets" / identifier(set_id)
        pointer, _ = legacy_document(root, set_root / "current.json", references)
        object_fields(pointer, ("proposal_hash",), "legacy set pointer")
        proposal_hash = content_hash(pointer["proposal_hash"], "legacy proposal hash")
        folder = set_root / proposal_hash
        proposal, _ = legacy_document(root, folder / "proposal.json", references)
        if digest_json(proposal) != proposal_hash:
            raise ValueError("Legacy submitted proposal was edited; V2 cannot import it as intact history.")
        sets.append({"set_id": set_id, "proposal_hash": proposal_hash})
        for stage in ("set", "mockup"):
            path = folder / f"approval-{stage}.json"
            if path.exists():
                legacy_document(root, path, references)
        for language in ("ar", "en"):
            path = folder / "articles" / language / "approval-article.json"
            if path.exists():
                record, origin = legacy_document(root, path, references)
                decisions.append({"set_id": set_id, "language": language, "classification": "legacy_recorded_decision",
                                  "record": record, "origin": origin})
    return sets, decisions


def legacy_context(root, batch):
    legacy = {"classification": "historical_unverified", "batch_revision": None,
              "active_sets": [], "observations": [], "language_decisions": [], "references": []}
    path = rooted_path(root, Path("work") / batch / "current.json")
    if not path.exists():
        return legacy
    pointer, _ = legacy_document(root, path, legacy["references"])
    object_fields(pointer, ("revision",), "legacy batch pointer")
    revision = record_id(pointer["revision"], "legacy batch revision")
    destination = path.parent / revision
    inventory, _ = legacy_document(root, destination / "inventory.json", legacy["references"])
    legacy["batch_revision"] = revision
    legacy["observations"] = legacy_observations(root, destination, inventory, legacy["references"])
    legacy["active_sets"], legacy["language_decisions"] = legacy_sets(root, destination, legacy["references"])
    return legacy


def prepare(root, batch):
    root = Path(root).resolve()
    identifier(batch)
    with mutation_lock(root):
        registry = registry_for_batch(root, batch)
        paths = batch_paths(root, batch)
        image_paths = [path for path in paths if path.suffix.lower() in EXTENSIONS]
        if not image_paths:
            raise ValueError(f"No supported images found in inbox/{batch}.")
        records = [image_record(root, path) for path in image_paths]
        files = [{"path": relative_path(root, path), "sha256": record["sha256"]}
                 for path, record in zip(image_paths, records)]
        signatures = {path.name: record["sha256"] for path, record in zip(image_paths, records)}
        catalog_path = next((path for path in paths if path.name == "products.csv"), None)
        catalog = imported_catalog(root, catalog_path, signatures)
        if catalog["origin"]:
            signatures["products.csv"] = catalog["origin"]["sha256"]
        preparation = {"schema_version": 2, "kind": "preparation", "batch": batch, "complete": True,
                       "files": files, "input_signatures": signatures, "catalog": catalog,
                       "legacy": legacy_context(root, batch)}
        if signatures != input_signatures(root, batch):
            raise ValueError("Batch changed during V2 preparation; finish copying and run prepare again.")
        revision = digest_json(preparation)
        immutable_bytes(root, Path(batch) / "revisions" / f"{revision}.json", json_bytes(preparation))
        merge_sources(registry, records)
        update_document(root, Path(batch) / "registry.json", registry)
        update_document(root, Path(batch) / "current.json", {"revision": revision})
        return status(root, batch)


def current_preparation(root, batch):
    pointer = output_path(root, Path(identifier(batch)) / "current.json")
    if not pointer.exists():
        raise ValueError(f"Run 'v2 prepare {batch}' before requesting this V2 operation.")
    revision = pointer_fingerprint(pointer, "revision", "V2 preparation pointer")
    preparation = read_document(output_path(root, Path(batch) / "revisions" / f"{revision}.json"))
    if digest_json(preparation) != revision:
        raise ValueError("V2 preparation was modified or is incomplete; preserved revisions cannot be rewritten.")
    object_fields(preparation, ("schema_version", "kind", "batch", "complete", "files", "input_signatures",
                                "catalog", "legacy"), "V2 preparation")
    envelope(preparation, "preparation")
    if preparation["batch"] != batch or preparation["complete"] is not True:
        raise ValueError("Invalid V2 preparation record.")
    preparation_fields(preparation)
    return revision, preparation


def pointer_fingerprint(path, field, label):
    pointer = read_document(path)
    object_fields(pointer, (field,), label)
    return content_hash(pointer[field], label)


def preparation_fields(preparation):
    if not isinstance(preparation["files"], list) or not isinstance(preparation["input_signatures"], dict):
        raise ValueError("V2 preparation requires a files list and an input_signatures object.")
    for source in preparation["files"]:
        object_fields(source, ("path", "sha256"), "V2 prepared file")
        nonempty_text(source["path"], "V2 prepared file path")
        content_hash(source["sha256"], "V2 prepared file hash")
    catalog = object_fields(preparation["catalog"], ("origin", "records", "issues"), "V2 imported catalog")
    legacy = object_fields(preparation["legacy"], ("classification", "batch_revision", "active_sets", "observations",
                                                 "language_decisions", "references"), "V2 legacy context")
    for field in ("records", "issues"):
        if not isinstance(catalog[field], list):
            raise ValueError(f"V2 catalog.{field} must be a list.")
    for field in ("active_sets", "observations", "language_decisions", "references"):
        if not isinstance(legacy[field], list):
            raise ValueError(f"V2 legacy.{field} must be a list.")


def current_review_inputs(root, review):
    for relative, expected in review["source_inputs"].items():
        source = rooted_path(root, relative)
        if not source.is_file() or digest_bytes(source.read_bytes()) != expected:
            return False
    master_folder = rooted_path(root, review["masters"])
    if not master_folder.is_dir():
        return False
    actual_masters = {relative_path(root, source): digest_bytes(source.read_bytes())
                      for source in source_image_paths(root, master_folder)}
    return actual_masters == review["master_inputs"]


def source_review_fields(review, batch):
    object_fields(review, ("schema_version", "kind", "batch", "preparation_revision", "masters", "approval_status",
                           "new_approvals", "production_ready", "proposals", "ambiguous", "unsuitable", "unmatched",
                           "pairs_origin", "source_inputs", "master_inputs", "preview_files"), "V2 source review")
    envelope(review, "source-review")
    content_hash(review["preparation_revision"], "V2 source review preparation revision")
    if (review["batch"] != batch or review["approval_status"] != "not_recorded"
            or type(review["new_approvals"]) is not int or review["new_approvals"] != 0 or review["production_ready"] is not False):
        raise ValueError("V2 source reviews must remain unapproved proposals for this batch.")
    nonempty_text(review["masters"], "V2 source review masters path")
    for field in ("proposals", "ambiguous", "unsuitable", "unmatched"):
        if not isinstance(review[field], list):
            raise ValueError(f"V2 source review.{field} must be a list.")
    for field in ("source_inputs", "master_inputs", "preview_files"):
        if not isinstance(review[field], dict):
            raise ValueError(f"V2 source review.{field} must be an object.")
        for relative, fingerprint in review[field].items():
            nonempty_text(relative, f"V2 source review.{field} path")
            content_hash(fingerprint, f"V2 source review.{field} hash")


def source_review_status(root, batch, revision):
    summary = {"path": None, "proposed": 0, "ambiguous": 0, "unmatched": 0, "unsuitable": 0, "current": False}
    pointer = output_path(root, Path(batch) / "source-review-current.json")
    if not pointer.exists():
        return summary
    fingerprint = pointer_fingerprint(pointer, "review_hash", "V2 source review pointer")
    folder = Path(batch) / "source-reviews" / fingerprint
    path = output_path(root, folder / "review.json")
    review = read_document(path)
    if digest_json(review) != fingerprint:
        raise ValueError("V2 source review was modified; preserve its original record.")
    source_review_fields(review, batch)
    if review["pairs_origin"]:
        verified_snapshot(root, review["pairs_origin"])
    for filename, expected in review["preview_files"].items():
        if digest_bytes(output_path(root, folder / filename).read_bytes()) != expected:
            raise ValueError("V2 source review preview was modified.")
    inputs_current = current_review_inputs(root, review)
    return {"path": relative_path(root, path), "proposed": len(review["proposals"]),
            "ambiguous": len(review["ambiguous"]), "unmatched": len(review["unmatched"]),
            "unsuitable": len(review["unsuitable"]),
            "current": review["preparation_revision"] == revision and inputs_current}


def status(root, batch):
    from .article_progress import article_progress
    from .artistic_progress import artistic_progress
    from .reviews import review_counts
    from .wall_progress import wall_progress

    root = Path(root).resolve()
    identifier(batch)
    if not output_path(root, Path(batch) / "current.json").exists():
        return {"schema_version": 2, "kind": "v2-status", "batch": batch, "prepared": False,
                "preparation_complete": False, "production_ready": False, "new_approvals": 0,
                "next_actions": [f"Run python workflow.py v2 prepare {batch}."]}
    revision, preparation = current_preparation(root, batch)
    registry = registry_for_batch(root, batch)
    for source_file in preparation["files"]:
        if source_file["sha256"] not in registry["sources"]:
            raise ValueError("A prepared source identity is missing from the V2 registry.")
    references = list(preparation["legacy"]["references"])
    if preparation["catalog"]["origin"]:
        references.append(preparation["catalog"]["origin"])
    for reference in references:
        verified_snapshot(root, reference)
    current = preparation["input_signatures"] == input_signatures(root, batch)
    review = source_review_status(root, batch, revision)
    review["current"] = review["current"] and current
    next_actions = ["Review actual artwork-only masters and product-photo mappings; imported files are not approved masters.",
                    "Verify catalog identities, links, supported print sizes, outer frames and matting with evidence.",
                    f"Run python workflow.py v2 facts prepare {batch}, then submit and review exact fact versions.",
                    "Run v2 readiness for a declared proposal; full V2 production approval remains a later stage."]
    next_actions.extend([f"Use v2 observations context {batch} for bounded inspection groups, then submit actual image observations.",
                         "Submit artistically reasoned candidates and compare a shortlist before recording an exact creative decision."])
    next_actions.extend([f"Prepare 6–12-piece template drafts with v2 templates prepare {batch} --count COUNT; supply actual background rights and evidence.",
                         "Submit and review matching templates, render saved candidates, then review exact mockup versions."])
    next_actions.append("Use v2 articles brief for the selected candidate/template, then submit, audit and review Arabic and English independently.")
    if not current:
        next_actions.insert(0, f"Inputs changed: run python workflow.py v2 prepare {batch}.")
    if review["unsuitable"]:
        next_actions.insert(0, "Identical photo/master content is unsuitable clean-master evidence; provide actual artwork-only originals.")
    return {"schema_version": 2, "kind": "v2-status", "batch": batch, "prepared": True,
            "preparation_complete": True, "production_ready": False, "revision": revision, "files": len(preparation["files"]),
            "distinct_contents": len({source["sha256"] for source in preparation["files"]}),
            "registered_contents": len(registry["sources"]), "legacy_sets": len(preparation["legacy"]["active_sets"]),
            "legacy_language_decisions": len(preparation["legacy"]["language_decisions"]), "new_approvals": 0,
            "unverified_product_records": len(preparation["catalog"]["records"]),
            "unresolved_artwork_sources": len({source["sha256"] for source in preparation["files"]}),
            "source_inputs_current": current, "source_review": review, "next_actions": next_actions,
            **review_counts(root, batch), **artistic_progress(root, batch), **wall_progress(root, batch), **article_progress(root, batch)}
