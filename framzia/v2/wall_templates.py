from copy import deepcopy
from pathlib import Path

from PIL import Image, ImageDraw

from ..storage import digest_bytes, digest_json, identifier
from .artistic_store import committed_records, journal_ids, pending_records, publish_version
from .store import (decoded_document, immutable_bytes, mutation_lock, output_path,
                    relative_path, rooted_path, snapshot, update_document, verified_snapshot)
from .validation import content_hash, object_fields
from .wall_geometry import MAX_INPUT_BYTES, template_shape
from .wall_raster import RENDERER_VERSION, compose_wall, decode_raster, png_bytes


def template_scope(batch, template_id):
    return Path(identifier(batch)) / "templates" / identifier(template_id), "wall-template-version"


def save_artifacts(root, folder, rendered):
    images = {"full.png": rendered["full"], **{f"detail-{slot_id}.png": content
                                             for slot_id, content in rendered["details"].items()}}
    files = {}
    for filename, content in images.items():
        path = immutable_bytes(root, folder / filename, content)
        files[filename] = {"path": relative_path(root, path), "sha256": digest_bytes(content)}
    return {"files": files, **{field: rendered[field] for field in ("projected_slots", "plane_size", "background_fit")}}


def verified_artifacts(root, artifacts):
    object_fields(artifacts, ("files", "projected_slots", "plane_size", "background_fit"), "wall artifacts")
    if not isinstance(artifacts["files"], dict) or not 7 <= len(artifacts["files"]) <= 13 or "full.png" not in artifacts["files"]:
        raise ValueError("Wall artifacts require the full image and 6–12 detail files.")
    for reference in artifacts["files"].values():
        object_fields(reference, ("path", "sha256"), "wall artifact reference")
        content_hash(reference["sha256"], "wall artifact SHA256")
        path = rooted_path(root, reference["path"])
        if (not path.is_relative_to(output_path(root, ".")) or path.stat().st_nlink > 1
                or path.stat().st_size > 16 * 1024 * 1024 or digest_bytes(path.read_bytes()) != reference["sha256"]):
            raise ValueError("Rendered artifact is missing, outside work/v2 or was modified.")


def template_content(template, background):
    normalized = deepcopy(template)
    normalized["background"]["path"] = background["snapshot"]
    return {"template": normalized, "background": background, "renderer_version": RENDERER_VERSION}


def validate_template_records(root, batch, template_id, history):
    for record in history:
        payload = object_fields(record["payload"], ("content", "origin", "artifacts"), "template version")
        content = payload["content"]
        object_fields(content, ("template", "background", "renderer_version"), "template content")
        template_shape(content["template"])
        if (content["template"]["template_id"] != template_id or digest_json(content) != record["content_fingerprint"]
                or content["template"]["background"]["path"] != content["background"]["snapshot"]):
            raise ValueError("Template history identity or content fingerprint mismatch.")
        verified_snapshot(root, content["background"])
        verified_snapshot(root, payload["origin"])
        verified_artifacts(root, payload["artifacts"])


def template_history(root, batch, template_id):
    history = committed_records(root, template_scope(batch, template_id))
    validate_template_records(root, batch, template_id, history)
    return history


def template_state(context, template_id):
    history = template_history(context.root, context.batch, template_id)
    if not history:
        raise ValueError(f"No submitted template {template_id}; prepare and submit a template draft first.")
    record = history[-1]
    template = record["payload"]["content"]["template"]
    issues = [f"Template background {field} remains unresolved." for field in ("origin", "rights", "evidence")
              if (template["background"][field] or "").strip().lower() in ("", "unknown", "unverified", "pending", "not supplied")]
    wall = template["layout"]["wall"]
    if wall["scale"] == "measured" and wall["evidence"].strip().lower() in ("unknown", "unverified", "pending", "not supplied"):
        issues.append("Measured templates require explicit actual measurement evidence.")
    return {"template_id": template_id, "subject_version": record["version"], "template_version": record["version"],
            "content_fingerprint": record["content_fingerprint"], **record["payload"], "issues": issues,
            "scale": template["layout"]["wall"]["scale"]}


