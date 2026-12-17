"""Deterministic unmet-work planning; consent is always a separate action."""
from pathlib import Path
import os
import threading

from ..storage import digest_json, identifier
from .article_inputs import (
    current_shared,
    draft_folder,
    language_selection,
    prepare_brief,
    shared_inputs,
)
from .article_reviews import decision_history as article_decision_history
from .article_reviews import decision_scope as article_decision_scope
from .article_reviews import language_status
from .article_versions import (
    audit_edition,
    draft_drift,
    edition_history,
    edition_scope,
    read_draft,
    submit_edition,
)
from .artistic_candidates import candidate_state
from .artistic_store import journal_ids
from .automation_config import (
    config_fingerprint,
    configuration,
    probe_fingerprint,
    runtime_status,
)
from .automation_store import (
    TERMINAL,
    automation_path,
    completion_state,
    enqueue,
    exclusive_lock,
    file_fingerprint,
    jobs,
    transition,
)
from .creative_reviews import creative_history, creative_scope, creative_status
from .observations import linked_masters, observation_scope, observation_state
from .readiness import authoritative_selection
from .registry import prepare, status
from .review_context import review_context
from .store import output_path, read_document, rooted_path, update_document
from .validation import validate
from .wall_mockups import mockup_history, mockup_inputs, mockup_state, render_mockup
from .wall_reviews import decision_scope as wall_decision_scope
from .wall_reviews import wall_decision_history, wall_decision_status


_OVERVIEW_RUNTIME_CACHE = {}
_OVERVIEW_RUNTIME_LOCK = threading.Lock()


def overview_runtime(root):
    """Cache display diagnostics by filesystem change hints, never admission.

    Every actual worker admission still calls runtime_status. Repeated polling
    only repeats full usage/storage/probe validation when its retained inputs
    change, and concurrent ticks cannot duplicate that expensive validation.
    """
    from .safe_io import is_link_or_junction
    signature = {}
    folder = automation_path(root, '.')
    if folder.exists():
        for directory, children, filenames in os.walk(folder, followlinks=False):
            for child in children:
                if is_link_or_junction(Path(directory) / child):
                    raise ValueError('Automation overview refuses linked storage directories.')
            for filename in filenames:
                path = Path(directory) / filename
                stat = path.lstat()
                if stat.st_nlink > 1 or is_link_or_junction(path):
                    raise ValueError('Automation overview refuses linked storage files.')
                signature[path.relative_to(root).as_posix()] = [stat.st_mtime_ns, stat.st_size]
    for relative in ('.tmp/framzia-restore.json', '.tmp/framzia-restore-complete.json'):
        path = rooted_path(root, relative)
        if path.is_file():
            stat = path.stat()
            signature[relative] = [stat.st_mtime_ns, stat.st_size]
    config = configuration(root)
    executable = config.get('executable')
    if executable and Path(executable).is_file():
        stat = Path(executable).stat()
        signature['<configured-executable>'] = [stat.st_mtime_ns, stat.st_size]
    fingerprint = digest_json(signature)
    key = str(root)
    with _OVERVIEW_RUNTIME_LOCK:
        previous = _OVERVIEW_RUNTIME_CACHE.get(key)
        if previous is None or previous[0] != fingerprint:
            if len(_OVERVIEW_RUNTIME_CACHE) >= 64:
                _OVERVIEW_RUNTIME_CACHE.pop(next(iter(_OVERVIEW_RUNTIME_CACHE)))
            previous = (fingerprint, runtime_status(root))
            _OVERVIEW_RUNTIME_CACHE[key] = previous
        return previous[1]


def selection_path(batch):
    return Path("automation/batches") / identifier(batch) / "selection.json"


