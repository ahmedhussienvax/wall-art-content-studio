import csv
import io
from dataclasses import dataclass
from pathlib import Path

from ..storage import digest_bytes, digest_json, identifier
from .registry import (batch_paths, current_preparation, pointer_fingerprint, registry_for_batch,
                       source_review_fields)
from .store import (output_path, read_document, relative_path, rooted_path, source_image_paths,
                    verified_snapshot)
from .validation import content_hash, object_fields


@dataclass
class ReviewContext:
    root: Path
    batch: str
    preparation: dict
    registry: dict
    photos: dict
    catalog: dict
    source_review: dict | None
    source_review_hash: str | None
    masters: dict


def source_review_record(root, batch):
    pointer = output_path(root, Path(batch) / "source-review-current.json")
    if not pointer.exists():
        return None, None
    fingerprint = pointer_fingerprint(pointer, "review_hash", "V2 source review pointer")
    folder = Path(batch) / "source-reviews" / fingerprint
    review = read_document(output_path(root, folder / "review.json"))
    if digest_json(review) != fingerprint:
        raise ValueError("V2 source review integrity failure: immutable review was modified.")
    source_review_fields(review, batch)
    if review["pairs_origin"]:
        verified_snapshot(root, review["pairs_origin"])
    for filename, expected in review["preview_files"].items():
        if digest_bytes(output_path(root, folder / filename).read_bytes()) != expected:
            raise ValueError("V2 source review preview integrity failure.")
    validate_source_candidates(root, review)
    return fingerprint, review


def validate_source_candidates(root, review):
    for category in ("proposals", "unsuitable", "ambiguous", "unmatched"):
        for candidate in review[category]:
            if not isinstance(candidate, dict):
                raise ValueError("V2 source mapping candidate must be an object.")
            validate_mapping_input(root, review, candidate, "photo")
            for master in candidate.get("candidates", [candidate] if "master" in candidate else []):
                validate_mapping_input(root, review, master, "master")
            if category == "proposals":
                object_fields(candidate, ("photo", "photo_sha256", "master", "master_sha256", "method", "status"),
                              "V2 source mapping candidate")
                if candidate["status"] != "proposed" or candidate["method"] not in (
                        "exact_filename", "exact_stem", "explicit_manifest"):
                    raise ValueError("V2 mapping candidates cannot contain decisions or unknown matching methods.")


def validate_mapping_input(root, review, candidate, role):
    fingerprint = content_hash(candidate.get(f"{role}_sha256"), f"mapping {role} SHA256")
    relative = relative_path(root, rooted_path(root, candidate.get(role)))
    inputs = review["master_inputs"] if role == "master" else review["source_inputs"]
    if inputs.get(relative) != fingerprint:
        raise ValueError(f"Source review {role} does not match its immutable input provenance.")


def live_photos(root, batch):
    return {relative_path(root, path): digest_bytes(path.read_bytes()) for path in batch_paths(root, batch)
            if path.name != "products.csv"}


def catalog_rows(root, batch):
    path = rooted_path(root, Path("inbox") / batch / "products.csv")
    if not path.exists():
        return []
    reader = csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"), newline=""))
    if not reader.fieldnames or "filename" not in reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError("products.csv requires unique column names including filename.")
    rows, names = [], set()
    for row in reader:
        if None in row:
            raise ValueError("products.csv contains more cells than its header declares.")
        cleaned = {field: (entry or "").strip() for field, entry in row.items()}
        filename = cleaned["filename"]
        if not filename or filename in names:
            raise ValueError("products.csv requires unique nonempty filenames.")
        names.add(filename)
        rows.append(cleaned)
    return rows


def row_identity(batch, row, photos, registry):
    relative = (Path("inbox") / batch / row["filename"]).as_posix()
    if relative in photos:
        return photos[relative]
    current = set(photos.values())
    matches = [fingerprint for fingerprint, source in registry["sources"].items()
               if relative in source["aliases"] and fingerprint in current]
    return matches[0] if len(matches) == 1 else None


def catalog_bindings(root, batch, photos, registry):
    bindings = {}
    for row in catalog_rows(root, batch):
        fingerprint = row_identity(batch, row, photos, registry)
        if fingerprint:
            fields = {key: entry for key, entry in row.items() if key != "filename"}
            bindings.setdefault(fingerprint, {})[digest_json(fields)] = fields
    return {fingerprint: [rows[key] for key in sorted(rows)] for fingerprint, rows in bindings.items()}


def current_masters(root, review):
    if review is None:
        return {}
    folder = rooted_path(root, review["masters"])
    if not folder.is_dir():
        return {}
    return {relative_path(root, path): digest_bytes(path.read_bytes()) for path in source_image_paths(root, folder)}


def review_context(root, batch):
    root = Path(root).resolve()
    identifier(batch)
    _, preparation = current_preparation(root, batch)
    registry = registry_for_batch(root, batch)
    photos = live_photos(root, batch)
    review_hash, source_review = source_review_record(root, batch)
    catalog = catalog_bindings(root, batch, photos, registry)
    return ReviewContext(root, batch, preparation, registry, photos, catalog, source_review, review_hash,
                         current_masters(root, source_review))


def photo_reference(context, identity):
    content_hash(identity, "source-photo identity")
    known = {source["sha256"] for source in context.preparation["files"]}
    if identity not in known or identity not in context.registry["sources"]:
        raise ValueError("Source-photo identity is not in this prepared batch; run v2 prepare after changing inputs.")
    return context.registry["sources"][identity]


def photo_present(context, identity):
    return identity in context.photos.values()


def photo_aliases(context, identity):
    return sorted(path for path, fingerprint in context.photos.items() if fingerprint == identity)
