"""Validate untrusted draft results and import through existing stage APIs."""
import os
import tempfile
from pathlib import Path

from ..storage import digest_bytes, digest_json
from .article_inputs import current_shared, draft_folder, shared_inputs
from .article_reviews import review_edition
from .article_versions import edition_scope, submit_edition
from .artistic_candidates import (
    artistic_proposal,
    candidate_draft,
    candidate_scope,
    selected_images,
    submit_candidates,
)
from .artistic_store import pending_records
from .automation_config import config_fingerprint, configuration, probe_fingerprint
from .automation_store import automation_path, completion_state, file_fingerprint
from .observations import (
    inspection_issues,
    observation_draft,
    observation_scope,
    submit_observations,
)
from .store import (
    decoded_document,
    immutable_bytes,
    json_bytes,
    mutation_lock,
    output_path,
    read_document,
    relative_path,
    rooted_path,
    update_document,
)
from .validation import nonempty_text, object_fields


class ApplyConflict(ValueError):
    pass


def validate_result(job, draft):
    object_fields(draft, ("schema_version", "kind", "job_id", "input_fingerprint", "task", "payload"), "runtime draft")
    spec = job["spec"]
    if (type(draft["schema_version"]) is not int or draft["schema_version"] != 2 or draft["kind"] != "automation-draft"
            or draft["job_id"] != job["job_id"] or draft["input_fingerprint"] != spec["input_fingerprint"] or draft["task"] != spec["task"]):
        raise ValueError("Runtime result envelope does not match the exact queued task and input fingerprint.")
    validators = {"observations": validate_observations, "candidates": validate_candidates,
                  "article": validate_article, "visual-check": validate_visual_check}
    validators[spec["task"]](spec, draft["payload"])
    return draft["payload"]


def validate_observations(spec, payload):
    observation_draft(payload, spec["batch"])
    if {entry["source_sha256"] for entry in payload["observations"]} != set(spec["inputs"]["identities"]):
        raise ValueError("Runtime observations must cover exactly the attached selected image identities.")
    for observation in payload["observations"]:
        issues = inspection_issues(observation)
        if issues:
            raise ValueError("Runtime did not provide an actual complete direct-image inspection: " + "; ".join(issues))


def validate_candidates(spec, payload):
    candidate_draft(payload, spec["batch"])
    context = spec["inputs"]["context"]
    if {candidate["candidate_id"] for candidate in payload["candidates"]} != set(context["candidate_ids"]):
        raise ValueError("Runtime candidate IDs differ from the explicitly requested shortlist.")
    observations = {source["identity"]: source["observation"] for source in context["sources"]}
    for candidate in payload["candidates"]:
        proposal = candidate["proposal"]
        if proposal["layout"] != context["layout"]:
            raise ValueError("Runtime cannot change the supplied layout geometry.")
        identities = set(selected_images(proposal))
        if not identities <= set(spec["inputs"]["identities"]) or set(proposal["sources"]) != identities or set(proposal["observations"]) != identities:
            raise ValueError("Runtime candidate sources must be an exact subset of the inspected attached inputs.")
        for identity in identities:
            if observations[identity]["disposition"] == "exclude" or proposal["observations"][identity] != observations[identity]["visual_description"]:
                raise ValueError("Candidate must retain the exact saved visual description of each non-excluded source.")
        bindings = context["approved_product_bindings"]
        products = {}
        for assignment in proposal["assignments"]:
            product_id = bindings.get(assignment["source_sha256"], {}).get("product_id")
            if assignment["product_id"] != product_id:
                raise ValueError("Runtime product mapping must match the supplied exact approved source/product binding, or remain null.")
            if product_id:
                products[product_id] = {"product_id": product_id, "verification": "unverified", "supported_print_sizes_cm": None, "facts": {}}
        if proposal["products"] != products:
            raise ValueError("Runtime cannot invent product facts or change the supplied product declarations.")