def set_selection(root, batch, relative):
    selected = read_document(rooted_path(root, relative))
    required = {"layout_path", "candidate_ids", "template_id", "identities"}
    if not isinstance(selected, dict) or set(selected) != required:
        raise ValueError("Selection requires layout_path, candidate_ids, template_id and identities.")
    layout = read_document(rooted_path(root, selected["layout_path"]))
    validate(layout)
    if layout["kind"] != "layout" or not 6 <= len(layout["slots"]) <= 12:
        raise ValueError("Automation requires a supplied, valid 6–12-piece layout.")
    ids = selected["candidate_ids"]
    if not isinstance(ids, list) or not 1 <= len(ids) <= 3 or len(set(ids)) != len(ids):
        raise ValueError("Supply one through three distinct candidate IDs for an artistic shortlist.")
    for candidate_id in ids:
        identifier(candidate_id)
    if selected["template_id"] is not None:
        identifier(selected["template_id"])
    if selected["identities"] is not None and (not isinstance(selected["identities"], list) or not selected["identities"]):
        raise ValueError("identities must be null for all inspected sources or an explicit nonempty shortlist.")
    with exclusive_lock(root, "queue"):
        update_document(root, selection_path(batch), selected)
    return selected


def selection_for(root, batch):
    path = output_path(root, selection_path(batch))
    return read_document(path) if path.exists() else None


def source_attachment(state):
    return {"path": state["image"]["snapshot"], "sha256": state["identity"], "media_type": state["image"]["media_type"]}


def captured_paths(root, paths):
    return {str(path).replace("\\", "/"): file_fingerprint(root, path) for path in paths}


def build_spec(root, batch, task, inputs):
    config = configuration(root)
    marker = completion_state(root, batch)
    if not marker["input_current"]:
        raise ValueError("Explicit completion marker is missing or stale; finish intake and mark the exact batch complete.")
    selected = {"batch_fingerprint": marker["input_fingerprint"], **inputs}
    return {"schema_version": 2, "kind": "automation-job", "batch": batch, "task": task,
            "input_fingerprint": digest_json(selected), "inputs": selected,
            "runtime_fingerprint": config_fingerprint(config), "runtime_probe_fingerprint": probe_fingerprint(root, config)}


def observation_jobs(root, context, config):
    identities = sorted({photo["sha256"] for photo in context.preparation["files"]} | linked_masters(context))
    needed = [observation_state(context, identity) for identity in identities]
    needed = [state for state in needed if state["observation_status"] != "recorded" and state["available"]]
    queued = pending_observation_jobs(root, context.batch, needed)
    covered = {identity for job in queued for identity in job["spec"]["inputs"]["identities"]}
    needed = [state for state in needed if state["identity"] not in covered]
    width = config["limits"]["observation_group_size"]
    for offset in range(0, len(needed), width):
        group = needed[offset:offset + width]
        identities = [state["identity"] for state in group]
        paths = [Path("work/v2") / observation_scope(context.batch, identity)[0] / "current.json" for identity in identities]
        inputs = {"identities": identities, "attachments": [source_attachment(state) for state in group],
                  "context": {"sources": group, "instruction": "Inspect every attached full image directly. These groups never limit later artistic selection."},
                  "dependencies": captured_paths(root, paths), "targets": {}}
        spec = build_spec(root, context.batch, "observations", inputs)
        queued.append(enqueue(root, spec, config["limits"]))
    return sorted(queued, key=lambda job: job["job_id"])


def pending_observation_jobs(root, batch, needed):
    identities = {state["identity"] for state in needed}
    return [job for job in jobs(root) if job["batch"] == batch and job["kind"] == "observations"
            and job["state"] not in TERMINAL and identities.intersection(job["spec"]["inputs"]["identities"])]


def candidate_inputs(root, context, selected):
    identities = selected["identities"] or sorted({photo["sha256"] for photo in context.preparation["files"]} | linked_masters(context))
    states = [observation_state(context, identity) for identity in identities]
    if any(state["observation_status"] != "recorded" for state in states):
        raise ValueError("Complete actual source-linked inspections before artistic drafting across groups.")
    usable = [state for state in states if state["observation"]["disposition"] != "exclude"]
    layout = read_document(rooted_path(root, selected["layout_path"]))
    validate(layout)
    if layout["kind"] != "layout" or not 6 <= len(layout["slots"]) <= 12:
        raise ValueError("The supplied current layout must contain 6–12 pieces.")
    if len(usable) < len(layout["slots"]):
        raise ValueError("There are too few inspected, non-excluded sources for the selected layout.")
    paths = [Path("work/v2") / observation_scope(context.batch, state["identity"])[0] / "current.json" for state in states]
    paths.extend([selected["layout_path"], Path("work/v2") / selection_path(context.batch)])
    paths.extend(Path("work/v2") / context.batch / "creative/candidates" / candidate_id / "current.json"
                 for candidate_id in selected["candidate_ids"])
    draft = f"work/v2/{context.batch}/candidates.automation.draft.json"
    return {"identities": [state["identity"] for state in usable], "attachments": [source_attachment(state) for state in usable],
            "context": {"sources": states, "layout": layout, "candidate_ids": selected["candidate_ids"],
                        "approved_product_bindings": approved_product_bindings(context, [state["identity"] for state in usable]),
                        "instruction": "Author distinct artistic ideas, roles, hierarchy, tension, room relationships and replacement challenges. Palette and category similarity are not artistic judgment."},
            "dependencies": captured_paths(root, paths), "targets": captured_paths(root, [draft])}


