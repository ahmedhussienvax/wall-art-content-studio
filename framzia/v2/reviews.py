from pathlib import Path

from ..storage import digest_json
from .decisions import (append_decision, decision_history, decision_request, publish_decision,
                        requested_history)
from .review_artifacts import save_review, stored_review
from .review_context import review_context
from .review_state import decision_is_current, decision_status, selected_state
from .store import mutation_lock


def displayed_view(context, stage, identity, history):
    selected = selected_state(context, stage, identity)
    current = history[-1] if history else None
    return {"schema_version": 2, "kind": "decision-review", "batch": context.batch, "stage": stage,
            "identity": identity, **selected, "current_decision": current, "history": history,
            "decision_status": decision_status(selected, current), "can_approve": not selected["issues"]}


def review(root, batch, stage, identity):
    root = Path(root).resolve()
    with mutation_lock(root):
        context = review_context(root, batch)
        history = decision_history(root, (batch, stage, identity))
        view = displayed_view(context, stage, identity, history)
        return {**view, **save_review(root, view), "production_ready": False}


def decision_response(view, record, history, repeated):
    latest = history[-1]
    active = record["decision_id"] == latest["decision_id"] and decision_is_current(view, record)
    return {**record, "current_decision": latest, "history": history,
            "idempotent": repeated, "active": active, "production_ready": False}


def decide(root, request):
    root = Path(root).resolve()
    requested = decision_request(request)
    scope = (requested["batch"], requested["stage"], requested["identity"])
    with mutation_lock(root):
        history, pending = requested_history(root, requested)
        view = displayed_view(review_context(root, requested["batch"]), requested["stage"], requested["identity"], history)
        repeated = next((record for record in history if record["request_id"] == digest_json(requested)), None)
        if repeated:
            return decision_response(view, repeated, history, True)
        shown = stored_review(root, scope, requested["expected_hash"])
        if digest_json(view) != requested["expected_hash"] or shown != view:
            raise ValueError("Stale review hash: selected inputs, candidate or current decision changed. Show a fresh v2 review.")
        if requested["decision"] == "approve" and not view["can_approve"]:
            raise ValueError("Approval blocked: " + " ".join(view["issues"]))
        refreshed = displayed_view(review_context(root, requested["batch"]), requested["stage"], requested["identity"], history)
        if refreshed != view:
            raise ValueError("Selected review inputs changed while deciding; show a fresh review.")
        if pending:
            publish_decision(root, pending)
        record = pending or append_decision(root, requested, view, history)
        return decision_response(view, record, history + [record], pending is not None)


def review_counts(root, batch):
    context = review_context(root, batch)
    identities = sorted({source["sha256"] for source in context.preparation["files"]})
    counts, approvals = {}, 0
    for stage in ("source", "product"):
        totals = dict.fromkeys(("approved", "rejected", "changes_requested", "unreviewed", "stale"), 0)
        decisions = 0
        for identity in identities:
            history = decision_history(root, (batch, stage, identity))
            selected = selected_state(context, stage, identity)
            totals[decision_status(selected, history[-1] if history else None)] += 1
            decisions += len(history)
            approvals += sum(record["decision"] == "approve" for record in history)
        counts[stage] = {"total": len(identities), "decisions": decisions, **totals}
    return {"source_reviews": counts["source"], "product_reviews": counts["product"],
            "new_approvals": approvals,
            "unresolved_artwork_sources": len(identities) - counts["source"]["approved"]}
