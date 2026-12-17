"""Read-only mapping of legacy records to exact prepared V2 identities."""
from pathlib import Path

from .. import pipeline
from ..editorial import verify_export
from ..storage import digest_json, identifier
from .registry import current_preparation, input_signatures, registry_for_batch, status
from .store import verified_snapshot
from .transfer_store import (
    DEFAULT_LIMITS,
    contained,
    direct,
    fingerprint,
    inventory,
    read_manifest,
    require,
)


def legacy_sets(root, batch):
    pointer = contained(root, f"work/{batch}/current.json")
    if not pointer.exists():
        return []
    revision = read_manifest(pointer)["revision"]
    folder = contained(root, f"work/{batch}/{identifier(revision)}")
    active_path = folder / "active_sets.json"
    if not active_path.exists():
        return []
    from .store import read_document
    active = read_document(active_path)
    require(isinstance(active, list) and len(set(active)) == len(active), "Legacy active sets must be a distinct list.")
    records = []
    for set_id in active:
        path = contained(folder, "sets/" + identifier(set_id))
        proposal_hash = read_manifest(path / "current.json")["proposal_hash"]
        proposal = read_manifest(contained(path, str(proposal_hash) + "/proposal.json"))
        require(digest_json(proposal) == proposal_hash, "Legacy proposal hash mismatch.")
        records.append({"set_id": set_id, "proposal_hash": proposal_hash,
                        "languages": {language: legacy_language(root, batch, set_id, language)
                                      for language in ("ar", "en")}})
    return records


def legacy_language(root, batch, set_id, language):
    review = pipeline.review_state(root, batch, set_id, "article", language)
    review["files"] = [direct(Path(path)).relative_to(root).as_posix() for path in review["files"]]
    review["errors"] = [message.replace(str(root), ".") for message in review["errors"]]
    return review


def legacy_exports(root, batch):
    folder = contained(root, "exports/" + batch)
    if not folder.exists():
        return []
    records = []
    for manifest_path in sorted(folder.glob("*/*/manifest.json")):
        manifest = read_manifest(manifest_path)
        verify_export(manifest_path.parent, manifest["article_hashes"])
        records.append({"path": manifest_path.parent.relative_to(root).as_posix(), "set_id": manifest["set_id"],
                        "manifest_hash": digest_json(manifest), "verified": True, "classification": "historical_export"})
    return records


def imported_references(root, preparation):
    references = preparation["legacy"]["references"][:]
    if preparation["catalog"]["origin"]:
        references.append(preparation["catalog"]["origin"])
    checked = []
    for reference in references:
        verified_snapshot(root, reference)
        path = contained(root, reference["path"])
        from .transfer_store import file_record
        current = path.is_file() and file_record(path, DEFAULT_LIMITS["max_bytes"])["sha256"] == reference["sha256"]
        checked.append({"path": reference["path"], "sha256": reference["sha256"], "snapshot": reference["snapshot"],
                        "classification": "already_imported" if current else "stale_or_missing_original"})
    return checked


def migration_details(root, batch):
    summary = status(root, batch)
    signatures = input_signatures(root, batch)
    registry = registry_for_batch(root, batch)
    aliases = [{"path": f"inbox/{batch}/{name}", "sha256": digest, "registered": digest in registry["sources"]}
               for name, digest in sorted(signatures.items()) if name != "products.csv"]
    sets, exports = legacy_sets(root, batch), legacy_exports(root, batch)
    references, revision, imported_sets = [], None, []
    blockers = [] if summary["prepared"] else [f"V2 preparation is missing; run python workflow.py v2 prepare {batch}."]
    if summary["prepared"]:
        revision, preparation = current_preparation(root, batch)
        references = imported_references(root, preparation)
        imported_sets = preparation["legacy"]["active_sets"]
        if not summary["source_inputs_current"]:
            blockers.append("Current input bytes differ from the saved V2 preparation.")
        if any(record["classification"] != "already_imported" for record in references):
            blockers.append("Imported historical references differ from current original records; prepare a fresh revision after inspection.")
    for record in sets:
        record["classification"] = "already_imported" if {key: record[key] for key in ("set_id", "proposal_hash")} in imported_sets else "missing_or_stale_import"
    if any(record["classification"] != "already_imported" for record in sets):
        blockers.append("One or more current legacy sets need a fresh V2 historical import.")
    return {"batch": batch, "prepared_revision": revision, "aliases": aliases, "legacy_sets": sets, "legacy_exports": exports,
            "imported_references": references, "v2_status": summary, "migration_ready": not blockers,
            "blockers": blockers, "production_prerequisites": summary["next_actions"],
            "next_commands": [["python", "workflow.py", "v2", "status", batch], ["python", "workflow.py", "v2", "automation", "status", batch]]}


def migration(root, batch):
    root, batch = direct(root), identifier(batch)
    before = inventory(root, DEFAULT_LIMITS)
    report = migration_details(root, batch)
    require(inventory(root, DEFAULT_LIMITS) == before, "Workspace changed during migration assessment; retry without concurrent editors.")
    return {"schema_version": 2, "kind": "migration-assessment", "passed": True, "read_only": True,
            "workspace_fingerprint": fingerprint(before), **report, "new_approvals": 0, "production_ready": False,
            "historical_decisions_are_new_authority": False}