def approved_product_bindings(context, identities):
    available, ambiguous = {}, set()
    for photo in sorted({source["sha256"] for source in context.preparation["files"]}):
        source, source_authority, source_issues = authoritative_selection(context, "source", photo)
        product, product_authority, product_issues = authoritative_selection(context, "product", photo)
        if source_issues or product_issues:
            continue
        for identity in (photo, source["candidate"]["master_sha256"]):
            if identity not in identities:
                continue
            binding = {"product_id": product["candidate"]["product_id"], "source": source_authority, "product": product_authority}
            if identity in available and available[identity] != binding:
                ambiguous.add(identity)
            available[identity] = binding
    return {identity: binding for identity, binding in available.items() if identity not in ambiguous}


def plan_candidates(root, context, selected, config):
    existing = set(journal_ids(root, Path(context.batch) / "creative/candidates"))
    requested, feedback = [], []
    layout = read_document(rooted_path(root, selected["layout_path"]))
    for candidate_id in selected["candidate_ids"]:
        if candidate_id not in existing:
            requested.append(candidate_id)
            continue
        state = candidate_state(context, candidate_id)
        history = creative_history(context, candidate_id)
        decision = creative_status(state, history)
        if decision in ("changes_requested", "rejected", "stale") or state["candidate"]["proposal"]["layout"] != layout:
            requested.append(candidate_id)
            feedback.append({"candidate": state["candidate"], "history": history, "issues": state["issues"]})
    if not requested:
        return []
    inputs = candidate_inputs(root, context, {**selected, "candidate_ids": requested})
    inputs["context"]["previous_candidates_and_feedback"] = feedback
    inputs["dependencies"].update(captured_paths(root, [Path("work/v2") / context.batch / "creative/decisions" / candidate_id / "current.json" for candidate_id in requested]))
    return [enqueue(root, build_spec(root, context.batch, "candidates", inputs), config["limits"])]


def article_inputs(root, selection):
    shared = current_shared(root, selection)
    if shared["payload"] != shared_inputs(root, selection) or shared["payload"]["issues"]:
        raise ValueError("Selected article inputs need review or an explicit brief --refresh before agent drafting.")
    folder = Path("work/v2") / draft_folder(selection)
    metadata = read_document(rooted_path(root, folder / "metadata.json"))
    if not metadata.get("canonical_url") or not metadata.get("og_image_url"):
        raise ValueError(f"Supply real {selection['language']} canonical and OG destinations in metadata.json before drafting.")
    files = shared["payload"]["mockup"]["artifacts"]["files"]
    attachments = [{"path": record["path"], "sha256": record["sha256"], "media_type": "image/png"}
                   for name, record in files.items() if name == "full.png" or name.startswith("detail-")]
    dependencies = captured_paths(root, [folder / "article-brief.json", Path("work/v2") / edition_scope(selection)[0] / "current.json",
                                        Path("work/v2") / article_decision_scope(selection)[0] / "current.json"])
    history = edition_history(root, selection)
    previous = read_draft(root, selection, shared) if history else None
    return {"selection": selection, "shared_version": shared["version"], "attachments": attachments,
            "context": {"brief": read_document(rooted_path(root, folder / "article-brief.json")), "metadata": metadata,
                        "previous_article": previous, "feedback": article_decision_history(root, selection)},
            "destinations": editorial_destinations(root, selection),
            "dependencies": dependencies, "targets": captured_paths(root, [folder / "article.md", folder / "metadata.json"])}


