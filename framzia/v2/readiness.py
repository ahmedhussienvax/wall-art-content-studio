import math
from pathlib import Path

from ..storage import digest_json
from .decisions import decision_history
from .facts import current_facts, seed_facts
from .review_context import review_context
from .review_state import decision_status, selected_state
from .store import read_document, rooted_path
from .validation import validate


def mapped_photo(context, assignment):
    identity = assignment["source_sha256"]
    prepared = {source["sha256"] for source in context.preparation["files"]}
    if identity in prepared:
        return identity, []
    proposals = context.source_review["proposals"] if context.source_review else []
    photos = sorted({candidate["photo_sha256"] for candidate in proposals
                     if candidate["master_sha256"] == identity and candidate["photo_sha256"] in prepared})
    if assignment["product_id"] is not None:
        photos = [photo for photo in photos if product_identity(context, photo) == assignment["product_id"]]
    if len(photos) != 1:
        return None, [f"Slot {assignment['slot_id']}: source identity has no unique current photo/master/product mapping."]
    return photos[0], []


def product_identity(context, identity):
    _, candidate = current_facts(context.root, context.batch, identity)
    return candidate["facts"]["product_id"] if candidate else seed_facts(context, identity)["product_id"]


def authoritative_selection(context, stage, identity):
    selected = selected_state(context, stage, identity)
    history = decision_history(context.root, (context.batch, stage, identity))
    current = history[-1] if history else None
    status = decision_status(selected, current)
    dependency = {"content_fingerprint": selected["content_fingerprint"], "candidate_version": selected["candidate_version"],
                  "decision_id": current["decision_id"] if current else None, "decision_status": status}
    issues = list(selected["issues"])
    if status != "approved":
        issues.append(f"{stage.title()} {identity} needs a current exact-version approval; current status is {status}.")
    return selected, dependency, issues


def same_dimensions(left, right):
    return left.keys() == right.keys() and all(math.isclose(left[field], right[field], rel_tol=1e-9, abs_tol=1e-9)
                                             for field in left)


def physical_compatibility(facts, slot):
    if not any(same_dimensions(size, slot["print"]) for size in facts["supported_print_sizes_cm"]):
        return [f"Slot {slot['slot_id']}: print dimensions are unsupported by the reviewed product facts."]
    variants = [variant for variant in facts["physical_variants"] if same_dimensions(variant["print"], slot["print"])]
    for variant in variants:
        if all(variant[field] is not None and same_dimensions(variant[field], slot[field])
               for field in ("outer_frame", "mat_cm", "frame_cm")):
            return []
    return [f"Slot {slot['slot_id']}: selected frame/mat/outer dimensions are unknown or incompatible with reviewed product facts."]


def slot_readiness(context, assignment, slot):
    identity, issues = mapped_photo(context, assignment)
    if identity is None:
        return {"slot_id": slot["slot_id"], "source_sha256": assignment["source_sha256"], "resolved": False}, issues
    source, source_dependency, source_issues = authoritative_selection(context, "source", identity)
    product, fact_dependency, product_issues = authoritative_selection(context, "product", identity)
    facts = product["candidate"]
    if assignment["product_id"] is None or assignment["product_id"] != facts["product_id"]:
        issues.append(f"Slot {slot['slot_id']}: selected product identity does not match the reviewed photo/product association.")
    issues.extend(physical_compatibility(facts, slot))
    selected = {"slot_id": slot["slot_id"], "photo_sha256": identity,
                "master_sha256": source["candidate"]["master_sha256"], "product_id": facts["product_id"],
                "source": source_dependency, "product": {**fact_dependency, "facts": facts}, "resolved": True}
    return selected, issues + source_issues + product_issues


def selected_dependencies(context, proposal):
    slots = {slot["slot_id"]: slot for slot in proposal["layout"]["slots"]}
    dependencies, blockers, masters = [], [], set()
    for assignment in sorted(proposal["assignments"], key=lambda selected: selected["slot_id"]):
        selected, issues = slot_readiness(context, assignment, slots[assignment["slot_id"]])
        master = selected.get("master_sha256")
        if master and master in masters:
            issues.append("Distinct artwork slots cannot reuse the same master through multiple photo aliases.")
        if master:
            masters.add(master)
        dependencies.append(selected)
        blockers.extend(issues)
    return dependencies, list(dict.fromkeys(blockers))


def readiness_fingerprints(proposal, dependencies):
    selected_ids = {assignment["source_sha256"] for assignment in proposal["assignments"]}
    shared = {field: proposal[field] for field in ("schema_version", "proposal_id", "name", "rationale", "room", "layout")}
    shared.update({"assignments": sorted(proposal["assignments"], key=lambda assignment: assignment["slot_id"]),
                   "selected": dependencies, "observations": {identity: proposal["observations"][identity]
                                                               for identity in sorted(selected_ids)}})
    fingerprint = digest_json(shared)
    return {"shared": fingerprint, **{language: digest_json({"shared": fingerprint, "language": language, "editorial": edition})
                                      for language, edition in proposal.get("editorial", {}).items()}}


