"""Portable, journaled automation state and exclusive local worker claims."""
import os
import time
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from pathlib import Path

from ..storage import digest_bytes, digest_json, identifier, timestamp
from .artistic_store import (
    committed_records,
    pending_records,
    publish_head,
    publish_version,
)
from .registry import batch_folder
from .store import (
    immutable_bytes,
    json_bytes,
    output_path,
    read_document,
    rooted_path,
    update_document,
)
from .validation import content_hash

TERMINAL = {"completed", "failed", "cancelled"}
TRANSITIONS = {
    "queued": {"running", "paused", "cancelled", "needs-input", "failed"},
    "running": {"completed", "needs-review", "needs-input", "retryable-failure", "failed", "paused", "cancelled"},
    "needs-input": {"queued", "cancelled", "failed"},
    "needs-review": {"completed", "cancelled", "failed"},
    "paused": {"queued", "cancelled", "failed"},
    "retryable-failure": {"queued", "paused", "cancelled", "failed"},
    "failed": set(), "cancelled": set(), "completed": set()}


class AutomationBusy(ValueError):
    """Another process currently holds an automation advisory lock."""


def automation_path(root, relative):
    return output_path(root, Path("automation") / relative)


@contextmanager
def exclusive_lock(root, name):
    path = automation_path(root, name + ".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_nlink > 1:
        raise ValueError("Automation locks cannot be hard links.")
    max_attempts = 25 if name == "queue" else 1
    for attempt in range(max_attempts):
        stream = path.open("a+b")
        try:
            stream.seek(0)
            if os.name == "nt":
                import msvcrt
                if path.stat().st_size == 0:
                    stream.write(b"0")
                    stream.flush()
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError as error:
            stream.close()
            if attempt < max_attempts - 1:
                time.sleep(0.04)
                continue
            raise AutomationBusy("Automation is busy; another worker or state mutation holds the lock.") from error
    try:
        yield
    finally:
        stream.close()


@contextmanager
def queue_mutation_lock(root):
    with ExitStack() as locks:
        for attempt in range(21):
            try:
                locks.enter_context(exclusive_lock(root, "queue"))
                break
            except AutomationBusy:
                if attempt == 20:
                    raise
                time.sleep(0.025)
        yield


def job_scope(job_id):
    return Path("automation/jobs") / content_hash(job_id, "job ID") / "events", "automation-job-event"


def job_specification(root, job_id):
    spec_path = automation_path(root, Path("jobs") / content_hash(job_id, "job ID") / "spec.json")
    spec = read_document(spec_path)
    if digest_json(spec) != job_id:
        raise ValueError("Automation job specification integrity failure.")
    return spec


def job_record(root, job_id):
    spec = job_specification(root, job_id)
    history = committed_records(root, job_scope(job_id))
    if not history:
        raise ValueError("Automation job has no committed creation event; use explicit recovery.")
    state = history[-1]["payload"]
    if state["job_id"] != job_id or state["state"] not in TRANSITIONS:
        raise ValueError("Automation job state identity is invalid.")
    return {**state, "spec": spec, "event_version": history[-1]["version"]}


def jobs(root):
    folder = automation_path(root, "jobs")
    return [job_record(root, path.name) for path in sorted(folder.iterdir()) if path.is_dir()] if folder.exists() else []


def save_job(root, state):
    fingerprint = digest_json(state)
    return publish_version(root, job_scope(state["job_id"]), {
        "content_fingerprint": fingerprint, "request_fingerprint": fingerprint, "payload": state})[0]


def transition(root, job, state, changes=None):
    if state != job["state"] and state not in TRANSITIONS[job["state"]]:
        raise ValueError(f"Cannot change job from {job['state']} to {state}.")
    updated = {key: deepcopy(entry) for key, entry in job.items() if key not in ("spec", "event_version")}
    updated.update(changes or {})
    updated.update(state=state, updated_at=timestamp())
    save_job(root, updated)
    return job_record(root, job["job_id"])


def initial_job_state(job_id, spec):
    return {"job_id": job_id, "kind": spec["task"], "batch": spec["batch"], "state": "queued",
            "attempts": [], "created_at": timestamp(), "updated_at": timestamp(),
            "message": "Waiting for an available worker.", "next_attempt_at": None, "lease": None,
            "cancel_requested": False, "pause_requested": False, "result": None}


def enqueue(root, spec, limits):
    job_id = digest_json(spec)
    with exclusive_lock(root, "queue"):
        path = automation_path(root, Path("jobs") / job_id / "spec.json")
        if path.exists():
            return job_record(root, job_id)
        active = [job for job in jobs(root) if job["state"] not in TERMINAL]
        if len(active) >= limits["max_queued_jobs"]:
            raise ValueError("Queue allowance reached; finish or cancel existing jobs.")
        check_storage(root, limits, len(json_bytes(spec)) * 3)
        immutable_bytes(root, Path("automation/jobs") / job_id / "spec.json", json_bytes(spec))
        save_job(root, initial_job_state(job_id, spec))
        return job_record(root, job_id)


def storage_bytes(root):
    folder = automation_path(root, ".")
    total = 0
    if folder.exists():
        for path in folder.rglob("*"):
            safe = rooted_path(root, path.relative_to(root))
            if safe.is_file():
                if safe.stat().st_nlink > 1:
                    raise ValueError("Automation records cannot use hard links.")
                total += safe.stat().st_size
    return total


def check_storage(root, limits, extra=0):
    if storage_bytes(root) + extra > limits["max_storage_bytes"]:
        raise ValueError("Stored automation work allowance reached; archive reviewed work before continuing.")


def file_fingerprint(root, relative):
    path = rooted_path(root, relative)
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_nlink > 1:
        raise ValueError("Editable automation inputs must be ordinary files without links.")
    return digest_bytes(path.read_bytes())


def completion_state(root, batch):
    path = automation_path(root, Path("batches") / identifier(batch) / "complete.json")
    marker = read_document(path) if path.exists() else None
    if marker:
        retained = automation_path(root, Path("batches") / batch / "markers" / (digest_json(marker) + ".json"))
        if not retained.exists() or read_document(retained) != marker or marker.get("batch") != batch:
            raise ValueError("Completion marker does not match its immutable intake evidence.")
    signatures = batch_inventory(root, batch)
    return {"batch": batch, "marked_complete": marker is not None,
            "input_current": bool(marker and marker["input_signatures"] == signatures),
            "input_fingerprint": digest_json(signatures), "marker": marker}


def mark_complete(root, batch):
    with exclusive_lock(root, "queue"):
        signatures = batch_inventory(root, batch)
        if not signatures:
            raise ValueError("Cannot mark an empty batch complete.")
        if signatures != batch_inventory(root, batch):
            raise ValueError("Batch files changed while marking completion; finish copying first.")
        marker = {"schema_version": 2, "kind": "batch-completion", "batch": identifier(batch),
                  "input_signatures": signatures, "input_fingerprint": digest_json(signatures), "recorded_at": timestamp()}
        previous = completion_state(root, batch)
        if previous["input_current"]:
            return previous
        immutable_bytes(root, Path("automation/batches") / batch / "markers" / (digest_json(marker) + ".json"), json_bytes(marker))
        update_document(root, Path("automation/batches") / batch / "complete.json", marker)
        return completion_state(root, batch)


def batch_inventory(root, batch):
    folder = batch_folder(root, batch)
    signatures = {}
    for path in sorted(folder.rglob("*")):
        safe = rooted_path(root, path.relative_to(root))
        name = safe.relative_to(folder).as_posix()
        if safe.is_dir():
            signatures[name + "/"] = "directory"
        elif safe.is_file():
            if safe.stat().st_nlink > 1:
                raise ValueError("Completed intake cannot use linked files.")
            signatures[name] = digest_bytes(safe.read_bytes())
        else:
            raise ValueError("Completed intake requires ordinary local files.")
    return signatures


def process_exists(pid):
    if not pid:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return ctypes.get_last_error() == 5
        try:
            exit_code = wintypes.DWORD()
            return not kernel.GetExitCodeProcess(handle, ctypes.byref(exit_code)) or exit_code.value == 259
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def control_job(root, job_id, action):
    if action == "recover":
        with exclusive_lock(root, "worker"):
            return recover_job(root, job_id)
    with queue_mutation_lock(root):
        job = job_record(root, job_id)
        if job["state"] == "running" and action in ("pause", "cancel"):
            return transition(root, job, "running", {action + "_requested": True, "message": action.title() + " requested; waiting for child cleanup."})
        target = {"pause": "paused", "resume": "queued", "retry": "queued", "cancel": "cancelled"}.get(action)
        allowed = {"resume": {"paused", "needs-input"}, "retry": {"retryable-failure"}}
        if target is None or action in allowed and job["state"] not in allowed[action]:
            raise ValueError("That action is unavailable for the current job state.")
        if action == "retry" and (job["next_attempt_at"] or 0) > time.time():
            raise ValueError("Retry backoff has not elapsed; keep the job visible and retry later.")
        return transition(root, job, target, {"message": action.title() + " recorded.", "cancel_requested": False, "pause_requested": False})


def stopped_job_records(records):
    for record in records:
        lease = record["payload"].get("lease") or {}
        if any(process_exists(lease.get(field)) for field in ("worker_pid", "child_pid")):
            raise ValueError("The recorded worker or child may still be running; recovery cannot steal its lease.")


def recover_mutation_lock(root, records):
    owners = {(record["payload"].get("lease") or {}).get("worker_pid") for record in records} - {None}
    path = output_path(root, ".lock")
    if not owners or not path.exists():
        return
    observed = path.stat()
    if not path.is_file() or observed.st_nlink != 1 or not 0 < observed.st_size <= 20:
        raise ValueError("V2 mutation lock is not an ordinary bounded file without links; recovery left it untouched.")
    with path.open("rb") as lock_stream:
        content = lock_stream.read(21)
    if len(content) > 20 or not content.isdigit() or int(content) not in owners or process_exists(int(content)):
        raise ValueError("V2 mutation lock has another, live or ambiguous owner; recovery left it untouched.")
    with path.open("rb") as lock_stream:
        unchanged = lock_stream.read(21) == content
    current = path.stat()
    attributes = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_nlink")
    if any(getattr(current, field) != getattr(observed, field) for field in attributes) or not unchanged:
        raise ValueError("V2 mutation lock changed during recovery; it was left untouched.")
    path.unlink()


def recover_publication(root, job_id):
    spec = job_specification(root, job_id)
    history, pending = pending_records(root, job_scope(job_id))
    relevant = history[-1:] + ([pending] if pending else [])
    stopped_job_records(relevant)
    recover_mutation_lock(root, relevant)
    if pending:
        state = pending["payload"]
        if state.get("job_id") != job_id or state.get("state") not in TRANSITIONS:
            raise ValueError("Interrupted automation event has an invalid identity or state.")
        publish_head(root, job_scope(job_id), pending)
        return True
    if not history:
        save_job(root, initial_job_state(job_id, spec))
        return True
    return False


def recover_job(root, job_id):
    with exclusive_lock(root, "queue"):
        published = recover_publication(root, job_id)
        job = job_record(root, job_id)
        if job["state"] != "running":
            if published:
                return job
            raise ValueError("Only an interrupted running job or incomplete journal publication needs recovery.")
        attempts = job["attempts"]
        if attempts and attempts[-1]["status"] == "running":
            attempts[-1].update(status="interrupted", finished_at=timestamp(), message="Worker stopped before finishing this attempt; usage may be unavailable.")
        return transition(root, job, "retryable-failure", {"lease": None, "attempts": attempts,
                          "message": "Interrupted attempt retained; retry resumes an intact result or makes a bounded new attempt.", "next_attempt_at": time.time()})


def export_queue_diagnostics(root):
    from .automation_config import configuration, usage_totals
    config = configuration(root)
    redacted_config = {
        "model": config.get("model"),
        "usage_policy": config.get("usage_policy"),
        "max_reported_cost_usd": config.get("max_reported_cost_usd"),
        "limits": config.get("limits"),
        "enabled": config.get("enabled"),
    }
    all_jobs = jobs(root)
    job_counts = {}
    for j in all_jobs:
        st = j.get("state", "unknown")
        job_counts[st] = job_counts.get(st, 0) + 1

    usage = usage_totals(root)
    return {
        "schema_version": 2,
        "kind": "queue-diagnostics-export",
        "total_jobs": len(all_jobs),
        "job_counts_by_state": job_counts,
        "storage_bytes_used": storage_bytes(root),
        "usage": usage,
        "runtime_config": redacted_config,
    }