def editorial_destinations(root, selection):
    destinations = {}
    for language in ("ar", "en"):
        path = output_path(root, draft_folder(language_selection(selection, language)) / "metadata.json")
        metadata = read_document(path)
        destinations[language] = {field: metadata.get(field) for field in ("canonical_url", "og_image_url")}
    return destinations


def plan_edition(root, edition, config):
    state = language_status(root, edition)
    selection = {**edition, "stage": "article"}
    if state["decision_status"] == "approved":
        return [], []
    history = edition_history(root, edition)
    path = output_path(root, draft_folder(edition) / "article.md")
    edited = path.exists() and (not history or draft_drift(root, edition, current_shared(root, edition), history[-1]))
    if edited:
        audit = audit_edition(root, edition)
        if not audit["passed"]:
            return [], [{"kind": "needs-input", "message": "Edited draft preserved: " + "; ".join(audit["errors"]), "selection": selection}]
        submit_edition(root, edition)
        return [], [{"kind": "needs-review", "message": "Your edited draft was validated and submitted; review this exact edition.", "selection": selection}]
    if state["decision_status"] in ("unreviewed", "stale"):
        return [], [{"kind": "needs-review", "message": "Review the exact " + edition["language"] + " edition.", "selection": selection}]
    inputs = article_inputs(root, edition)
    return [enqueue(root, build_spec(root, edition["batch"], "article", inputs), config["limits"])], []


def plan_articles(root, selection, config):
    brief = prepare_brief(root, selection, False)
    if brief["issues"]:
        raise ValueError("Article drafting requires current approved source, product, creative, template and mockup inputs.")
    planned, actions = [], []
    for language in ("ar", "en"):
        edition = language_selection(selection, language)
        try:
            added, needed = plan_edition(root, edition, config)
            planned.extend(added)
            actions.extend(needed)
        except (ValueError, FileNotFoundError) as error:
            actions.append({"kind": "needs-input", "message": str(error), "selection": {**edition, "stage": "article"}})
    return planned, actions


def visual_check_job(root, selection, state, config):
    attachments = [{"path": reference["path"], "sha256": reference["sha256"], "media_type": "image/png"}
                   for name, reference in state["artifacts"]["files"].items() if name == "full.png" or name.startswith("detail-")]
    pointer = Path("work/v2") / selection["batch"] / "mockups" / selection["candidate_id"] / selection["template_id"] / "current.json"
    wall = {**selection, "stage": "mockup"}
    feedback = wall_decision_history(review_context(root, selection["batch"]), wall)
    decision_pointer = Path("work/v2") / wall_decision_scope(wall)[0] / "current.json"
    inputs = {"selection": selection, "render_version": state["render_version"], "attachments": attachments,
              "context": {"candidate": state["inputs"]["candidate"], "scale": state["scale"], "issues": state["issues"], "feedback": feedback,
                          "instruction": "Inspect the whole composition and every frontal detail for identity, proportion, crop, perspective, rhythm and cohesion. Describe concrete refinements; never approve or silently change geometry."},
              "dependencies": captured_paths(root, [pointer, decision_pointer]), "targets": {}}
    return enqueue(root, build_spec(root, selection["batch"], "visual-check", inputs), config["limits"])


