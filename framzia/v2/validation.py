import json
import math

from ..storage import digest_json, identifier
from .store import read_document, relative_input_path, rooted_path


def object_fields(document, required, label, optional=()):
    if not isinstance(document, dict):
        raise ValueError(f"{label} must be an object.")
    missing = set(required) - document.keys()
    unknown = document.keys() - set(required) - set(optional)
    if missing or unknown:
        raise ValueError(f"{label}: missing fields {sorted(missing)}; unknown fields {sorted(unknown)}.")
    return document


def nonempty_text(content, label):
    if not isinstance(content, str) or not content.strip():
        raise ValueError(f"{label} must be nonempty text.")
    return content


def number_cm(number, label):
    if isinstance(number, bool) or not isinstance(number, (int, float)):
        raise ValueError(f"{label} must be a finite nonnegative number.")
    try:
        finite = math.isfinite(number)
    except OverflowError:
        finite = False
    if not finite or number < 0:
        raise ValueError(f"{label} must be a finite nonnegative number within the supported numeric range.")
    return number


def positive_cm(number, label):
    number_cm(number, label)
    if number <= 0:
        raise ValueError(f"{label} must be positive.")
    return number


def record_id(content, label):
    nonempty_text(content, label)
    try:
        return identifier(content)
    except ValueError as error:
        raise ValueError(f"{label}: {error}") from error


def content_hash(content, label):
    if (not isinstance(content, str) or len(content) != 64
            or any(char not in "0123456789abcdef" for char in content)):
        raise ValueError(f"{label} must be a lowercase SHA256 fingerprint.")
    return content


def dimensions(size, label):
    object_fields(size, ("width_cm", "height_cm"), label)
    for field in ("width_cm", "height_cm"):
        positive_cm(size[field], f"{label}.{field}")


def parsed_sizes(raw_sizes):
    if not isinstance(raw_sizes, str):
        raise ValueError("sizes_cm must use text such as 30x40;45x60, or be absent while unknown.")
    sizes = []
    if not raw_sizes.strip():
        return sizes
    for raw_size in raw_sizes.split(";"):
        try:
            width, height = (float(part.strip()) for part in raw_size.lower().split("x"))
        except ValueError as error:
            raise ValueError(f"Invalid sizes_cm entry: {raw_size}") from error
        if not all(math.isfinite(length) and length > 0 for length in (width, height)):
            raise ValueError(f"Invalid sizes_cm entry: {raw_size}")
        sizes.append({"width_cm": width, "height_cm": height})
    return sizes


def borders(border, label):
    object_fields(border, ("left", "right", "top", "bottom"), label)
    for side, thickness in border.items():
        number_cm(thickness, f"{label}.{side}")


def envelope(document, kind):
    if document.get("schema_version") != 2 or type(document.get("schema_version")) is not int:
        raise ValueError("schema_version must be the integer 2.")
    if document.get("kind") != kind:
        raise ValueError(f"kind must be '{kind}'.")


def slot_geometry(slot, wall):
    object_fields(slot, ("slot_id", "x_cm", "y_cm", "print", "outer_frame", "mat_cm", "frame_cm"), "slot")
    label = f"slot {record_id(slot['slot_id'], 'slot_id')}"
    for field in ("x_cm", "y_cm"):
        number_cm(slot[field], f"{label}.{field}")
    for field in ("print", "outer_frame"):
        dimensions(slot[field], f"{label}.{field}")
    for field in ("mat_cm", "frame_cm"):
        borders(slot[field], f"{label}.{field}")
    for axis, sides, origin in (("width_cm", ("left", "right"), "x_cm"),
                                ("height_cm", ("top", "bottom"), "y_cm")):
        expected = slot["print"][axis] + sum(slot[field][side] for field in ("mat_cm", "frame_cm") for side in sides)
        positive_cm(expected, f"{label}.outer_frame.{axis} total")
        if not math.isclose(expected, slot["outer_frame"][axis], rel_tol=1e-9, abs_tol=1e-9):
            raise ValueError(f"{label}: outer frame must equal print plus mat and frame borders.")
        if slot[origin] + slot["outer_frame"][axis] > wall[axis] + 1e-9:
            raise ValueError(f"{label}: outer frame is out of wall bounds.")


def slot_separation(slots, minimum_gap):
    for index, left in enumerate(slots):
        for right in slots[index + 1:]:
            overlap_x = min(left["x_cm"] + left["outer_frame"]["width_cm"],
                            right["x_cm"] + right["outer_frame"]["width_cm"]) - max(left["x_cm"], right["x_cm"])
            overlap_y = min(left["y_cm"] + left["outer_frame"]["height_cm"],
                            right["y_cm"] + right["outer_frame"]["height_cm"]) - max(left["y_cm"], right["y_cm"])
            if overlap_x > 1e-9 and overlap_y > 1e-9:
                raise ValueError(f"Slots {left['slot_id']} and {right['slot_id']} overlap.")
            gap = math.hypot(max(-overlap_x, 0), max(-overlap_y, 0))
            if gap + 1e-9 < minimum_gap:
                raise ValueError(f"Slots {left['slot_id']} and {right['slot_id']} violate minimum_gap_cm.")


