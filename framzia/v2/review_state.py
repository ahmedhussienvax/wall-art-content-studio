from ..storage import digest_json
from .fact_validation import fact_issues
from .facts import catalog_conflicts, current_facts, seed_facts
from .review_context import photo_aliases, photo_present, photo_reference
from .store import verified_snapshot


def snapshot_description(context, identity):
    source = context.registry["sources"].get(identity)
    if source is None:
        raise ValueError("A selected source snapshot is missing from the V2 registry.")
    verified_snapshot(context.root, source)
    return {field: source[field] for field in ("sha256", "snapshot", "media_type", "width_px", "height_px")}


def source_selection(context, identity):
    review = context.source_review or {category: [] for category in ("proposals", "ambiguous", "unsuitable", "unmatched")}
    records = {category: [candidate for candidate in review[category] if candidate["photo_sha256"] == identity]
               for category in ("proposals", "ambiguous", "unsuitable", "unmatched")}
    masters = sorted({candidate["master_sha256"] for candidate in records["proposals"]})
    issues = []
    if records["ambiguous"] or len(masters) > 1:
        issues.append("Ambiguous photo/master mapping; prepare a new explicit pair manifest.")
    if not masters:
        issues.append("No proposed artwork-only master for this photo; prepare sources with an explicit pair.")
    if records["unsuitable"] or identity in masters:
        issues.append("Identical photo/master content is unsuitable artwork-only evidence.")
    selected = {"photo_sha256": identity, "master_sha256": masters[0] if len(masters) == 1 else None,
                "candidate_masters": masters, "ambiguous": bool(records["ambiguous"]),
                "unsuitable": bool(records["unsuitable"])}
    return selected, records, issues


def source_state(context, identity):
    photo_reference(context, identity)
    selected, records, issues = source_selection(context, identity)
    if not photo_present(context, identity):
        issues.append("Selected photo bytes are missing or changed; prepare and review the current content.")
    master = selected["master_sha256"]
    if master and master not in context.masters.values():
        issues.append("Selected master bytes are missing or changed; prepare a new source mapping.")
    images = {"photo": snapshot_description(context, identity)}
    if master:
        images["master"] = snapshot_description(context, master)
    fingerprint = digest_json(selected)
    return {"content_fingerprint": fingerprint, "candidate_version": fingerprint, "candidate": selected,
            "candidate_origin": context.source_review_hash,
            "images": images, "provenance": records, "catalog_issues": [], "issues": issues,
            "input_state": {"photo_aliases": photo_aliases(context, identity),
                            "master_aliases": sorted(path for path, sha in context.masters.items() if sha == master)}}


def product_state(context, identity):
    photo_reference(context, identity)
    version, candidate = current_facts(context.root, context.batch, identity)
    facts = candidate["facts"] if candidate else seed_facts(context, identity)
    binding = context.catalog.get(identity, [])
    issues = fact_issues(facts)
    if candidate is None:
        issues.insert(0, "No submitted product-fact version; prepare, complete and submit a fact draft.")
    if not photo_present(context, identity):
        issues.append("Selected source-photo bytes changed or disappeared; product association is stale.")
    if candidate and candidate["catalog_binding"] != binding:
        issues.append("Selected catalog facts changed; submit and review an updated product-fact version.")
    return {"content_fingerprint": candidate["content_fingerprint"] if candidate else digest_json(facts),
            "candidate_origin": version,
            "candidate_version": version, "candidate": facts,
            "images": {"photo": snapshot_description(context, identity)},
            "provenance": candidate["provenance"] if candidate else {"imported_catalog": binding},
            "catalog_issues": catalog_conflicts(binding), "issues": issues,
            "input_state": {"photo_aliases": photo_aliases(context, identity), "catalog_binding": binding}}


STATES = {"source": source_state, "product": product_state}


def selected_state(context, stage, identity):
    if stage not in STATES:
        raise ValueError("Review stage must be source or product.")
    return STATES[stage](context, identity)


def decision_is_current(state, decision):
    return bool(decision and (decision["decision"] != "approve" or not state["issues"])
                and decision["content_fingerprint"] == state["content_fingerprint"]
                and decision["candidate_version"] == state["candidate_version"])


def decision_status(state, decision):
    if decision is None:
        return "unreviewed"
    if not decision_is_current(state, decision):
        return "stale"
    return {"approve": "approved", "reject": "rejected", "request-changes": "changes_requested"}[decision["decision"]]