def submit_template(root, batch, relative):
    root = Path(root).resolve()
    identifier(batch)
    with mutation_lock(root):
        path = rooted_path(root, relative)
        if path.suffix.lower() != ".json" or path.stat().st_size > 1024 * 1024 or path.stat().st_nlink > 1:
            raise ValueError("Template draft must be workspace-relative JSON within one MiB.")
        raw = path.read_bytes()
        template = decoded_document(raw, path.name)
        template_shape(template)
        source = rooted_path(root, template["background"]["path"])
        if source.stat().st_size > MAX_INPUT_BYTES or source.stat().st_nlink > 1:
            raise ValueError("Room background exceeds the 64 MiB input limit or uses a hard link.")
        background_bytes = source.read_bytes()
        decode_raster(background_bytes)
        content = template_content(template, snapshot(root, background_bytes))
        origin = {"path": relative_path(root, path), **snapshot(root, raw)}
        return publish_template(root, batch, content, {"origin": origin, "source": source, "bytes": background_bytes})


def publish_template(root, batch, content, inputs):
    scope = template_scope(batch, content["template"]["template_id"])
    history, pending = pending_records(root, scope)
    validate_template_records(root, batch, content["template"]["template_id"], history + ([pending] if pending else []))
    if pending and (pending["payload"]["content"] != content or pending["payload"]["origin"] != inputs["origin"]):
        raise ValueError("A template awaits publication; retry its identical original draft and inputs.")
    fingerprint = digest_json(content)
    rendered = compose_wall(content["template"], inputs["bytes"], {})
    artifacts = save_artifacts(root, scope[0] / "artifacts" / fingerprint, rendered)
    if inputs["source"].read_bytes() != inputs["bytes"]:
        raise ValueError("Template background changed during submission; retry with stable inputs.")
    payload = {"content": content, "origin": inputs["origin"], "artifacts": artifacts}
    proposed = {"content_fingerprint": fingerprint, "request_fingerprint": digest_json(payload), "payload": payload}
    record, repeated = publish_version(root, scope, proposed)
    return {"schema_version": 2, "kind": "template-submission", "batch": batch,
            "template_id": content["template"]["template_id"], "template_version": record["version"],
            "content_fingerprint": fingerprint, "record_path": record["record_path"], "idempotent": repeated,
            "full_path": artifacts["files"]["full.png"]["path"], "new_approvals": 0, "production_ready": False}


def example_layout(count):
    if type(count) is not int or not 6 <= count <= 12:
        raise ValueError("Illustrative examples cover each count from 6 through 12.")
    columns = 3 if count <= 9 else 4
    rows = (count + columns - 1) // columns
    slots = []
    for index in range(count):
        width, height = ((26, 36), (36, 26), (30, 30))[index % 3]
        slots.append({"slot_id": f"slot-{index + 1:02d}", "x_cm": 18 + index % columns * 54,
                      "y_cm": 16 + index // columns * 56, "print": {"width_cm": width, "height_cm": height},
                      "outer_frame": {"width_cm": width + 6, "height_cm": height + 6},
                      "mat_cm": dict.fromkeys(("left", "right", "top", "bottom"), 2),
                      "frame_cm": dict.fromkeys(("left", "right", "top", "bottom"), 1)})
    return {"schema_version": 2, "kind": "layout", "layout_id": f"illustrative-{count}", "version": 1,
            "units": "cm", "coordinate_origin": "top-left", "wall": {"width_cm": columns * 54 + 20,
            "height_cm": rows * 56 + 18, "scale": "illustrative",
            "evidence": "SYNTHETIC EXAMPLE ONLY. Assumed coordinate dimensions; no measured installation evidence."},
            "minimum_gap_cm": 8, "slots": slots}


