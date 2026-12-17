import math
from pathlib import Path
from urllib.parse import urlparse

from .imaging import TEMPLATE_VERSION, arrangement, review_board
from .intake import current_batch
from .storage import digest_bytes, digest_json, identifier, read_json, timestamp, write_json


def require_text(record, field):
    if not isinstance(record.get(field), str) or not record[field].strip():
        raise ValueError(f"Nonempty text required: {field}")


def positive_number(number):
    if isinstance(number, bool) or not isinstance(number, (int, float)):
        return False
    try:
        return math.isfinite(number) and number > 0
    except OverflowError:
        return False


def validate_set(proposal, lookup):
    identifier(proposal["set_id"])
    for field in ("name", "visual_rationale", "room"):
        require_text(proposal, field)
    pieces = proposal["pieces"]
    if not 3 <= len(pieces) <= 5:
        raise ValueError("Each set must contain 3–5 artworks.")
    artwork_ids = [piece["artwork_id"] for piece in pieces]
    if len(set(artwork_ids)) != len(artwork_ids) or not set(artwork_ids) <= lookup.keys():
        raise ValueError("Each piece must reference a different artwork in this batch.")
    if len({lookup[artwork_id]["sha256"] for artwork_id in artwork_ids}) != len(pieces):
        raise ValueError("A set cannot repeat identical source image files.")
    for piece in pieces:
        if not all(positive_number(piece.get(field)) for field in ("width_cm", "height_cm")):
            raise ValueError("Each piece needs positive width_cm and height_cm.")
    if not positive_number(proposal.get("spacing_cm")) or proposal["spacing_cm"] > 30:
        raise ValueError("spacing_cm must be positive and at most 30.")


def validate_draft(draft, report, config):
    lookup = {artwork["artwork_id"]: artwork for artwork in report["artworks"]}
    for artwork_id in lookup:
        require_text(draft["visual_notes"], artwork_id)
    if not draft["sets"]:
        raise ValueError("No sets proposed; leave the batch in visual review if nothing fits.")
    set_ids, combinations, used = set(), set(), set()
    for proposal in draft["sets"]:
        validate_set(proposal, lookup)
        combination = frozenset(piece["artwork_id"] for piece in proposal["pieces"])
        if proposal["set_id"] in set_ids or combination in combinations:
            raise ValueError("Duplicate set ID or repeated artwork combination.")
        if not config["allow_artwork_reuse"] and used.intersection(combination):
            raise ValueError("Artwork reuse is disabled in workflow_config.json.")
        set_ids.add(proposal["set_id"])
        combinations.add(combination)
        used.update(combination)


def selected_visual_notes(proposal, visual_notes):
    return {piece["artwork_id"]: visual_notes[piece["artwork_id"]] for piece in proposal["pieces"]}


def current_proposal_matches(set_root, candidate_hash):
    pointer = set_root / "current.json"
    if not pointer.exists():
        return False
    proposal_hash = identifier(read_json(pointer)["proposal_hash"])
    proposal = read_json(set_root / proposal_hash / "proposal.json")
    if digest_json(proposal) != proposal_hash:
        raise ValueError("Submitted proposal was edited. Submit a new draft instead.")
    # Legacy approvals bind the full original record, so normalize only for comparison.
    meaningful = {**proposal, "visual_notes": selected_visual_notes(proposal, proposal["visual_notes"])}
    return digest_json(meaningful) == candidate_hash


def saved_proposal_version(folder, proposal_hash):
    if not folder.exists():
        return False
    proposal_path = folder / "proposal.json"
    board_path = folder / "review-board.png"
    if not proposal_path.is_file() or not board_path.is_file():
        raise ValueError("Saved proposal version is incomplete; preserve its history before recovery.")
    if digest_json(read_json(proposal_path)) != proposal_hash:
        raise ValueError("Submitted proposal was edited. Submit a new draft instead.")
    return True


def submit(root, batch, draft_path):
    destination, report = current_batch(root, batch)
    draft = read_json(draft_path)
    validate_draft(draft, report, read_json(root / "workflow_config.json"))
    for proposal in draft["sets"]:
        record = {**proposal, "batch_revision": report["revision"],
                  "visual_notes": selected_visual_notes(proposal, draft["visual_notes"])}
        proposal_hash = digest_json(record)
        set_root = destination / "sets" / proposal["set_id"]
        if current_proposal_matches(set_root, proposal_hash):
            continue
        folder = set_root / proposal_hash
        if not saved_proposal_version(folder, proposal_hash):
            write_json(folder / "proposal.json", record)
            review_board(root / "inbox" / batch, report["artworks"], proposal).save(folder / "review-board.png")
        write_json(set_root / "current.json", {"proposal_hash": proposal_hash})
    active_sets = [proposal["set_id"] for proposal in draft["sets"]]
    active_path = destination / "active_sets.json"
    if not active_path.exists() or read_json(active_path) != active_sets:
        write_json(active_path, active_sets)