def validate_layout(layout):
    object_fields(layout, ("schema_version", "kind", "layout_id", "version", "units", "coordinate_origin",
                           "wall", "minimum_gap_cm", "slots"), "layout")
    envelope(layout, "layout")
    record_id(layout["layout_id"], "layout_id")
    if type(layout["version"]) is not int or layout["version"] < 1:
        raise ValueError("layout.version must be a positive integer.")
    if layout["units"] != "cm" or layout["coordinate_origin"] != "top-left":
        raise ValueError("Layouts require cm units and a top-left coordinate origin.")
    wall = object_fields(layout["wall"], ("width_cm", "height_cm", "scale", "evidence"), "wall")
    for axis in ("width_cm", "height_cm"):
        positive_cm(wall[axis], f"wall.{axis}")
    if wall["scale"] not in ("illustrative", "measured") or not isinstance(wall["evidence"], str):
        raise ValueError("wall.scale must be illustrative or measured, with text evidence.")
    if wall["scale"] == "measured":
        nonempty_text(wall["evidence"], "measured wall evidence")
    number_cm(layout["minimum_gap_cm"], "minimum_gap_cm")
    if not isinstance(layout["slots"], list) or not layout["slots"]:
        raise ValueError("layout.slots must declare at least one slot.")
    for slot in layout["slots"]:
        slot_geometry(slot, wall)
    slot_ids = [slot["slot_id"] for slot in layout["slots"]]
    if len(set(slot_ids)) != len(slot_ids):
        raise ValueError("layout slot_id values must be unique.")
    slot_separation(layout["slots"], layout["minimum_gap_cm"])


def validate_presentation(presentation):
    object_fields(presentation, ("fit", "crop"), "presentation")
    if presentation["fit"] != "contain":
        raise ValueError("presentation.fit currently supports contain only.")
    crop = presentation["crop"]
    if crop is None:
        return
    object_fields(crop, ("units", "x", "y", "width", "height"), "crop")
    if crop["units"] != "normalized":
        raise ValueError("crop.units must be normalized fractions of the source.")
    for field in ("x", "y"):
        number_cm(crop[field], f"crop.{field}")
    for field in ("width", "height"):
        positive_cm(crop[field], f"crop.{field}")
    if crop["x"] + crop["width"] > 1 or crop["y"] + crop["height"] > 1:
        raise ValueError("crop must fit within the source's normalized bounds.")


def selected_source(source, fingerprint):
    object_fields(source, ("sha256", "source_kind", "review_status"), "selected source",
                  ("aliases", "snapshot", "media_type", "width_px", "height_px"))
    if source["sha256"] != fingerprint:
        raise ValueError("Selected source key must match its SHA256 identity.")
    if source["source_kind"] not in ("artwork_master", "product_photo", "unknown"):
        raise ValueError("source_kind must be artwork_master, product_photo or unknown.")
    if source["review_status"] != "unreviewed":
        raise ValueError("Declared source review_status must remain unreviewed; use separate V2 decision records for authority.")
    source_metadata(source)
    return {field: source[field] for field in ("sha256", "source_kind", "review_status")}


def source_metadata(source):
    for field in ("width_px", "height_px"):
        if field in source and (type(source[field]) is not int or source[field] <= 0):
            raise ValueError(f"selected source.{field} must be a positive integer.")
    if "media_type" in source:
        nonempty_text(source["media_type"], "selected source.media_type")
    if "snapshot" in source:
        relative_input_path(nonempty_text(source["snapshot"], "selected source.snapshot"))
    if "aliases" in source:
        if not isinstance(source["aliases"], list):
            raise ValueError("selected source.aliases must be a list of workspace-relative paths.")
        for alias in source["aliases"]:
            relative_input_path(nonempty_text(alias, "selected source alias"))


def selected_product(product, product_id, print_size):
    object_fields(product, ("product_id", "verification", "supported_print_sizes_cm", "facts"), "selected product")
    if product["product_id"] != product_id:
        raise ValueError("Selected product key must match product_id.")
    if product["verification"] != "unverified":
        raise ValueError("Declared product verification must remain unverified; use separate V2 decision records for authority.")
    sizes = product["supported_print_sizes_cm"]
    if sizes is not None and not isinstance(sizes, list):
        raise ValueError("supported_print_sizes_cm must be a list, or null while sizes are unknown.")
    for size in sizes or []:
        dimensions(size, "supported print size")
    if sizes and print_size not in sizes:
        raise ValueError(f"Selected print size is not supported for product {product_id}.")
    if not isinstance(product["facts"], dict):
        raise ValueError("Selected product facts must be an object.")
    raw_sizes = product["facts"].get("sizes_cm")
    catalog_sizes = parsed_sizes(raw_sizes) if raw_sizes is not None else []
    if catalog_sizes and print_size not in catalog_sizes:
        raise ValueError(f"Selected print size is not supported by the catalog facts for product {product_id}.")
    return product, bool(sizes or catalog_sizes)