def prepare_template(root, batch, count):
    root = Path(root).resolve()
    folder = Path(identifier(batch)) / "template-drafts"
    template_id = f"illustrative-{count}"
    layout = example_layout(count)
    scale = min(1280 / layout["wall"]["width_cm"], 860 / layout["wall"]["height_cm"])
    wall_width, wall_height = layout["wall"]["width_cm"] * scale, layout["wall"]["height_cm"] * scale
    left, top = (1440 - wall_width) / 2, 100 + (860 - wall_height) / 2
    with mutation_lock(root):
        background = Image.new("RGB", (1440, 1080), "#e9e5da")
        draw = ImageDraw.Draw(background)
        draw.rectangle((0, 990, 1440, 1080), fill="#c9bda6")
        draw.line((0, 990, 1440, 990), fill="#a2967f", width=3)
        draw.text((36, 24), "SYNTHETIC ROOM / ILLUSTRATIVE TEMPLATE / NOT MEASURED", fill="#355b4d", font_size=22)
        source = immutable_bytes(root, folder / "synthetic-room.png", png_bytes(background))
        draft = {"schema_version": 2, "kind": "wall-template", "template_id": template_id,
                 "name": f"Illustrative {count}-piece study — replace with actual reviewed references", "layout": layout,
                 "background": {"path": relative_path(root, source), "origin": "Locally drawn synthetic sample background.",
                 "rights": "Original geometric sample generated locally; no external image used.",
                 "evidence": "SYNTHETIC ONLY. This is an editable draft, not an owner-approved room reference."},
                 "projection": {"kind": "front-facing", "quad": [[left, top], [left + wall_width, top],
                 [left + wall_width, top + wall_height], [left, top + wall_height]]},
                 "finish": {"frame_color": "#302d29", "mat_color": "#f4f0e6",
                 "shadow": {"offset_x_px": 5, "offset_y_px": 6, "blur_px": 4, "opacity": 0.22}},
                 "output": {"width_px": 1440, "height_px": 1080, "detail_px": 1000}}
        template_shape(draft)
        destination = folder / f"{template_id}.draft.json"
        if not output_path(root, destination).exists():
            update_document(root, destination, draft)
        return {"schema_version": 2, "kind": "template-draft", "batch": batch, "template_id": template_id,
                "draft_path": relative_path(root, output_path(root, destination)), "background_path": relative_path(root, source),
                "slot_count": count, "warning": "Illustrative synthetic sample; actual references and measurement review remain pending.",
                "new_approvals": 0, "production_ready": False}


def authoring_context(root, batch, template_id):
    from .artistic_candidates import candidate_state
    from .review_context import review_context
    from .store import read_document
    from .safe_io import validate_safe_draft_file

    context = review_context(root, identifier(batch))
    saved = template_state(context, identifier(template_id))
    relative = Path(batch) / "template-drafts" / f"{template_id}.draft.json"
    path = output_path(root, relative)
    if path.exists():
        validate_safe_draft_file(path, path.parent)
        draft = read_document(path)
        template_shape(draft)
    else:
        draft = deepcopy(saved["content"]["template"])
    if draft["template_id"] != template_id:
        raise ValueError("Template draft does not match the selected template.")
    candidates = []
    for candidate_id in journal_ids(root, Path(batch) / "creative/candidates"):
        state = candidate_state(context, candidate_id)
        candidates.append({"candidate_id": candidate_id, "candidate_version": state["candidate_version"],
                           "name": state["candidate"]["proposal"]["name"],
                           "slot_ids": [a["slot_id"] for a in state["candidate"]["proposal"]["assignments"]]})
    return {"ok": True, "batch": batch, "template_id": template_id, "draft": draft,
            "revision": digest_json(draft), "template_version": saved["template_version"],
            "draft_path": relative.as_posix(), "candidates": candidates}