def plan_followthrough(root, context, selected, config):
    planned, actions = [], []
    for candidate_id in selected["candidate_ids"]:
        candidate = candidate_state(context, candidate_id)
        if creative_status(candidate, creative_history(context, candidate_id)) != "approved":
            actions.append({"kind": "needs-review", "message": "Review the exact artistic candidate.", "selection": {"batch": context.batch, "stage": "creative", "candidate_id": candidate_id}})
            continue
        if selected["template_id"] is None:
            actions.append({"kind": "needs-input", "message": "Select a matching submitted template before rendering this candidate."})
            continue
        selection = {"batch": context.batch, "candidate_id": candidate_id, "template_id": selected["template_id"]}
        inputs = mockup_inputs(context, candidate_id, selected["template_id"])
        if not inputs["layout_matches"] or not inputs["sources_available"]:
            actions.extend({"kind": "needs-input", "message": issue} for issue in inputs["issues"])
            continue
        history = mockup_history(context, candidate_id, selected["template_id"])
        if not history or history[-1]["payload"]["inputs"] != inputs:
            render_mockup(root, context.batch, candidate_id, selected["template_id"])
        wall = {**selection, "stage": "mockup"}
        state = mockup_state(context, candidate_id, selected["template_id"])
        decision = wall_decision_status(state, wall_decision_history(context, wall))
        if decision != "approved":
            checked = visual_check_job(root, selection, state, config)
            if checked["state"] not in ("needs-review", "completed", "failed", "cancelled"):
                planned.append(checked)
            actions.append({"kind": "needs-review", "message": "Inspect and decide the exact complete rendered composition.", "selection": wall})
            if decision in ("rejected", "changes_requested"):
                actions.append({"kind": "needs-input", "message": "Use the review feedback and visual-check refinements to correct the supplied layout/template or candidate, then render and review the changed version.", "selection": wall})
            actions.extend({"kind": "needs-input", "message": issue} for issue in state["issues"])
            continue
        added, needs = plan_articles(root, selection, config)
        planned.extend(added)
        actions.extend(needs)
    return planned, actions


def invalidate_changed_jobs(root, batch):
    fingerprint = completion_state(root, batch)["input_fingerprint"]
    with exclusive_lock(root, "queue"):
        for job in jobs(root):
            if job["batch"] == batch and job["state"] in ("queued", "paused", "needs-input", "retryable-failure"):
                pending = automation_path(root, Path("jobs") / job["job_id"] / "result.json")
                if pending.exists():
                    from .automation_apply import validate_snapshot
                    try:
                        validate_snapshot(root, job, read_document(pending)["draft"]["payload"])
                        continue
                    except ValueError:
                        transition(root, job, "failed", {"message": "Retained result inputs changed; preserve the result and plan new work."})
                        continue
                spec = job.get("spec", {})
                inputs = spec.get("inputs", {})
                batch_fp = inputs.get("batch_fingerprint")
                stale = (batch_fp is not None and batch_fp != fingerprint)
                runtime_fp = spec.get("runtime_fingerprint")
                if runtime_fp:
                    stale = stale or runtime_fp != config_fingerprint(configuration(root))
                probe_fp = spec.get("runtime_probe_fingerprint")
                if probe_fp:
                    stale = stale or probe_fp != probe_fingerprint(root, configuration(root))
                deps = inputs.get("dependencies")
                if isinstance(deps, dict):
                    stale = stale or any(file_fingerprint(root, path) != expected for path, expected in deps.items())
                if stale:
                    transition(root, job, "failed", {"message": "Stale input inventory; old job evidence retained. Mark the complete changed batch and plan again."})


def plan(root, batch):
    root = Path(root).resolve()
    config = configuration(root)
    invalidate_changed_jobs(root, batch)
    marker = completion_state(root, batch)
    if not marker["input_current"]:
        return {"batch": batch, "jobs": [], "next_actions": [{"kind": "needs-input", "message": "Finish copying and explicitly mark this exact batch complete."}], "production_ready": False}
    prepare(root, batch)
    context = review_context(root, batch)
    settle_reviewed_jobs(root, context)
    planned = observation_jobs(root, context, config)
    actions = []
    selected = selection_for(root, batch)
    if planned:
        actions.append({"kind": "agent-work", "message": "Run queued full-image inspections; the runtime must first pass its capability probe."})
    elif selected is None:
        actions.append({"kind": "needs-input", "message": "Supply a 6–12-piece layout and artistic shortlist IDs with automation select; groups do not restrict selection."})
    else:
        try:
            planned.extend(plan_candidates(root, context, selected, config))
            if not planned:
                added, actions = plan_followthrough(root, context, selected, config)
                planned.extend(added)
        except (ValueError, FileNotFoundError) as error:
            actions.append({"kind": "needs-input", "message": str(error)})
    planned_state = {"batch": batch, "jobs": [job_summary(job) for job in planned], "next_actions": actions,
                     "runtime": runtime_status(root), "new_approvals": 0, "production_ready": False,
                     "input_fingerprint": marker["input_fingerprint"]}
    update_document(root, Path("automation/batches") / batch / "last-plan.json", planned_state)
    return planned_state