def validate_article(spec, payload):
    object_fields(payload, ("article", "metadata", "concept", "research_sources"), "article draft output")
    for field in ("article", "concept"):
        nonempty_text(payload[field], "article output." + field)
    if not isinstance(payload["metadata"], dict) or not isinstance(payload["research_sources"], list):
        raise ValueError(  # noqa: TRY004 - Worker catches ValueError for invalid drafts.
            "Article output requires metadata and explicit research source references.")
    for reference in payload["research_sources"]:
        nonempty_text(reference, "research source")
    supplied = spec["inputs"]["context"]["metadata"]
    for field in ("canonical_url", "og_image_url", "language"):
        if payload["metadata"].get(field) != supplied.get(field):
            raise ValueError("Runtime cannot change the selected language or supplied publication destinations.")


def validate_visual_check(spec, payload):
    object_fields(payload, ("summary", "issues", "refinement"), "visual check output")
    nonempty_text(payload["summary"], "visual check summary")
    nonempty_text(payload["refinement"], "visual refinement")
    if not isinstance(payload["issues"], list):
        raise ValueError(  # noqa: TRY004 - Worker catches ValueError for invalid drafts.
            "Visual check issues must be a list.")
    for issue in payload["issues"]:
        nonempty_text(issue, "visual check issue")


def resumed_dependency(root, job, relative, payload):
    if payload is None:
        return False
    if job["kind"] == "observations":
        for observation in payload["observations"]:
            scope = observation_scope(job["batch"], observation["source_sha256"])
            if relative != (Path("work/v2") / scope[0] / "current.json").as_posix():
                continue
            history, pending = pending_records(root, scope)
            latest = pending or (history[-1] if history else None)
            return bool(latest and latest["payload"]["observation"] == observation and latest["payload"]["image"]["sha256"] == observation["source_sha256"])
    if job["kind"] == "candidates":
        for candidate in payload["candidates"]:
            scope = candidate_scope(job["batch"], candidate["candidate_id"])
            if relative != (Path("work/v2") / scope[0] / "current.json").as_posix():
                continue
            history, pending = pending_records(root, scope)
            latest = pending or (history[-1] if history else None)
            expected = {**candidate, "proposal": artistic_proposal(candidate["proposal"])}
            return bool(latest and latest["payload"]["candidate"] == expected)
    if job["kind"] == "article":
        scope = edition_scope(job["spec"]["inputs"]["selection"])
        if relative == (Path("work/v2") / scope[0] / "current.json").as_posix():
            history, pending = pending_records(root, scope)
            latest = pending or (history[-1] if history else None)
            expected = digest_json({field: payload[field] for field in ("article", "metadata")})
            return bool(latest and latest["payload"]["draft_fingerprint"] == expected)
    return False


def validate_snapshot(root, job, resumed_payload=None):
    spec = job["spec"]
    marker = completion_state(root, spec["batch"])
    if not marker["input_current"] or marker["input_fingerprint"] != spec["inputs"]["batch_fingerprint"]:
        raise ApplyConflict("Stale batch input bytes; mark the new completed inventory and plan a new task.")
    config = configuration(root)
    if config_fingerprint(config) != spec["runtime_fingerprint"]:
        raise ApplyConflict("Runtime configuration changed; plan a new job for the current configuration.")
    if probe_fingerprint(root, config) != spec.get("runtime_probe_fingerprint"):
        raise ApplyConflict("Runtime capability evidence changed; plan a new job for the current probe.")
    for reference in spec["inputs"]["attachments"]:
        if file_fingerprint(root, reference["path"]) != reference["sha256"]:
            raise ApplyConflict("A selected image artifact changed; this result is stale.")
    for relative, expected in spec["inputs"]["dependencies"].items():
        if file_fingerprint(root, relative) != expected and not resumed_dependency(root, job, relative, resumed_payload):
            raise ApplyConflict("Selected dependency changed while the draft was queued: " + relative)
    resumed_outputs = output_targets(job, resumed_payload) if resumed_payload is not None else {}
    for relative, expected in spec["inputs"]["targets"].items():
        allowed = {expected}
        if relative in resumed_outputs:
            allowed.add(digest_bytes(resumed_outputs[relative]))
        if file_fingerprint(root, relative) not in allowed:
            raise ApplyConflict("Concurrent editable draft change preserved: " + relative)
    if spec["task"] == "candidates":
        from .automation_plan import approved_product_bindings
        from .review_context import review_context
        bindings = approved_product_bindings(review_context(root, spec["batch"]), spec["inputs"]["identities"])
        if bindings != spec["inputs"]["context"]["approved_product_bindings"]:
            raise ApplyConflict("Selected source/product approval bindings changed while the candidate was queued.")
    if spec["task"] == "article":
        from .automation_plan import editorial_destinations
        selection = spec["inputs"]["selection"]
        shared = current_shared(root, selection)
        if shared["version"] != spec["inputs"]["shared_version"] or shared["payload"] != shared_inputs(root, selection):
            raise ApplyConflict("Selected editorial authority changed; the queued article is stale.")
        if editorial_destinations(root, selection) != spec["inputs"]["destinations"]:
            raise ApplyConflict("Selected language destinations changed; the queued article is stale.")