def save_authoring_draft(root, payload):
    from .blockers import ConflictError
    from .draft_leases import check_mutation_authority, save_attempted_mutation

    batch, template_id = identifier(payload["batch"]), identifier(payload["template_id"])
    draft = payload["draft"]
    template_shape(draft)
    if draft["template_id"] != template_id:
        raise ValueError("Template draft does not match the selected template.")
    with mutation_lock(root):
        current = authoring_context(root, batch, template_id)
        relative = current["draft_path"]
        expected = payload.get("expected_revision")
        if expected != current["revision"]:
            save_attempted_mutation(root, relative, payload, reason="stale_revision")
            raise ConflictError("Template draft changed; reload and reconcile before saving.",
                                diagnostic_code="STALE_REVISION", stage="template")
        check_mutation_authority(root, relative, expected, payload.get("lease_token"), current["revision"], actor="editor")
        update_document(root, relative, draft)
    return {"ok": True, "saved": True, "revision": digest_json(draft), "draft_path": relative}


def selected_artwork_bytes(root, batch, candidate_id, slots, expected_version=None):
    from .artistic_candidates import candidate_state
    from .review_context import review_context
    from .blockers import ConflictError

    state = candidate_state(review_context(root, batch), identifier(candidate_id))
    if expected_version is not None and expected_version != state["candidate_version"]:
        raise ConflictError("Selected candidate changed; reload before rendering.", diagnostic_code="STALE_REVISION", stage="template")
    assignments = {a["slot_id"]: a["source_sha256"] for a in state["candidate"]["proposal"]["assignments"]}
    if set(assignments) != {slot["slot_id"] for slot in slots}:
        raise ValueError("Selected candidate must bind every template slot exactly; missing or extra artwork slots are prohibited.")
    artworks = {}
    for slot_id, identity in assignments.items():
        reference = state["images"][identity]
        source = rooted_path(root, reference["snapshot"])
        if source.stat().st_nlink != 1 or source.stat().st_size > MAX_INPUT_BYTES:
            raise ValueError("Selected artwork is hard-linked or exceeds the bounded image input limit.")
        artworks[slot_id] = verified_snapshot(root, reference)
    if sum(len(content) for content in artworks.values()) > 128 * 1024 * 1024:
        raise ValueError("Combined selected artwork inputs exceed 128 MiB.")
    return artworks, {"candidate_id": candidate_id, "candidate_version": state["candidate_version"],
                      "source_sha256_by_slot": assignments}


def provisional_image(root, name, content):
    from .safe_io import validate_safe_draft_file
    relative = Path(".tmp/provisional") / name
    destination = output_path(root, relative)
    if destination.exists():
        validate_safe_draft_file(destination, destination.parent, max_bytes=25 * 1024 * 1024)
    return immutable_bytes(root, relative, content)


