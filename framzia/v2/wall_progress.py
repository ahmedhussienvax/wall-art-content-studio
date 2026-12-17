from pathlib import Path

from ..storage import digest_json, identifier
from .artistic_candidates import artistic_proposal
from .artistic_store import journal_ids
from .review_context import review_context
from .wall_mockups import mockup_history, mockup_state
from .wall_reviews import template_authority, wall_decision_history, wall_decision_status
from .wall_templates import template_state


def empty_progress():
    return {"total": 0, "eligible": 0, "approved": 0, "rejected": 0, "changes_requested": 0,
            "unreviewed": 0, "stale": 0, "decisions": 0}


def count_subject(context, selection, summary):
    state = (template_state(context, selection["template_id"]) if selection["stage"] == "template" else
             mockup_state(context, selection["candidate_id"], selection["template_id"]))
    history = wall_decision_history(context, selection)
    summary["total"] += 1
    summary["eligible"] += not state["issues"]
    summary[wall_decision_status(state, history)] += 1
    summary["decisions"] += len(history)


def wall_progress(root, batch):
    context = review_context(root, batch)
    templates, mockups = empty_progress(), empty_progress()
    for template_id in journal_ids(root, Path(identifier(batch)) / "templates"):
        count_subject(context, {"batch": batch, "stage": "template", "template_id": template_id, "candidate_id": None}, templates)
    folder = Path(batch) / "mockups"
    for candidate_id in journal_ids(root, folder):
        for template_id in journal_ids(root, folder / candidate_id):
            count_subject(context, {"batch": batch, "stage": "mockup", "template_id": template_id, "candidate_id": candidate_id}, mockups)
    return {"template_reviews": templates, "mockup_reviews": mockups}


def wall_readiness(context, proposal, template_id):
    if template_id is None:
        return {"template_ready": False, "mockup_ready": False, "template_mockup_ready": False,
                "template_mockup_dependencies": None,
                "template_mockup_blockers": ["Select a submitted template with readiness --template-id to check its mockup dependencies."]}
    template = template_state(context, template_id)
    authority = template_authority(context, template_id)
    template_ready = authority["decision_status"] == "approved" and not template["issues"]
    issues = list(template["issues"])
    if not template_ready:
        issues.append("The selected template needs a current exact-version approval.")
    candidate_id = proposal["proposal_id"]
    history = mockup_history(context, candidate_id, template_id)
    dependencies = {"template": authority, "candidate_id": candidate_id, "render_version": None, "decision_id": None}
    mockup_ready = False
    if history:
        state = mockup_state(context, candidate_id, template_id)
        selection = {"batch": context.batch, "stage": "mockup", "template_id": template_id, "candidate_id": candidate_id}
        decisions = wall_decision_history(context, selection)
        status = wall_decision_status(state, decisions)
        matches = artistic_proposal(proposal) == state["current_inputs"]["candidate"]["proposal"]
        mockup_ready = status == "approved" and not state["issues"] and matches
        dependencies.update({"render_version": state["render_version"], "state_hash": digest_json(state),
                             "decision_id": decisions[-1]["version"] if decisions else None, "decision_status": status})
        issues.extend(state["issues"])
        if not matches:
            issues.append("Declared proposal differs from the exact rendered creative candidate.")
    if not mockup_ready:
        issues.append("The selected template and candidate need a current rendered mockup and exact-version approval.")
    return {"template_ready": template_ready, "mockup_ready": mockup_ready, "template_mockup_ready": template_ready and mockup_ready,
            "template_mockup_dependencies": dependencies, "template_mockup_blockers": list(dict.fromkeys(issues))}


def wall_fingerprints(fingerprints, wall):
    return {language: digest_json({"source_product": fingerprint, "wall": wall["template_mockup_dependencies"],
                                   "ready": wall["template_mockup_ready"]}) for language, fingerprint in fingerprints.items()}
