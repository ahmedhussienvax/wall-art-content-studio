"""Finite foreground execution, durable attempts, explicit recovery and probing."""
import os
import secrets
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ..storage import digest_bytes, digest_json, timestamp
from .automation_apply import (
    ApplyConflict,
    apply_result,
    validate_result,
    validate_snapshot,
)
from .automation_config import (
    admission_issues,
    config_fingerprint,
    configuration,
    executable_fingerprint,
    runtime_status,
    verified_probe,
)
from .automation_plan import job_summary, plan
from .automation_runtime import RuntimeFailure, execute_runtime
from .automation_store import (
    AutomationBusy,
    automation_path,
    check_storage,
    exclusive_lock,
    job_record,
    jobs,
    queue_mutation_lock,
    transition,
)
from .store import (
    immutable_bytes,
    json_bytes,
    read_document,
    relative_path,
    update_document,
)
from .validation import object_fields


def paused(root):
    path = automation_path(root, "control.json")
    return path.exists() and read_document(path).get("paused", False)


def control_queue(root, action):
    if action not in ("pause", "resume"):
        raise ValueError("Choose pause or resume for the worker queue.")
    with queue_mutation_lock(root):
        update_document(root, Path("automation/control.json"), {"paused": action == "pause", "updated_at": timestamp()})
    return {"paused": action == "pause"}


def select_job(root):
    available = [job for job in jobs(root) if job["state"] == "queued"]
    return min(available, key=lambda job: (job["created_at"], job["job_id"])) if available else None


def update_running(root, job_id, child_pid):
    try:
        return poll_running_control(root, job_id, child_pid)
    except AutomationBusy:
        return None


def poll_running_control(root, job_id, child_pid):
    with exclusive_lock(root, "queue"):
        job = job_record(root, job_id)
        if job["lease"]["child_pid"] != child_pid:
            transition(root, job, "running", {"lease": {**job["lease"], "child_pid": child_pid}})
        if job["cancel_requested"]:
            return "cancelled"
        if job["pause_requested"] or paused(root):
            return "paused"
    return None


def start_attempt(root, job, config):
    if len(job["attempts"]) >= config["limits"]["max_attempts"]:
        return transition(root, job, "failed", {"message": "Maximum attempts reached; retain the failure evidence and correct inputs before new work."})
    attempt = {"number": len(job["attempts"]) + 1, "started_at": timestamp(), "finished_at": None,
               "status": "running", "usage": None, "message": None}
    return transition(root, job, "running", {"attempts": job["attempts"] + [attempt],
                      "lease": {"worker_pid": os.getpid(), "child_pid": None, "claimed_at": timestamp()},
                      "message": "Draft runtime attempt started.", "next_attempt_at": None})


def finish_attempt(root, job_id, outcome):
    with queue_mutation_lock(root):
        job = job_record(root, job_id)
        attempts = job["attempts"]
        attempts[-1].update(finished_at=timestamp(), status=outcome["state"], usage=outcome.get("usage"), message=outcome["message"])
        return transition(root, job, outcome["state"], {"attempts": attempts, "lease": None,
                          "message": outcome["message"], "result": outcome.get("result"),
                          "next_attempt_at": outcome.get("next_attempt_at")})


def failure_outcome(error, job, config):
    category = error.category if isinstance(error, RuntimeFailure) else "conflict" if isinstance(error, ApplyConflict) else "retryable" if isinstance(error, OSError) else "validation"
    states = {"input": "needs-input", "conflict": "needs-input", "paused": "paused", "cancelled": "cancelled"}
    state = states.get(category, "failed")
    if category == "retryable" and len(job["attempts"]) < config["limits"]["max_attempts"]:
        state = "retryable-failure"
    delay = config["limits"]["retry_backoff_seconds"] * (2 ** max(0, len(job["attempts"]) - 1))
    return {"state": state, "message": str(error), "usage": error.usage if isinstance(error, RuntimeFailure) else None,
            "next_attempt_at": time.time() + delay if state == "retryable-failure" else None}


