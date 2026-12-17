from html import escape
import io
from pathlib import Path

from PIL import Image, ImageOps

from ..storage import digest_bytes, digest_json, identifier
from .registry import current_preparation, current_review_inputs, input_signatures, merge_sources, registry_for_batch
from .store import (decoded_document, image_record, immutable_bytes, json_bytes, mutation_lock, output_path,
                    relative_path, rooted_path, snapshot, source_image_paths, update_document, verified_snapshot)
from .validation import content_hash, envelope, object_fields


def master_files(root, masters):
    folder = rooted_path(root, masters)
    if not folder.is_dir() or folder.is_relative_to(root / "work" / "v2"):
        raise ValueError("--masters must name an input directory in the workspace, outside work/v2.")
    files = source_image_paths(root, folder)
    if not files:
        raise ValueError("The masters directory contains no supported images.")
    return folder, files


def mapping_candidate(photo, master, method):
    return {"photo": photo["path"], "photo_sha256": photo["sha256"],
            "master": master["aliases"][0], "master_sha256": master["sha256"],
            "method": method, "status": "proposed"}


def classify_candidate(candidate, review):
    if candidate["photo_sha256"] == candidate["master_sha256"]:
        review["unsuitable"].append({**candidate, "status": "unsuitable", "reason": "identical_content"})
    else:
        review["proposals"].append(candidate)


def filename_suggestions(files, masters, review):
    for photo in files:
        photo_name = Path(photo["path"]).name.casefold()
        matches = [master for master in masters if Path(master["aliases"][0]).name.casefold() == photo_name]
        method = "exact_filename"
        if not matches:
            matches = [master for master in masters
                       if Path(master["aliases"][0]).stem.casefold() == Path(photo_name).stem.casefold()]
            method = "exact_stem"
        if len(matches) == 1:
            classify_candidate(mapping_candidate(photo, matches[0], method), review)
        elif matches:
            review["ambiguous"].append({"photo": photo["path"], "photo_sha256": photo["sha256"],
                                        "candidates": [{"master": master["aliases"][0], "master_sha256": master["sha256"]}
                                                       for master in matches]})
        else:
            review["unmatched"].append({"photo": photo["path"], "photo_sha256": photo["sha256"]})
    resolve_alias_conflicts(files, review)


def conflicting_candidates(review):
    candidates = {}
    for record in review["proposals"] + review["ambiguous"]:
        choices = candidates.setdefault(record["photo_sha256"], {})
        for candidate in record.get("candidates", [record]):
            choices[candidate["master"]] = {field: candidate[field] for field in ("master", "master_sha256")}
    return {fingerprint: [choices[path] for path in sorted(choices)]
            for fingerprint, choices in candidates.items()
            if len({candidate["master_sha256"] for candidate in choices.values()}) > 1}


def resolve_alias_conflicts(files, review):
    conflicts = conflicting_candidates(review)
    for category in ("proposals", "ambiguous", "unmatched"):
        review[category] = [record for record in review[category] if record["photo_sha256"] not in conflicts]
    for photo in files:
        if photo["sha256"] in conflicts:
            review["ambiguous"].append({"photo": photo["path"], "photo_sha256": photo["sha256"],
                                        "reason": "multiple_master_identities", "candidates": conflicts[photo["sha256"]]})


def explicit_pairs(root, pairs, files, masters, review):
    path = rooted_path(root, pairs)
    if path.suffix.lower() != ".json":
        raise ValueError("--pairs must name a workspace-relative JSON manifest.")
    raw = path.read_bytes()
    document = decoded_document(raw, path.name)
    object_fields(document, ("schema_version", "kind", "pairs"), "source pairs")
    envelope(document, "source-pairs")
    if not isinstance(document["pairs"], list) or not document["pairs"]:
        raise ValueError("The source-pairs manifest must include at least one pair.")
    photos = {photo["path"]: photo for photo in files}
    master_lookup = {master["aliases"][0]: master for master in masters}
    assigned, identities = set(), {}
    for pair in document["pairs"]:
        object_fields(pair, ("photo", "master", "photo_sha256", "master_sha256"), "source pair")
        photo = relative_path(root, rooted_path(root, pair["photo"]))
        master = relative_path(root, rooted_path(root, pair["master"]))
        if photo not in photos or master not in master_lookup or photo in assigned:
            raise ValueError("Each explicit pair needs one current batch photo and one master from --masters, without duplicate photos.")
        for field in ("photo_sha256", "master_sha256"):
            content_hash(pair[field], field)
        if pair["photo_sha256"] != photos[photo]["sha256"] or pair["master_sha256"] != master_lookup[master]["sha256"]:
            raise ValueError("Source pair hash mismatch: an input changed or the supplied identity is incorrect.")
        previous = identities.get(pair["photo_sha256"])
        if previous and previous != pair["master_sha256"]:
            raise ValueError("Aliases of identical photo content cannot claim different clean masters.")
        identities[pair["photo_sha256"]] = pair["master_sha256"]
        assigned.add(photo)
        classify_candidate(mapping_candidate(photos[photo], master_lookup[master], "explicit_manifest"), review)
    review["unmatched"] = [{"photo": photo["path"], "photo_sha256": photo["sha256"]}
                           for photo in files if photo["path"] not in assigned]
    return {"path": relative_path(root, path), **snapshot(root, raw)}