def proposal_dependencies(proposal):
    slots = {slot["slot_id"]: slot for slot in proposal["layout"]["slots"]}
    assignments = proposal["assignments"]
    if not isinstance(assignments, list) or len(assignments) != len(slots):
        raise ValueError("Proposal requires exactly one assignment per layout slot.")
    sources, products, observations, assigned_slots = {}, {}, {}, set()
    blockers = []
    for assignment in assignments:
        object_fields(assignment, ("slot_id", "source_sha256", "product_id", "presentation"), "assignment")
        slot_id = record_id(assignment["slot_id"], "assignment.slot_id")
        fingerprint = content_hash(assignment["source_sha256"], "assignment.source_sha256")
        product_id = assignment["product_id"]
        if product_id is not None:
            nonempty_text(product_id, "assignment.product_id")
        if slot_id not in slots or slot_id in assigned_slots:
            raise ValueError("Assignments must reference each known layout slot exactly once.")
        if fingerprint in sources:
            raise ValueError("Assignments require distinct source content identities.")
        if fingerprint not in proposal["sources"] or (product_id is not None and product_id not in proposal["products"]):
            raise ValueError("Assignment references an unknown source or product.")
        sources[fingerprint] = selected_source(proposal["sources"][fingerprint], fingerprint)
        blockers.append(f"Source {fingerprint} needs review as an artwork-only master.")
        if product_id is None:
            blockers.append(f"Slot {slot_id} has no product mapping; verify its product identity and supported print sizes.")
        else:
            products[product_id], sizes_known = selected_product(proposal["products"][product_id], product_id, slots[slot_id]["print"])
            blockers.append(f"Product {product_id} facts are unverified.")
            if not sizes_known:
                blockers.append(f"Product {product_id} supported print sizes are unknown; verify the provisional slot dimensions.")
        observations[fingerprint] = nonempty_text(proposal["observations"].get(fingerprint), "selected visual observation")
        validate_presentation(assignment["presentation"])
        assigned_slots.add(slot_id)
    shared = {"schema_version": 2, "proposal_id": proposal["proposal_id"], "name": proposal["name"],
              "rationale": proposal["rationale"], "room": proposal["room"], "layout": proposal["layout"],
              "assignments": sorted(assignments, key=lambda assignment: assignment["slot_id"]),
              "sources": sources, "products": products, "observations": observations}
    return shared, blockers


def validate_proposal(proposal):
    object_fields(proposal, ("schema_version", "kind", "proposal_id", "name", "rationale", "room", "layout",
                             "sources", "products", "observations", "assignments"), "proposal", ("editorial",))
    envelope(proposal, "proposal")
    record_id(proposal["proposal_id"], "proposal_id")
    for field in ("name", "rationale", "room"):
        nonempty_text(proposal[field], field)
    validate_layout(proposal["layout"])
    for field in ("sources", "products", "observations"):
        if not isinstance(proposal[field], dict):
            raise ValueError(f"proposal.{field} must be an object.")
    editorial = proposal.get("editorial", {})
    object_fields(editorial, (), "editorial", ("ar", "en"))
    for language, edition in editorial.items():
        object_fields(edition, ("title", "body"), f"editorial.{language}")
        for field in ("title", "body"):
            nonempty_text(edition[field], f"editorial.{language}.{field}")
    dependencies, blockers = proposal_dependencies(proposal)
    shared = digest_json(dependencies)
    fingerprints = {"shared": shared, **{language: digest_json({"shared": shared, "language": language,
                                                                "editorial": edition})
                                         for language, edition in editorial.items()}}
    pending = [language for language in ("ar", "en") if language not in editorial]
    return {"fingerprints": fingerprints, "pending_languages": pending, "production_blockers": blockers,
            "pending_work": [f"Draft the {language} edition after source and creative-stage review." for language in pending]}


def validate(document):
    if not isinstance(document, dict):
        raise ValueError("V2 artifact must be an object.")
    try:
        json.dumps(document, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise ValueError("V2 artifact must contain finite JSON values.") from error
    if document.get("kind") == "layout":
        validate_layout(document)
        details = {"fingerprints": {"shared": digest_json(document)}, "pending_languages": [],
                   "production_blockers": ["Layout dimensions and creative suitability require owner review."],
                   "pending_work": ["Assign artwork identities and verify physical product facts before production."]}
        slot_count = len(document["slots"])
    elif document.get("kind") == "proposal":
        details = validate_proposal(document)
        slot_count = len(document["layout"]["slots"])
    else:
        raise ValueError("V2 validation supports kind 'layout' or 'proposal'.")
    return {"schema_version": 2, "kind": document["kind"], "passed": True, "slot_count": slot_count,
            "production_ready": False, "review_status": "unreviewed", **details,
            "warnings": ["Validation checks declared structure and geometry, not artwork suitability or owner consent.",
                         "Source mappings, physical facts and creative stages still require explicit review."]}


def validate_file(root, relative):
    path = rooted_path(root, relative)
    if path.suffix.lower() != ".json":
        raise ValueError("V2 artifact path must name a JSON file.")
    return validate(read_document(path))