def output_targets(job, payload):
    spec = job["spec"]
    if spec["task"] == "article":
        return {relative: (payload["article"].encode("utf-8") if relative.endswith("article.md") else json_bytes(payload["metadata"]))
                for relative in spec["inputs"]["targets"]}
    if spec["task"] == "candidates":
        return {next(iter(spec["inputs"]["targets"])): json_bytes(payload)}
    return {f"work/v2/{spec['batch']}/automation-drafts/{job['job_id']}.json": json_bytes(payload)}


def replace_draft(root, relative, content):
    path = rooted_path(root, relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".automation-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def validate_output_targets(root, targets, outputs):
    for relative, content in outputs.items():
        if file_fingerprint(root, relative) not in (targets.get(relative), digest_bytes(content)):
            raise ApplyConflict("Concurrent editable draft change preserved: " + relative)


def check_article_worker_lease(root, folder, paths):
    from .draft_leases import get_draft_lease
    subjects = (folder.relative_to(output_path(root, ".")).as_posix(), relative_path(root, folder), *paths)
    for subject in subjects:
        lease = get_draft_lease(root, subject)
        if lease and not lease["is_stale"]:
            raise ApplyConflict("Article draft is actively leased by an editor; retained worker output was not published: " + subject)


def write_article_outputs(root, job, outputs):
    from .safe_io import atomic_write_draft_pair, commit_prepared_metadata, recover_coherent_draft_state
    folder = output_path(root, draft_folder(job["spec"]["inputs"]["selection"]))
    article, metadata = (relative_path(root, folder / name) for name in ("article.md", "metadata.json"))
    targets = job["spec"]["inputs"]["targets"]
    if set(outputs) != {article, metadata} or set(targets) != set(outputs):
        raise ApplyConflict("Worker article targets differ from the exact queued language draft.")
    with mutation_lock(root):
        check_article_worker_lease(root, folder, outputs)
        validate_output_targets(root, targets, outputs)
        if not (folder / "article.md").exists() and (folder / "metadata.json").is_file() and not (folder / ".commit.json").exists():
            if not (folder / ".commit.staging").exists():
                commit_prepared_metadata(folder, targets[metadata])
        current = recover_coherent_draft_state(folder)
        validate_output_targets(root, targets, outputs)
        if all(file_fingerprint(root, relative) == digest_bytes(content) for relative, content in outputs.items()):
            return
        atomic_write_draft_pair(folder, outputs[article].decode("utf-8"),
                                decoded_document(outputs[metadata], metadata), current[2])


def write_outputs(root, job, outputs):
    if job["spec"]["task"] == "article":
        write_article_outputs(root, job, outputs)
        return
    targets = job["spec"]["inputs"]["targets"]
    validate_output_targets(root, targets, outputs)
    for relative, content in outputs.items():
        current = file_fingerprint(root, relative)
        if current == digest_bytes(content):
            continue
        if current != targets.get(relative):
            raise ApplyConflict("Concurrent editor change preserved before write: " + relative)
        replace_draft(root, relative, content)


def submit_output(root, job, outputs):
    spec = job["spec"]
    if spec["task"] == "observations":
        return submit_observations(root, spec["batch"], next(iter(outputs)))
    if spec["task"] == "candidates":
        return submit_candidates(root, spec["batch"], next(iter(outputs)))
    if spec["task"] == "article":
        submitted = submit_edition(root, spec["inputs"]["selection"])
        review = review_edition(root, spec["inputs"]["selection"])
        return {"submitted": submitted, "review_hash": review["review_hash"], "issues": review["issues"]}
    return {"draft_path": next(iter(outputs)), "issues": ["Review the model's visual check and proposed refinements explicitly; this is not owner approval."]}


def record_concept(root, job, payload):
    relative = "work/TOPICS.md"
    path = rooted_path(root, relative)
    original = path.read_bytes() if path.exists() else b""
    marker = "<!-- framzia-automation:" + job["job_id"] + " -->"
    if marker.encode("utf-8") in original:
        return
    section = ("\n\n" + marker + "\n" + "### " + job["spec"]["inputs"]["selection"]["language"] + " · " + job["job_id"][:12]
               + "\n\n" + payload["concept"] + "\n\nResearch evidence: " + "; ".join(payload["research_sources"]) + "\n")
    if file_fingerprint(root, relative) != (digest_bytes(original) if path.exists() else None):
        raise ApplyConflict("Concurrent TOPICS.md edit preserved; retry this unchanged result.")
    replace_draft(root, relative, original + section.encode("utf-8"))


def preserve_conflict_record(root, job, draft, conflict_message):
    try:
        conflict_data = {
            "schema_version": 2,
            "kind": "apply-conflict-summary",
            "job_id": job["job_id"],
            "task": job["spec"]["task"],
            "batch": job["spec"]["batch"],
            "reason": str(conflict_message),
            "incoming_draft_fingerprint": digest_json(draft),
            "retained_draft": draft,
            "remedy": "Review editor changes against this preserved draft; re-apply when reconciled without spending another model call.",
        }
        update_document(root, Path("automation/jobs") / job["job_id"] / "apply-conflict.json", conflict_data)
    except Exception:
        pass


def apply_result(root, job, draft):
    try:
        return _apply_result_inner(root, job, draft)
    except ApplyConflict as conflict:
        preserve_conflict_record(root, job, draft, str(conflict))
        raise


def _apply_result_inner(root, job, draft):
    payload = validate_result(job, draft)
    from .automation_store import check_storage
    check_storage(root, configuration(root)["limits"], len(json_bytes(draft)) * 8 + 8192)
    intent_folder = Path("automation/jobs") / job["job_id"]
    intent = {"job_id": job["job_id"], "result_fingerprint": digest_json(draft)}
    intent_path = automation_path(root, Path("jobs") / job["job_id"] / "apply-intent.json")
    resuming = intent_path.exists()
    if resuming and read_document(intent_path) != intent:
        raise ApplyConflict("An interrupted apply belongs to a different runtime result.")
    receipt_path = automation_path(root, Path("jobs") / job["job_id"] / "applied.json")
    if receipt_path.exists():
        receipt = read_document(receipt_path)
        if receipt["result_fingerprint"] != digest_json(draft):
            raise ApplyConflict("A different result was already applied for this job.")
        validate_snapshot(root, job, payload)
        for relative, expected in receipt["outputs"].items():
            if file_fingerprint(root, relative) != expected:
                raise ApplyConflict("Applied editable output changed; keep the newer editor version.")
        return receipt
    outputs = output_targets(job, payload)
    with mutation_lock(root):
        validate_snapshot(root, job, payload if resuming else None)
        immutable_bytes(root, intent_folder / "apply-intent.json", json_bytes(intent))
        if job["kind"] == "article":
            record_concept(root, job, payload)
        write_outputs(root, job, outputs)
        summary = submit_output(root, job, outputs)
    receipt = {"job_id": job["job_id"], "result_fingerprint": digest_json(draft), "summary": summary,
               "outputs": {path: digest_bytes(content) for path, content in outputs.items()}, "new_approvals": 0}
    immutable_bytes(root, Path("automation/jobs") / job["job_id"] / "applied.json", json_bytes(receipt))
    if job["spec"]["task"] == "article":
        update_document(root, Path("automation/jobs") / job["job_id"] / "editorial-concept.json",
                        {"concept": payload["concept"], "research_sources": payload["research_sources"], "selection": job["spec"]["inputs"]["selection"]})
    return receipt