def thumbnail(content):
    with Image.open(io.BytesIO(content)) as source:
        oriented = ImageOps.exif_transpose(source).convert("RGBA")
        oriented.thumbnail((400, 400), Image.Resampling.LANCZOS)
        preview = Image.new("RGB", (400, 400), "#f3f1ea")
        preview.paste(oriented, ((400 - oriented.width) // 2, (400 - oriented.height) // 2), oriented)
        encoded = io.BytesIO()
        preview.save(encoded, format="JPEG", quality=88)
        return encoded.getvalue()


def source_figure(path, fingerprint, label):
    return (f'<figure><img src="images/{fingerprint}.jpg" alt="{escape(label, quote=True)}" width="400" height="400">'
            f'<figcaption><strong>{escape(label)}</strong><p dir="auto">{escape(path)}</p>'
            f'<code>{fingerprint}</code><p><a href="../../../blobs/{fingerprint}" download>Original snapshot</a></p>'
            '</figcaption></figure>')


def review_html(review):
    cards = []
    for category, records in (("Proposed mapping — owner review required", review["proposals"]),
                              ("Unsuitable: photo and master have identical content", review["unsuitable"]),
                              ("Ambiguous filename match — no mapping selected", review["ambiguous"]),
                              ("No candidate master found", review["unmatched"])):
        for record in records:
            photo = source_figure(record["photo"], record["photo_sha256"], "Product photo")
            candidates = record.get("candidates", [record] if "master" in record else [])
            masters = "".join(source_figure(candidate["master"], candidate["master_sha256"], "Candidate artwork-only master")
                              for candidate in candidates)
            cards.append(f'<section><h2>{escape(category)}</h2><div class="pair">{photo}{masters}</div></section>')
    return ('''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex,nofollow">
<title>Framzia source mapping review</title><style>
body{font-family:system-ui,sans-serif;background:#f6f3ec;color:#282923;margin:0;padding:2rem}
main{max-width:1100px;margin:auto}h1{font-size:2rem}section{padding:1rem;margin:1.5rem 0;background:white;border:1px solid #d2d2c9}
.pair{display:flex;flex-wrap:wrap;gap:1rem}figure{margin:0;flex:1 1 260px;min-width:0;max-width:480px}
img{width:100%;height:auto;object-fit:contain}code{overflow-wrap:anywhere;font-size:.75rem}p{overflow-wrap:anywhere;line-height:1.5}
</style></head><body><main><h1>Source mapping review</h1>
<p>Proposals only. Filename matches do not prove product identity or artwork-only quality. No owner approval has been recorded.</p>
<p>Compare the exact sources below. Identical photo/master hashes are unsuitable evidence of a clean original.
Previews are resized for review; immutable snapshots retain the original bytes. Nothing is cropped or background-removed.</p>'''
            + "".join(cards) + "</main></body></html>").encode("utf-8")


def review_previews(root, review, registry):
    fingerprints = set()
    for category in ("proposals", "unsuitable", "ambiguous", "unmatched"):
        for record in review[category]:
            fingerprints.add(record["photo_sha256"])
            if "master_sha256" in record:
                fingerprints.add(record["master_sha256"])
            fingerprints.update(candidate["master_sha256"] for candidate in record.get("candidates", []))
    previews = {f"images/{fingerprint}.jpg": thumbnail(verified_snapshot(root, registry["sources"][fingerprint]))
                for fingerprint in sorted(fingerprints)}
    previews["review.html"] = review_html(review)
    return previews


def sources(root, batch, masters, pairs=None):
    root = Path(root).resolve()
    identifier(batch)
    with mutation_lock(root):
        revision, preparation = current_preparation(root, batch)
        if preparation["input_signatures"] != input_signatures(root, batch):
            raise ValueError(f"Batch changed; run v2 prepare {batch} before source mapping.")
        registry = registry_for_batch(root, batch)
        folder, files = master_files(root, masters)
        master_records = [image_record(root, path) for path in files]
        review = {"schema_version": 2, "kind": "source-review", "batch": batch, "preparation_revision": revision,
                  "masters": relative_path(root, folder), "approval_status": "not_recorded", "new_approvals": 0,
                  "production_ready": False,
                  "proposals": [], "ambiguous": [], "unsuitable": [], "unmatched": []}
        review["pairs_origin"] = explicit_pairs(root, pairs, preparation["files"], master_records, review) if pairs else None
        if pairs is None:
            filename_suggestions(preparation["files"], master_records, review)
        review["source_inputs"] = {photo["path"]: photo["sha256"] for photo in preparation["files"]}
        review["master_inputs"] = {master["aliases"][0]: master["sha256"] for master in master_records}
        review["source_inputs"].update(review["master_inputs"])
        if review["pairs_origin"]:
            review["source_inputs"][review["pairs_origin"]["path"]] = review["pairs_origin"]["sha256"]
        merge_sources(registry, master_records)
        previews = review_previews(root, review, registry)
        if preparation["input_signatures"] != input_signatures(root, batch) or not current_review_inputs(root, review):
            raise ValueError("A source changed during source review preparation; retry after copying finishes.")
        review["preview_files"] = {filename: digest_bytes(content) for filename, content in previews.items()}
        fingerprint = digest_json(review)
        destination = Path(batch) / "source-reviews" / fingerprint
        for filename, content in previews.items():
            immutable_bytes(root, destination / filename, content)
        manifest = immutable_bytes(root, destination / "review.json", json_bytes(review))
        update_document(root, Path(batch) / "registry.json", registry)
        update_document(root, Path(batch) / "source-review-current.json", {"review_hash": fingerprint})
        return {**review, "review_hash": fingerprint, "manifest_path": relative_path(root, manifest),
                "review_path": relative_path(root, output_path(root, destination / "review.html"))}


def validate_source_mapping(root, batch, draft):
    """Inspect every declared mapping without publishing or recording decisions."""
    from .registry import batch_paths
    from .wall_geometry import MAX_INPUT_BYTES
    from .wall_raster import decode_raster
    if draft.get('batch') != batch or not isinstance(draft.get('mappings'), list):
        raise ValueError('Source mapping draft must belong to this batch and contain mappings.')
    if not draft['mappings']:
        raise ValueError('Submit at least one source mapping.')
    photos = {path.resolve() for path in batch_paths(root, batch) if path.name != 'products.csv'}
    pairs, seen = [], set()
    for mapping in draft['mappings']:
        if not isinstance(mapping, dict):
            raise ValueError('Every source mapping must be an object.')
        photo = rooted_path(root, mapping.get('photo') or mapping.get('source'))
        master = rooted_path(root, mapping.get('master'))
        if photo not in photos or photo in seen:
            raise ValueError('Source photo must be a unique current input in the selected batch.')
        references = []
        for path, field in ((photo, 'photo_sha256'), (master, 'master_sha256')):
            if not path.is_file():
                role = 'Master image' if field == 'master_sha256' else 'Source photo'
                raise ValueError(f'{role} not found: {relative_path(root, path)}')
            if not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > MAX_INPUT_BYTES:
                raise ValueError('Mappings require bounded regular images without hard links.')
            raw = path.read_bytes()
            decode_raster(raw)
            fingerprint = digest_bytes(raw)
            if mapping.get(field) and mapping[field] != fingerprint:
                raise ValueError(f'Source mapping {field} does not match current image bytes.')
            references.append(fingerprint)
        if references[0] == references[1]:
            raise ValueError('Unsuitable mapping: photo and master have identical content.')
        pairs.append({'photo': relative_path(root, photo), 'master': relative_path(root, master),
                      'photo_sha256': references[0], 'master_sha256': references[1]})
        seen.add(photo)
    return pairs


def submit_source_mapping(root, batch, relative=None):
    root = Path(root).resolve()
    identifier(batch)
    with mutation_lock(root):
        draft_path = output_path(root, relative) if relative else output_path(root, Path(batch) / "source-mapping.draft.json")
        if not draft_path.is_file():
            draft_path = output_path(root, Path(batch) / "sources-draft.json")
        if not draft_path.is_file():
            raise ValueError("No source mapping draft found to submit. Save a source mapping draft first.")
        draft = decoded_document(draft_path.read_bytes(), draft_path.name)
        mappings = draft.get("mappings", [])
        if not mappings:
            raise ValueError("Submit at least one source mapping.")

        masters = draft.get("masters", "masters")
        pairs = validate_source_mapping(root, batch, draft)

        if not pairs:
            raise ValueError("No valid photo-to-master mappings found to submit.")

        pairs_manifest = {
            "schema_version": 2,
            "kind": "source-pairs",
            "pairs": pairs,
        }
        pairs_rel = Path(batch) / "source-pairs.submitted.json"
        update_document(root, pairs_rel, pairs_manifest)
        pairs_file = output_path(root, pairs_rel)
        res = sources(root, batch, masters, pairs=relative_path(root, pairs_file))
        return res