def reviewed_job(root, context, job):
    if job["kind"] == "candidates":
        summaries = job["result"]["summary"]["candidates"]
        for candidate in summaries:
            state = candidate_state(context, candidate["candidate_id"])
            history = creative_history(context, candidate["candidate_id"])
            if (state["candidate_version"] != candidate["candidate_version"]
                    or creative_status(state, history) not in ("approved", "rejected", "changes_requested")
                    or not decision_changed(root, job, creative_scope(context.batch, candidate["candidate_id"]))):
                return False
        return True
    selection = job["spec"]["inputs"].get("selection")
    if job["kind"] == "article":
        state = language_status(root, selection)
        version = job["result"]["summary"]["submitted"]["subject_version"]
        return (state.get("subject_version") == version and state["decision_status"] in ("approved", "rejected", "changes_requested")
                and decision_changed(root, job, article_decision_scope(selection)))
    if job["kind"] == "visual-check":
        state = mockup_state(context, selection["candidate_id"], selection["template_id"])
        history = wall_decision_history(context, {**selection, "stage": "mockup"})
        return (state["render_version"] == job["spec"]["inputs"]["render_version"]
                and wall_decision_status(state, history) in ("approved", "rejected", "changes_requested")
                and decision_changed(root, job, wall_decision_scope({**selection, "stage": "mockup"})))
    return False


def decision_changed(root, job, scope):
    relative = (Path("work/v2") / scope[0] / "current.json").as_posix()
    return file_fingerprint(root, relative) != job["spec"]["inputs"]["dependencies"].get(relative)


def settle_reviewed_jobs(root, context):
    with exclusive_lock(root, "queue"):
        for job in jobs(root):
            if job["batch"] == context.batch and job["state"] == "needs-review" and reviewed_job(root, context, job):
                transition(root, job, "completed", {"message": "An actual current exact-version owner decision was recorded; follow-up work remains separately planned."})


def job_summary(job):
    spec = job.get("spec", {})
    attempts = job.get("attempts", [])
    total_duration = 0.0
    for att in attempts:
        if isinstance(att.get("duration_seconds"), (int, float)):
            total_duration += att["duration_seconds"]
        elif att.get("started_at") and att.get("finished_at"):
            try:
                from datetime import datetime
                s = datetime.fromisoformat(att["started_at"])
                f = datetime.fromisoformat(att["finished_at"])
                total_duration += max(0.0, (f - s).total_seconds())
            except Exception:
                pass

    state = job.get("state", "pending")
    allowed_recovery = None
    if state == "retryable-failure":
        allowed_recovery = "retry"
    elif state in ("paused", "needs-input"):
        allowed_recovery = "resume"
    elif state == "running":
        allowed_recovery = "pause"
    elif state == "stale":
        allowed_recovery = "replan"

    stale_reason = job.get("stale_reason")
    if not stale_reason and state == "stale":
        stale_reason = "Inputs, configuration, or probe evidence changed while the job was queued."

    summary = {field: entry for field, entry in job.items() if field != "spec"}
    summary.update({
        "input_fingerprint": spec.get("input_fingerprint"),
        "task": spec.get("task", job.get("task")),
        "attempt_count": len(attempts),
        "duration_seconds": round(total_duration, 3) if total_duration > 0 else None,
        "stale_reason": stale_reason,
        "allowed_recovery_action": allowed_recovery,
    })
    return summary