def readiness(root, batch, relative, template_id=None):
    from .article_progress import editorial_readiness
    from .artistic_progress import creative_fingerprints, creative_readiness
    from .blockers import classify_issue
    from .wall_progress import wall_fingerprints, wall_readiness

    root = Path(root).resolve()
    path = rooted_path(root, relative)
    if path.suffix.lower() != ".json":
        raise ValueError("Readiness requires a workspace-relative proposal JSON file.")
    proposal = read_document(path)
    declared = validate(proposal)
    if proposal["kind"] != "proposal":
        raise ValueError("Readiness requires a declared V2 proposal, including its selected assignments.")
    context = review_context(root, batch)
    dependencies, blockers = selected_dependencies(context, proposal)
    artistic = creative_readiness(context, proposal)
    wall = wall_readiness(context, proposal, template_id)
    editorial = editorial_readiness(context, proposal, template_id)
    fingerprints = readiness_fingerprints(proposal, dependencies)
    later = "Local runtime/review and migration/restore tools are implemented; actual repeated-batch pilot evidence and owner operating-scope acceptance remain required. Local exports do not approve publication."
    production_blockers = (
        blockers
        + artistic["creative_blockers"]
        + wall["template_mockup_blockers"]
        + editorial["editorial_blockers"]
        + [later]
    )
    structured_blockers = [classify_issue(b) for b in production_blockers]

    source_blockers = [b for b in blockers if "source" in b.lower() or "master" in b.lower()]
    product_blockers = [b for b in blockers if "product" in b.lower() or "print" in b.lower() or "frame" in b.lower()]
    creative_blockers = artistic.get("creative_blockers", [])
    wall_blockers = wall.get("template_mockup_blockers", [])
    editorial_blockers = editorial.get("editorial_blockers", [])

    stage_matrix = {
        "source": {
            "ready": not source_blockers,
            "status": "ready" if not source_blockers else "pending",
            "blockers": source_blockers,
        },
        "product": {
            "ready": not product_blockers,
            "status": "ready" if not product_blockers else "pending",
            "blockers": product_blockers,
        },
        "creative": {
            "ready": artistic.get("creative_ready", False),
            "status": "approved" if artistic.get("creative_ready") else "pending",
            "blockers": creative_blockers,
        },
        "template_mockup": {
            "ready": wall.get("template_mockup_ready", False),
            "status": "approved" if wall.get("template_mockup_ready") else "pending",
            "blockers": wall_blockers,
        },
        "editorial": {
            "ready": editorial.get("editorial_ready", False),
            "status": "approved" if editorial.get("editorial_ready") else "pending",
            "blockers": editorial_blockers,
        },
    }
    export_ready = (
        not blockers
        and artistic.get("creative_ready", False)
        and wall.get("template_mockup_ready", False)
        and editorial.get("editorial_ready", False)
    )

    status_explanations = {
        "passed": "The proposal schema, declared layout, and assignments are syntactically and geometrically valid.",
        "source_product_ready": (
            "All selected pieces map to verified clean masters and approved product facts."
            if not blockers else "Unresolved clean masters or product fact approvals block readiness."
        ),
        "export_ready": (
            "All upstream reviews (source, product, creative, template, mockup, bilingual article) are approved for this proposal."
            if export_ready else "Upstream stage approvals are pending."
        ),
        "accepted_scope_ready": "Requires two-batch pilot execution and explicit owner acceptance of the exact tested scope.",
        "production_ready": "Global production readiness remains disabled under local software contract.",
    }

    return {"schema_version": 2, "kind": "proposal-readiness", "batch": batch, "proposal_id": proposal["proposal_id"],
            "passed": True, "source_product_ready": not blockers, "production_ready": False,
            "export_ready": export_ready, "accepted_scope_ready": False,
            "stage_matrix": stage_matrix, "status_explanations": status_explanations,
            "structured_blockers": structured_blockers,
            "source_product_blockers": blockers, "production_blockers": production_blockers,
            "dependencies": dependencies, "fingerprints": fingerprints, **artistic,
            "creative_fingerprints": creative_fingerprints(fingerprints, artistic),
            **wall, "template_mockup_fingerprints": wall_fingerprints(fingerprints, wall), **editorial,
            "pending_languages": declared["pending_languages"],
            "warnings": ["Readiness resolves recorded operator evidence; it does not prove artwork quality or factual truth.",
                         "No creative decision or language approval is inferred from source/product readiness."]}
