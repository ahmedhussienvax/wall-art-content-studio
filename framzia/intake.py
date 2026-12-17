import csv
import io

from PIL import Image, UnidentifiedImageError

from .imaging import contact_sheets
from .storage import digest_bytes, digest_json, identifier, local_path, read_json, write_json

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"}


def batch_signature(batch_path):
    signatures = {}
    for path in sorted(batch_path.iterdir()):
        if path.is_file() and (path.suffix.lower() in EXTENSIONS or path.name == "products.csv"):
            local_path(batch_path, path.name)
            signatures[path.name] = digest_bytes(path.read_bytes())
    return signatures


def product_mapping(batch_path):
    path = batch_path / "products.csv"
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    mapping = {}
    for row in rows:
        filename = row.get("filename", "").strip()
        if not filename or filename in mapping:
            raise ValueError("products.csv needs unique, nonempty filename values.")
        mapping[filename] = {key: (entry or "").strip() for key, entry in row.items() if key}
    return mapping


def inventory_record(path, product):
    with Image.open(path) as source:
        source.load()
        width, height = source.size
        if source.getexif().get(274) in (5, 6, 7, 8):
            width, height = height, width
    return {"artwork_id": "art-" + digest_bytes(path.name.encode())[:12],
            "filename": path.name, "sha256": digest_bytes(path.read_bytes()),
            "width_px": width, "height_px": height, "product": product,
            "warnings": ["Low resolution: inspect before using"] if min(width, height) < 800 else []}


def batch_inventory(batch_path, signatures):
    mapping = product_mapping(batch_path)
    inventory, failures = [], []
    for filename in signatures:
        if filename == "products.csv":
            continue
        try:
            inventory.append(inventory_record(batch_path / filename, mapping.get(filename, {})))
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
            failures.append({"filename": filename, "error": str(error)})
    duplicates = {}
    for artwork in inventory:
        duplicates.setdefault(artwork["sha256"], []).append(artwork["artwork_id"])
    return {"artworks": inventory, "failures": failures,
            "duplicates": [group for group in duplicates.values() if len(group) > 1],
            "unmatched_metadata": sorted(set(mapping) - set(signatures))}


def write_review_inputs(destination, inventory):
    draft = {"visual_notes": {artwork["artwork_id"]: "" for artwork in inventory}, "sets": []}
    if not (destination / "proposals.draft.json").exists():
        write_json(destination / "proposals.draft.json", draft)
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["artwork_id", "filename", "product_id", "name", "url", "sizes_cm"])
    for artwork in inventory:
        writer.writerow([artwork["artwork_id"], artwork["filename"],
                         *[artwork["product"].get(key, "") for key in ("product_id", "name", "url", "sizes_cm")]])
    (destination / "inventory.csv").write_text(stream.getvalue(), encoding="utf-8")


def scan_batch(root, batch_path):
    identifier(batch_path.name)
    local_path(root / "inbox", batch_path.name)
    signatures = batch_signature(batch_path)
    if not any(name != "products.csv" for name in signatures):
        return
    revision = digest_json(signatures)[:20]
    batch_work = root / "work" / batch_path.name
    destination = batch_work / revision
    if not (destination / "inventory.json").exists():
        report = batch_inventory(batch_path, signatures)
        if batch_signature(batch_path) != signatures:
            raise ValueError(f"Batch {batch_path.name} changed during scan; retry after copying finishes.")
        destination.mkdir(parents=True, exist_ok=True)
        contact_sheets(batch_path, report["artworks"], destination)
        write_review_inputs(destination, report["artworks"])
        write_json(destination / "inventory.json", {"batch": batch_path.name, "revision": revision,
                                                   "signatures": signatures, **report})
    write_json(batch_work / "current.json", {"revision": revision})


def scan(root):
    (root / "inbox").mkdir(parents=True, exist_ok=True)
    for batch_path in sorted((root / "inbox").iterdir()):
        if batch_path.is_dir():
            scan_batch(root, batch_path)


def current_batch(root, batch):
    batch_work = root / "work" / identifier(batch)
    revision = identifier(read_json(batch_work / "current.json")["revision"])
    destination = batch_work / revision
    report = read_json(destination / "inventory.json")
    if batch_signature(root / "inbox" / batch) != report["signatures"]:
        raise ValueError("Batch changed. Run scan and review the new revision; old approvals do not carry over.")
    return destination, report