def retained_result(root, job):
    path = automation_path(root, Path("jobs") / job["job_id"] / "result.json")
    return read_document(path) if path.exists() else None


def apply_retained(root, job, retained):
    verified_probe(root, configuration(root))
    receipt = apply_result(root, job, retained["draft"])
    state = "completed" if job["kind"] == "observations" else "needs-review"
    return {"state": state, "message": "Validated draft imported; owner review remains explicit." if state == "needs-review" else "Direct-image observations submitted.",
            "usage": retained["usage"], "result": receipt}


def execute_job(root, job, config):
    generated = None
    try:
        validate_snapshot(root, job)
        check_storage(root, config["limits"], config["limits"]["max_input_bytes"] + config["limits"]["max_output_bytes"] * 3)
        attempt_folder = automation_path(root, Path("jobs") / job["job_id"] / "attempts" / f"{len(job['attempts']):04d}" / "runtime")
        generated = execute_runtime(root, job, {"config": config, "folder": attempt_folder,
                    "control": lambda child_pid: update_running(root, job["job_id"], child_pid)})
        validate_result(job, generated["draft"])
        immutable_bytes(root, Path("automation/jobs") / job["job_id"] / "result.json", json_bytes(generated))
        return apply_retained(root, job, generated)
    except (OSError, ValueError) as error:
        outcome = failure_outcome(error, job, config)
        if generated:
            outcome["usage"] = generated["usage"]
        return outcome
    except KeyboardInterrupt:
        return {"state": "paused", "message": "Foreground worker interrupted; child process cleanup completed."}


def run_once(root):
    root = Path(root).resolve()
    completed = []
    with exclusive_lock(root, "worker"):
        call_limit = configuration(root)["limits"]["max_calls_per_run"]
        for call_number in range(call_limit):
            if paused(root):
                break
            with exclusive_lock(root, "queue"):
                config = configuration(root)
                if call_number >= config["limits"]["max_calls_per_run"]:
                    break
                job = select_job(root)
                if job is None:
                    break
                readiness = runtime_status(root)
                retained = retained_result(root, job)
                if readiness["issues"] and retained is None:
                    job = transition(root, job, "needs-input", {"message": " ".join(readiness["issues"])})
                    completed.append(job_summary(job))
                    break
                if retained is not None:
                    job = transition(root, job, "running", {"lease": {"worker_pid": os.getpid(), "child_pid": None}})
                else:
                    job = start_attempt(root, job, config)
            if job["state"] == "failed":
                completed.append(job_summary(job))
                continue
            if retained is not None:
                try:
                    outcome = apply_retained(root, job, retained)
                except (OSError, ValueError) as error:
                    outcome = failure_outcome(error, job, config)
            else:
                outcome = execute_job(root, job, config)
            finished = finish_attempt(root, job["job_id"], outcome)
            completed.append(job_summary(finished))
    return {"jobs": completed, "paused": paused(root), "production_ready": False}


def watch(root, request):
    if request.ticks < 1 or request.ticks > 10000 or not 1 <= request.interval <= 60:
        raise ValueError("Foreground watch requires 1–10000 ticks and a 1–60 second interval.")
    summaries = []
    try:
        for _ in range(request.ticks):
            if request.batch:
                plan(root, request.batch)
            summaries.append(run_once(root))
            if len(summaries) == request.ticks:
                break
            time.sleep(request.interval)
    except KeyboardInterrupt:
        return {"stopped": True, "ticks": len(summaries), "production_ready": False}
    return {"stopped": True, "ticks": len(summaries), "last_run": summaries[-1] if summaries else None, "production_ready": False}