def provisional_render(root, draft, artworks=None, background_bytes=None, batch=None, candidate_id=None, example_mode=False,
                       expected_candidate_version=None, expected_template_version=None):
    from .wall_geometry import validate_template_draft
    batch = batch or draft.get("batch")
    candidate_id = candidate_id or draft.get("candidate_id")
    example_mode = example_mode or draft.get("example_mode") or False

    # T05: Separate render-selection context from strict template draft schema
    clean_draft = deepcopy({k: v for k, v in draft.items() if k not in ("batch", "candidate_id", "example_mode")})
    selection_binding = {}
    if expected_template_version is not None:
        from .review_context import review_context
        from .blockers import ConflictError
        current = template_state(review_context(root, batch), clean_draft["template_id"])
        if current["template_version"] != expected_template_version:
            raise ConflictError("Selected template changed; reload before rendering.", diagnostic_code="STALE_REVISION", stage="template")
        selection_binding["template_version"] = expected_template_version

    # D07: Check selected background image existence first
    bg_obj = clean_draft.get("background", {})
    if isinstance(bg_obj, dict):
        bg_path = bg_obj.get("path")
        if bg_path:
            source = rooted_path(root, bg_path)
            if not source.is_file():
                # D07: Missing selected background is an error, not a hidden substitution
                raise ValueError(f"Selected background image '{bg_path}' not found. Hidden substitution is prohibited.")
            if source.stat().st_nlink != 1 or source.stat().st_size > MAX_INPUT_BYTES:
                raise ValueError("Selected background is hard-linked or exceeds the bounded image input limit.")
            if background_bytes is None:
                background_bytes = source.read_bytes()
        elif bg_obj.get("type") == "neutral" or not bg_obj:
            from .wall_geometry import output_shape
            output_shape(clean_draft.get("output"))
            w, h = clean_draft["output"]["width_px"], clean_draft["output"]["height_px"]
            bg_img = Image.new("RGB", (w, h), (245, 242, 235))
            neutral_path = provisional_image(root, f"neutral-{w}x{h}.png", png_bytes(bg_img))
            clean_draft["background"] = {
                "path": relative_path(root, neutral_path),
                "origin": bg_obj.get("origin") or "Local neutral synthetic background.",
                "rights": bg_obj.get("rights") or "Generated locally.",
                "evidence": bg_obj.get("evidence") or "SYNTHETIC ONLY.",
            }
            if background_bytes is None:
                background_bytes = neutral_path.read_bytes()
        else:
            raise ValueError("Background must specify either a valid existing 'path' or 'type': 'neutral'.")
    else:
        raise ValueError("Background must be an object.")

    validation = validate_template_draft(clean_draft)
    if not validation["valid"]:
        raise ValueError("Cannot render invalid template draft: " + "; ".join(validation["issues"]))

    decode_raster(background_bytes)
    if artworks is None:
        artworks = {}
    if not isinstance(artworks, dict):
        raise ValueError("Artwork inputs must be a complete slot-to-image object.")
    if candidate_id and batch:
        if artworks:
            raise ValueError("A selected candidate cannot be overridden by an explicit artwork map.")
        artworks, candidate_binding = selected_artwork_bytes(root, batch, candidate_id,
                                                            clean_draft["layout"]["slots"], expected_candidate_version)
        selection_binding.update(candidate_binding)
    elif candidate_id and not batch:
        raise ValueError(f"Selected candidate '{candidate_id}' requires a batch identifier for artwork resolution.")
    elif not artworks and not example_mode:
        tmpl_id = clean_draft.get("template_id", "")
        if not tmpl_id.startswith("illustrative-"):
            raise ValueError("Provisional render requires candidate_id, artworks map, or explicit example_mode=True.")
    if artworks and set(artworks) != {slot["slot_id"] for slot in clean_draft["layout"]["slots"]}:
        raise ValueError("Every template slot requires exactly one selected artwork; partial maps cannot render placeholders.")
    if isinstance(artworks, dict):
        loaded_artworks = {}
        for slot_id, art_val in artworks.items():
            if isinstance(art_val, str):
                p = rooted_path(root, art_val)
                if not p.is_file() or p.stat().st_nlink != 1 or p.stat().st_size > MAX_INPUT_BYTES:
                    raise ValueError("Artwork input must be a bounded regular non-hardlinked workspace file.")
                loaded_artworks[slot_id] = p.read_bytes()
            else:
                loaded_artworks[slot_id] = art_val
        artworks = loaded_artworks

    rendered = compose_wall(clean_draft, background_bytes, artworks)

    from ..storage import digest_bytes
    batch = identifier(batch or "provisional")
    tpl_id = identifier(draft.get("template_id", "tpl"))
    art_hashes = {
        slot_id: digest_bytes(b if isinstance(b, bytes) else str(b).encode("utf-8"))
        for slot_id, b in sorted(artworks.items())
    }
    bg_hash = digest_bytes(background_bytes) if background_bytes else ""
    composite_identity = digest_json({
        "draft": clean_draft,
        "bg_hash": bg_hash,
        "artwork_hashes": art_hashes,
        "selection_binding": selection_binding,
    })
    rev_hash = composite_identity[:16]
    prefix = f"{batch}_{tpl_id}_{rev_hash}"

    prov_dir = output_path(root, Path(".tmp/provisional"))
    prov_dir.mkdir(parents=True, exist_ok=True)
    full_path = provisional_image(root, f"{prefix}_provisional_full.png", rendered["full"])

    detail_paths = {}
    detail_urls = {}
    for slot_id, detail_bytes in rendered["details"].items():
        det_path = provisional_image(root, f"{prefix}_detail_{slot_id}.png", detail_bytes)
        detail_paths[slot_id] = str(det_path)
        detail_urls[slot_id] = f"/provisional/{prefix}_detail_{slot_id}.png"

    return {
        "ok": True,
        "template_id": clean_draft["template_id"],
        "rendered_full_bytes": len(rendered["full"]),
        "detail_count": len(rendered["details"]),
        "full_path": str(full_path),
        "detail_paths": detail_paths,
        "full_url": f"/provisional/{prefix}_provisional_full.png",
        "detail_urls": detail_urls,
        "selection_binding": selection_binding,
        "artwork_hashes": art_hashes,
        "draft_fingerprint": digest_json(clean_draft),
        "projected_slots": rendered["projected_slots"],
        "warnings": validation["warnings"],
        "notice": "Provisional render generated and saved for visual inspection without approval.",
    }


