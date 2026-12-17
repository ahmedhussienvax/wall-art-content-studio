from pathlib import Path

from ..storage import digest_json, identifier
from .artistic_candidates import artistic_proposal, candidate_history, candidate_state
from .artistic_store import journal_ids
from .creative_reviews import creative_history, creative_status
from .observations import linked_masters, observation_state
from .review_context import review_context


def artistic_progress(root, batch):
    context = review_context(root, batch)
    identities = {source["sha256"] for source in context.preparation["files"]} | linked_masters(context)
    inspections = {"total": len(identities), "recorded": 0, "incomplete": 0, "stale": 0, "uninspected": 0, "versions": 0}
    for identity in identities:
        state = observation_state(context, identity)
        inspections[state["observation_status"]] += 1
        inspections["versions"] += state["versions"]
    candidates = journal_ids(root, Path(identifier(batch)) / "creative" / "candidates")
    creative = {"total": len(candidates), "eligible": 0, "approved": 0, "rejected": 0,
                "changes_requested": 0, "unreviewed": 0, "stale": 0, "decisions": 0}
    for candidate_id in candidates:
        state = candidate_state(context, candidate_id)
        history = creative_history(context, candidate_id)
        creative[creative_status(state, history)] += 1
        creative["eligible"] += not state["issues"]
        creative["decisions"] += len(history)
    return {"observations": inspections, "creative_reviews": creative}


def creative_readiness(context, proposal):
    candidate_id = proposal["proposal_id"]
    history = candidate_history(context, candidate_id)
    if not history:
        return {"creative_ready": False, "creative_blockers": ["Submit an inspected, agent-authored artistic candidate for this proposal."],
                "creative_dependencies": {"candidate_id": candidate_id, "candidate_version": None, "decision_id": None}}
    state = candidate_state(context, candidate_id)
    decisions = creative_history(context, candidate_id)
    status = creative_status(state, decisions)
    issues = list(state["issues"])
    if artistic_proposal(proposal) != state["candidate"]["proposal"]:
        issues.append("Declared proposal differs from the saved artistic candidate's selected images, notes or layout; submit and review it.")
    if status != "approved":
        issues.append(f"Creative candidate requires a current exact-version owner approval; current status is {status}.")
    dependencies = {"candidate_id": candidate_id, "candidate_version": state["candidate_version"],
                    "content_fingerprint": state["content_fingerprint"], "decision_id": decisions[-1]["version"] if decisions else None,
                    "decision_status": status, "observation_versions": {identity: inspection["observation_version"]
                                                                         for identity, inspection in state["observations"].items()},
                    "declared_proposal_matches": artistic_proposal(proposal) == state["candidate"]["proposal"]}
    return {"creative_ready": not issues, "creative_blockers": issues, "creative_dependencies": dependencies}


def creative_fingerprints(source_fingerprints, creative):
    return {language: digest_json({"source_product": fingerprint, "creative": creative["creative_dependencies"],
                                   "creative_ready": creative["creative_ready"]})
            for language, fingerprint in source_fingerprints.items()}