def create_probe(root, config):
    folder = automation_path(root, Path("probes") / secrets.token_hex(12))
    folder.mkdir(parents=True)
    code = secrets.token_hex(4).upper()
    picture = Image.new("RGB", (640, 360), "white")
    draw = ImageDraw.Draw(picture)
    draw.text((48, 38), code, fill="black", font=ImageFont.load_default(size=60))
    draw.rectangle((55, 160, 190, 295), fill="red")
    draw.ellipse((350, 160, 490, 300), fill="blue")
    image_path = folder / "challenge.png"
    picture.save(image_path)
    attachment = {"path": relative_path(root, image_path), "sha256": digest_bytes(image_path.read_bytes()), "media_type": "image/png"}
    inputs = {"attachments": [attachment], "context": {"instruction": "Read the printed code. Describe the shapes and colors."}}
    spec = {"task": "probe", "batch": "capability-probe", "inputs": inputs, "input_fingerprint": digest_json(inputs)}
    return {"job_id": digest_json(spec), "spec": spec}, folder, code


def probe_runtime(root):
    from .automation_config import restore_context
    root = Path(root).resolve()
    with exclusive_lock(root, "worker"):
        config = configuration(root)
        issues = admission_issues(root, config)
        if issues:
            raise ValueError(" ".join(issues))
        check_storage(root, config["limits"], config["limits"]["max_output_bytes"] * 3)
        job, folder, code = create_probe(root, config)
        path = automation_path(root, "probe-attempts.json")
        attempts = read_document(path)["attempts"] if path.exists() else []
        attempts.append({"started_at": timestamp(), "usage": None, "status": "running"})
        update_document(root, Path("automation/probe-attempts.json"), {"attempts": attempts})
        report = {"passed": False, "config_fingerprint": config_fingerprint(config), "checked_at": timestamp(),
                  "image_sha256": job["spec"]["inputs"]["attachments"][0]["sha256"], "message": None,
                  "executable": executable_fingerprint(config)}
        restored = restore_context(root)
        if restored:
            report["restore_context"] = restored
        generated = None
        try:
            generated = execute_runtime(root, job, {"config": config, "folder": folder / "runtime", "control": lambda child_pid: None})
            draft = generated["draft"]
            object_fields(draft, ("schema_version", "kind", "job_id", "input_fingerprint", "task", "payload"), "probe draft")
            object_fields(draft["payload"], ("code", "shapes"), "probe payload")
            if (type(draft["schema_version"]) is not int or draft["schema_version"] != 2 or draft["kind"] != "automation-draft"
                    or draft["job_id"] != job["job_id"] or draft["input_fingerprint"] != job["spec"]["input_fingerprint"]
                    or draft["task"] != "probe" or draft["payload"]["code"] != code
                    or not isinstance(draft["payload"]["shapes"], str) or not draft["payload"]["shapes"].strip()):
                raise ValueError("Image-capability probe did not read the exact image-only challenge.")
            if configuration(root) != config or executable_fingerprint(config) != report["executable"] or restore_context(root) != restored:
                raise ValueError("Runtime configuration or native executable changed during the probe; repeat it for the current runtime.")
            report.update(passed=True, message="Runtime read the generated image-only challenge; actual task results still require validation and review.")
            attempts[-1].update(usage=generated["usage"], status="passed")
        except (OSError, ValueError) as error:
            report["message"] = str(error)
            attempts[-1]["status"] = "failed"
            attempts[-1]["usage"] = generated["usage"] if generated else error.usage if isinstance(error, RuntimeFailure) else None
        except KeyboardInterrupt:
            report["message"] = "Probe interrupted; capability remains unverified."
            attempts[-1]["status"] = "interrupted"
        attempts[-1]["finished_at"] = timestamp()
        update_document(root, Path("automation/probe-attempts.json"), {"attempts": attempts})
        immutable_bytes(root, Path("automation/probes") / folder.name / "report.json", json_bytes(report))
        immutable_bytes(root, Path("automation/probe-records") / (digest_json(report) + ".json"), json_bytes(report))
        update_document(root, Path("automation/probe.json"), report)
        return report