def current_set(root, batch, set_id):
    destination, report = current_batch(root, batch)
    if set_id not in read_json(destination / "active_sets.json"):
        raise ValueError("Set is not active in the current submission.")
    set_root = destination / "sets" / identifier(set_id)
    proposal_hash = identifier(read_json(set_root / "current.json")["proposal_hash"])
    folder = set_root / proposal_hash
    proposal = read_json(folder / "proposal.json")
    if digest_json(proposal) != proposal_hash:
        raise ValueError("Submitted proposal was edited. Submit a new draft instead.")
    return folder, proposal, report


def verified_products(proposal, report):
    lookup = {artwork["artwork_id"]: artwork for artwork in report["artworks"]}
    products = []
    for piece in proposal["pieces"]:
        product = lookup[piece["artwork_id"]]["product"]
        for field in ("product_id", "name", "url", "sizes_cm"):
            require_text(product, field)
        address = urlparse(product["url"])
        if address.scheme != "https" or address.hostname not in ("framzia.com", "www.framzia.com"):
            raise ValueError("Product URLs must be HTTPS links on framzia.com.")
        available = [tuple(float(part) for part in size.lower().split("x"))
                     for size in product["sizes_cm"].split(";")]
        if (piece["width_cm"], piece["height_cm"]) not in available:
            raise ValueError(f"Selected size is not listed for {product['product_id']}.")
        products.append(product)
    return products


def approved(folder, stage, content_hash):
    path = folder / f"approval-{stage}.json"
    return path.exists() and read_json(path)["content_hash"] == content_hash


def require_approval(folder, stage, content_hash):
    if not approved(folder, stage, content_hash):
        raise ValueError(f"Current {stage} approval is required.")


def set_hash(folder, proposal):
    return digest_json({"proposal": digest_json(proposal),
                        "review_board": digest_bytes((folder / "review-board.png").read_bytes()),
                        "renderer": digest_bytes(Path(__file__).with_name("imaging.py").read_bytes())})


def mockup_hash(folder):
    manifest = read_json(folder / "render.json")
    if manifest.get("set_hash") != set_hash(folder, read_json(folder / "proposal.json")):
        raise ValueError("Set review changed; render and review the mockup again.")
    if manifest["renderer_hash"] != digest_bytes(Path(__file__).with_name("imaging.py").read_bytes()):
        raise ValueError("Renderer changed; render and review again.")
    if set(manifest["files"]) != {"mockup.png", "mockup.webp", "arrangement.png"}:
        raise ValueError("Render manifest must include all three output files.")
    for filename, expected in manifest["files"].items():
        if filename not in ("mockup.png", "mockup.webp", "arrangement.png"):
            raise ValueError("Unexpected render output filename.")
        if digest_bytes((folder / filename).read_bytes()) != expected:
            raise ValueError("Mockup was edited; render and review again.")
    return digest_json(manifest)


def render(root, batch, set_id):
    folder, proposal, report = current_set(root, batch, set_id)
    require_approval(folder, "set", set_hash(folder, proposal))
    verified_products(proposal, report)
    canvas = arrangement(root / "inbox" / batch, report["artworks"], proposal)
    canvas.save(folder / "mockup.png")
    canvas.save(folder / "mockup.webp", quality=90)
    canvas.crop((0, 100, 2400, 1180)).save(folder / "arrangement.png")
    write_json(folder / "render.json", {
        "proposal_hash": digest_json(proposal), "template": TEMPLATE_VERSION,
        "set_hash": set_hash(folder, proposal),
        "renderer_hash": digest_bytes(Path(__file__).with_name("imaging.py").read_bytes()),
        "files": {name: digest_bytes((folder / name).read_bytes())
                  for name in ("mockup.png", "mockup.webp", "arrangement.png")}})


def article_context(root, proposal, mockup_digest):
    config = read_json(root / "workflow_config.json")
    for field in ("article_language", "target_market"):
        require_text(config, field)
    return {"proposal_hash": digest_json(proposal), "mockup_hash": mockup_digest, "config": config}


def brief(root, batch, set_id):
    from .editorial import create_briefs, languages

    folder, proposal, report = current_set(root, batch, set_id)
    require_approval(folder, "set", set_hash(folder, proposal))
    mockup_digest = mockup_hash(folder)
    require_approval(folder, "mockup", mockup_digest)
    products = verified_products(proposal, report)
    if languages(root):
        create_briefs(root, folder, proposal, products)
        return
    context = article_context(root, proposal, mockup_digest)
    write_json(folder / "article-brief.json", {"context": context, "set": proposal, "products": products,
        "requirements": ["Inspect approved mockup", "Research a distinct search intent; record sources",
                         "Check work/TOPICS.md to avoid duplicating other sets' article intent",
                         "Write title, slug, meta description, alt text, body and product links",
                         "Use verified facts and specific visual observations; no invented catalog claims",
                         "Save article.md here; obtain user approval before publication"]})