def template_matrix(root, batch="Batch_001", render=True):
    from PIL import Image
    from .wall_geometry import validate_template_draft
    prov_dir = output_path(root, Path(".tmp/provisional"))
    prov_dir.mkdir(parents=True, exist_ok=True)
    neutral_path = prov_dir / "neutral_bg.png"
    if not neutral_path.is_file():
        bg_img = Image.new("RGB", (1440, 1080), (245, 242, 235))
        bg_img.save(neutral_path, format="PNG")
    rel_neutral = relative_path(root, neutral_path)

    results = {}
    for count in range(6, 13):
        template_id = f"illustrative-{count}"
        layout = example_layout(count)
        scale = min(1280 / layout["wall"]["width_cm"], 860 / layout["wall"]["height_cm"])
        wall_width, wall_height = layout["wall"]["width_cm"] * scale, layout["wall"]["height_cm"] * scale
        left, top = (1440 - wall_width) / 2, 100 + (860 - wall_height) / 2

        # Mixed front-facing and perspective projection across counts 6-12 (N06)
        is_perspective = (count % 2 == 1)
        if is_perspective:
            quad = [
                [left + 30, top + 15],
                [left + wall_width - 20, top],
                [left + wall_width - 10, top + wall_height - 20],
                [left + 20, top + wall_height]
            ]
            projection_kind = "perspective"
        else:
            quad = [
                [left, top],
                [left + wall_width, top],
                [left + wall_width, top + wall_height],
                [left, top + wall_height]
            ]
            projection_kind = "front-facing"

        draft = {
            "schema_version": 2, "kind": "wall-template", "template_id": template_id,
            "name": f"Matrix illustrative {count}-piece template", "layout": layout,
            "background": {
                "path": rel_neutral,
                "origin": "Synthetic matrix generator.",
                "rights": "Generated locally.",
                "evidence": "SYNTHETIC TEST MATRIX ONLY."
            },
            "projection": {
                "kind": projection_kind,
                "quad": quad
            },
            "finish": {
                "frame_color": "#302d29", "mat_color": "#f4f0e6",
                "shadow": {"offset_x_px": 5, "offset_y_px": 6, "blur_px": 4, "opacity": 0.22}
            },
            "output": {"width_px": 1440, "height_px": 1080, "detail_px": 1000}
        }
        val = validate_template_draft(draft)
        render_info = None
        render_error = None
        if render:
            try:
                render_info = provisional_render(root, {**draft, "batch": batch})
            except Exception as err:
                render_error = str(err)
        is_valid = val["valid"] and (not render or render_info is not None)
        issues = list(val["issues"])
        if render_error:
            issues.append(f"Render failed: {render_error}")
        results[count] = {
            "template_id": template_id,
            "slots": len(layout["slots"]),
            "projection": projection_kind,
            "valid": is_valid,
            "issues": issues,
            "warnings": val["warnings"],
            "render": render_info,
            "error": render_error,
        }
    return results