def batch_summary(root, batch):
    from .blockers import classify_issue

    marker = completion_state(root, batch)
    summary = status(root, batch)
    messages = summary["next_actions"]
    if not marker["input_current"]:
        messages = ["Finish copying, then explicitly mark this batch complete."] + messages
    actions = []
    for message in messages:
        classified = classify_issue(message, default_stage="intake")
        kind_map = {
            "owner_input": "needs-input",
            "review": "needs-review",
            "agent_work": "agent-work",
            "runtime_limit": "retryable-failure",
            "stale_state": "needs-input",
            "integrity_failure": "failed",
        }
        kind = kind_map.get(classified["category"], "needs-input")
        actions.append({
            "kind": kind,
            "code": classified["code"],
            "stage": classified["stage"],
            "severity": classified["severity"],
            "actor": classified["actor"],
            "category": classified["category"],
            "title": classified["code"].replace("_", " ").title(),
            "message": message,
            "next_action": classified["next_action"],
        })
    last_plan = automation_path(root, Path("batches") / batch / "last-plan.json")
    if marker["input_current"] and last_plan.exists():
        saved = read_document(last_plan)
        if saved["input_fingerprint"] == marker["input_fingerprint"]:
            actions = saved["next_actions"] + actions
    return {"batch": batch, "marked_complete": marker["marked_complete"], "input_current": marker["input_current"],
            "next_actions": actions, "summary": summary}


def automation_status(root, batch=None):
    root = Path(root).resolve()
    folder = rooted_path(root, "inbox")
    batches = [identifier(batch)] if batch else sorted(path.name for path in folder.iterdir() if path.is_dir()) if folder.exists() else []
    control = automation_path(root, "control.json")
    return {"schema_version": 2, "kind": "automation-status", "batches": [batch_summary(root, name) for name in batches],
            "jobs": [job_summary(job) for job in jobs(root) if batch is None or job["batch"] == batch],
            "runtime": runtime_status(root), "paused": read_document(control).get("paused", False) if control.exists() else False,
            "production_ready": False}


def automation_overview(root, batch=None):
    root = Path(root).resolve()
    folder = rooted_path(root, "inbox")
    batches = [identifier(batch)] if batch else sorted(path.name for path in folder.iterdir() if path.is_dir()) if folder.exists() else []
    control = automation_path(root, "control.json")
    paused = read_document(control).get("paused", False) if control.exists() else False
    r_status = overview_runtime(root)

    batch_summaries = []
    for name in batches:
        marker = completion_state(root, name)
        batch_summaries.append({
            "batch": name,
            "marked_complete": marker.get("marked_complete", False),
            "input_current": marker.get("input_current", False),
        })

    all_jobs = jobs(root)
    filtered = [j for j in all_jobs if batch is None or j.get("batch") == batch]
    job_counts = {}
    for j in filtered:
        st = j.get("state", "unknown")
        job_counts[st] = job_counts.get(st, 0) + 1

    # A refresh hint, never authority: current heads/drafts only, without decoding
    # every historical revision or rendering every batch review on each tick.
    import os
    revisions = {}
    for relative in ('automation/config.json', 'automation/probe.json'):
        current = output_path(root, relative)
        if current.is_file():
            stat = current.stat()
            revisions[current.relative_to(root).as_posix()] = [stat.st_mtime_ns, stat.st_size]
    for name in batches:
        selected_root = output_path(root, name)
        for directory, children, filenames in os.walk(selected_root):
            children[:] = [child for child in children if child not in ('versions', 'reviews', 'presentations', 'exports', 'images', 'artifacts')]
            for filename in filenames:
                if filename in ('current.json', 'source-review-current.json', 'article.md', 'metadata.json') or filename.endswith('.draft.json'):
                    path = Path(directory) / filename
                    safe = rooted_path(root, path.relative_to(root))
                    stat = safe.stat()
                    revisions[safe.relative_to(root).as_posix()] = [stat.st_mtime_ns, stat.st_size]

    return {
        "schema_version": 2,
        "kind": "automation-overview",
        "batch": batch,
        "batches": batch_summaries,
        "job_counts": job_counts,
        "total_jobs": len(filtered),
        "detail_revision": digest_json(revisions),
        "queue_revision": digest_json({job['job_id']: job['event_version'] for job in filtered}),
        "runtime": {
            "mode": r_status.get("mode"),
            "ready": r_status.get("ready"),
            "enabled": r_status.get("enabled"),
            "issues_count": len(r_status.get("issues", [])),
            "issues": r_status.get('issues', []),
            "model": r_status.get('model'),
            "limits": r_status.get('limits'),
            "usage": r_status.get('usage'),
            "config_fingerprint": r_status.get('config_fingerprint'),
        },
        "paused": paused,
        "production_ready": False,
    }