def article_hash(root, folder, proposal):
    context = article_context(root, proposal, mockup_hash(folder))
    if read_json(folder / "article-brief.json")["context"] != context:
        raise ValueError("Article context changed; rebuild the brief and review the article again.")
    article = (folder / "article.md").read_bytes()
    if not article.strip():
        raise ValueError("Article is empty.")
    return digest_json({"context": context, "article_hash": digest_bytes(article)})


def approve(root, request):
    from .editorial import approval_location, require_article_quality

    folder, proposal, report = current_set(root, request.batch, request.set_id)
    language = getattr(request, "language", None)
    review = review_state(root, request.batch, request.set_id, request.stage, language)
    if review["errors"]:
        raise ValueError("; ".join(review["errors"]))
    content_hash = review["content_hash"]
    if getattr(request, "expected_hash", None) != content_hash:
        raise ValueError("Review hash changed or is missing. Review the current files and pass --expected-hash.")
    if request.stage == "set":
        verified_products(proposal, report)
    else:
        require_approval(folder, "set", set_hash(folder, proposal))
        if request.stage == "article":
            require_approval(folder, "mockup", mockup_hash(folder))
            require_article_quality(root, folder, proposal, (report, language))
    record = {"stage": request.stage, "content_hash": content_hash, "at": timestamp(),
              "reviewer": request.reviewer, "evidence": request.evidence}
    if language:
        record["language"] = language
    require_text(record, "reviewer")
    require_text(record, "evidence")
    if review_state(root, request.batch, request.set_id, request.stage, language)["content_hash"] != content_hash:
        raise ValueError("Review content changed during approval. Review the current version again.")
    target = approval_location(root, folder, request.stage, language)
    write_json(target / f"approval-{request.stage}.json", record)
    write_json(folder / "approval-history" / f"{digest_json(record)}.json", record)


def next_stage(root, folder, proposal):
    from .editorial import languages, next_article_action

    if not approved(folder, "set", set_hash(folder, proposal)):
        return "USER: review set (product mapping and listed sizes needed for approval)"
    if not (folder / "render.json").exists():
        return "AGENT: render approved set"
    mockup_digest = mockup_hash(folder)
    if not approved(folder, "mockup", mockup_digest):
        return "USER: review mockup"
    if languages(root):
        return next_article_action(root, folder, proposal)
    if not (folder / "article-brief.json").exists():
        return "AGENT: set article language/market, create brief and write article"
    if not (folder / "article.md").exists():
        return "AGENT: write article from brief"
    if not approved(folder, "article", article_hash(root, folder, proposal)):
        return "USER: review article"
    return "COMPLETE: article approved; publication requires a separate request"


def status_lines(root):
    lines = ["# Framzia next actions", "", "Read START_HERE.md before continuing.", ""]
    pointers = sorted((root / "work").glob("*/current.json"))
    if not pointers:
        lines.append("Waiting for images in inbox/<batch-name>/; run scan after copying.")
    for pointer in pointers:
        batch = pointer.parent.name
        try:
            lines.extend(batch_status(root, batch))
        except (ValueError, FileNotFoundError) as error:
            lines.append(f"- {batch}: ACTION REQUIRED: {error}")
    return lines


def batch_status(root, batch):
    destination, report = current_batch(root, batch)
    lines = [f"## {batch}", f"Review folder: {destination.relative_to(root).as_posix()}"]
    if report["failures"]:
        lines.append(f"Intake failures (excluded): {report['failures']}")
    if not (destination / "active_sets.json").exists():
        return lines + ["AGENT: open contact sheets AND every artwork; fill proposals.draft.json; submit.", ""]
    for set_id in read_json(destination / "active_sets.json"):
        folder, proposal, _ = current_set(root, batch, set_id)
        try:
            action = next_stage(root, folder, proposal)
        except (ValueError, FileNotFoundError) as error:
            action = f"ACTION REQUIRED: {error}"
        lines.append(f"- {set_id}: {action} ({folder.relative_to(root).as_posix()})")
    return lines + [""]


def write_status(root, quiet=False):
    (root / "work").mkdir(exist_ok=True)
    content = "\n".join(status_lines(root)) + "\n"
    (root / "work" / "NEXT_ACTIONS.md").write_text(content, encoding="utf-8")
    topics = root / "work" / "TOPICS.md"
    if not topics.exists():
        topics.write_text("# Article topic register\n\nRecord batch, set ID, search intent, working title and article path before drafting.\n", encoding="utf-8")
    if not quiet:
        print(content)


def review_state(root, batch, set_id, stage, language=None):
    from .editorial import stage_review

    folder, proposal, _ = current_set(root, batch, set_id)
    return stage_review(root, folder, proposal, (stage, language))


def audit(root, batch, set_id, language=None):
    from .editorial import audit_set

    return audit_set(root, batch, set_id, language)


def preview(root, batch, set_id, language):
    from .editorial import preview_edition

    return preview_edition(root, batch, set_id, language)


def export(root, batch, set_id):
    from .editorial import export_set

    return export_set(root, batch, set_id)
