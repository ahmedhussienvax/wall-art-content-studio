"""Repeatable local implementation baseline, protected data preservation, and test runner."""
import datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import subprocess
import sys
import time

from ..storage import digest_bytes, digest_json
from .safe_io import atomic_write_text, safe_report_destination
from .transfer_store import direct, file_record, relative_name
from .store import json_bytes

DEFAULT_REPORT_DIR = ".tmp/baseline"
CHUNK = 1024 * 1024

# Lock and transient markers to exclude from work/ during protected inventory scan
WORK_EXCLUSIONS = {
    ".workflow.lock",
    ".lock",
    "work/v2/.lock",
    "work/v2/automation/worker.lock",
    "work/v2/automation/queue.lock",
}

# Historical receipts and records under docs/v2 that must remain byte-identical
HISTORICAL_DOC_PREFIXES = (
    "INSTALLATION-",
    "STAGE",
    "VERIFICATION-",
    "MILESTONE",
    "ADR-",
    "USAGE",
)


def environment_info():
    pillow_version = None
    try:
        import PIL
        pillow_version = getattr(PIL, "__version__", None)
    except ImportError:
        pass

    git_info = {"commit": None, "branch": None}
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], stderr=subprocess.DEVNULL, text=True
        ).strip()
        branch = subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], stderr=subprocess.DEVNULL, text=True
        ).strip()
        git_info = {"commit": commit, "branch": branch}
    except Exception:
        pass

    return {
        "python_version": sys.version,
        "python_executable": sys.executable,
        "platform": platform.platform(),
        "pillow_version": pillow_version,
        "git": git_info,
    }


def scan_file_record(path, remaining=1024**4):
    """Wrap file_record with direct path check and clear concurrency error."""
    path = direct(path)
    try:
        return file_record(path, remaining)
    except ValueError as error:
        raise ValueError(f"Concurrent modification or file read failure at {path}: {error}") from error


def code_inventory(root):
    root = direct(root)
    files = {}
    names = set()

    for folder_name in ("framzia", "tests"):
        folder = root / folder_name
        if not folder.is_dir():
            continue
        for current_dir, _, filenames in os.walk(folder):
            if any(part in (".git", "__pycache__", ".venv", "node_modules") for part in Path(current_dir).parts):
                continue
            for filename in filenames:
                if filename.endswith((".pyc", ".pyo")):
                    continue
                path = direct(Path(current_dir) / filename)
                rel = relative_name(path.relative_to(root).as_posix())
                if rel.casefold() in names:
                    raise ValueError(f"Case collision in code files: {rel}")
                names.add(rel.casefold())
                files[rel] = scan_file_record(path)

    for single in ("workflow.py", "workflow_config.json", "requirements.txt", "requirements-dev.txt"):
        path = root / single
        if path.is_file():
            path = direct(path)
            rel = relative_name(single)
            names.add(rel.casefold())
            files[rel] = scan_file_record(path)

    sorted_files = dict(sorted(files.items()))
    total_bytes = sum(entry["size"] for entry in sorted_files.values())
    fingerprint = digest_json({"files": sorted_files})
    return {
        "file_count": len(sorted_files),
        "total_bytes": total_bytes,
        "fingerprint": fingerprint,
        "files": sorted_files,
    }


def protected_data_inventory(root):
    root = direct(root)
    files = {}
    names = set()

    # 1. inbox/
    inbox_dir = root / "inbox"
    if inbox_dir.is_dir():
        for current_dir, _, filenames in os.walk(inbox_dir):
            if any(part in (".git", "__pycache__", ".venv") for part in Path(current_dir).parts):
                continue
            for filename in filenames:
                path = direct(Path(current_dir) / filename)
                rel = relative_name(path.relative_to(root).as_posix())
                if rel.casefold() in names:
                    raise ValueError(f"Case collision in protected inbox: {rel}")
                names.add(rel.casefold())
                files[rel] = scan_file_record(path)

    # 2. work/
    work_dir = root / "work"
    if work_dir.is_dir():
        for current_dir, _, filenames in os.walk(work_dir):
            if any(part in (".git", "__pycache__", ".venv") for part in Path(current_dir).parts):
                continue
            for filename in filenames:
                if filename.endswith(".lock") or filename.startswith("."):
                    continue
                path = direct(Path(current_dir) / filename)
                rel = relative_name(path.relative_to(root).as_posix())
                if rel in WORK_EXCLUSIONS:
                    continue
                if rel.casefold() in names:
                    raise ValueError(f"Case collision in protected work: {rel}")
                names.add(rel.casefold())
                files[rel] = scan_file_record(path)

    # 3. exports/
    exports_dir = root / "exports"
    if exports_dir.is_dir():
        for current_dir, _, filenames in os.walk(exports_dir):
            if any(part in (".git", "__pycache__", ".venv") for part in Path(current_dir).parts):
                continue
            for filename in filenames:
                path = direct(Path(current_dir) / filename)
                rel = relative_name(path.relative_to(root).as_posix())
                if rel.casefold() in names:
                    raise ValueError(f"Case collision in protected exports: {rel}")
                names.add(rel.casefold())
                files[rel] = scan_file_record(path)

    # 4. Historical receipts in docs/v2/
    docs_v2_dir = root / "docs" / "v2"
    if docs_v2_dir.is_dir():
        for path in sorted(docs_v2_dir.iterdir()):
            if path.is_file() and any(path.name.startswith(p) for p in HISTORICAL_DOC_PREFIXES):
                path = direct(path)
                rel = relative_name(path.relative_to(root).as_posix())
                if rel.casefold() in names:
                    raise ValueError(f"Case collision in historical receipts: {rel}")
                names.add(rel.casefold())
                files[rel] = scan_file_record(path)

    sorted_files = dict(sorted(files.items()))
    total_bytes = sum(entry["size"] for entry in sorted_files.values())
    fingerprint = digest_json({"files": sorted_files})
    return {
        "file_count": len(sorted_files),
        "total_bytes": total_bytes,
        "fingerprint": fingerprint,
        "files": sorted_files,
    }


def record_baseline(root, output_path=None):
    root = direct(root)
    env = environment_info()
    code = code_inventory(root)
    protected = protected_data_inventory(root)

    record = {
        "schema_version": 2,
        "kind": "implementation-baseline",
        "recorded_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "environment": env,
        "code": code,
        "protected_data": protected,
    }

    if output_path is None:
        target = root / DEFAULT_REPORT_DIR / "baseline-record.json"
    else:
        target = Path(output_path)
        if not target.is_absolute():
            target = root / target

    target = safe_report_destination(root, target)
    atomic_write_text(target, json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    return record, str(target)


def compare_protected_data(root, baseline_record_or_path):
    root = direct(root)
    if isinstance(baseline_record_or_path, (str, Path)):
        path = Path(baseline_record_or_path)
        if not path.is_absolute():
            path = root / path
        baseline = json.loads(path.read_text(encoding="utf-8"))
    else:
        baseline = baseline_record_or_path

    expected_files = baseline["protected_data"]["files"]
    current_inventory = protected_data_inventory(root)
    current_files = current_inventory["files"]

    modified = []
    deleted = []
    added = []

    for path, expected_rec in expected_files.items():
        if path not in current_files:
            deleted.append(path)
        elif current_files[path]["sha256"] != expected_rec["sha256"] or current_files[path]["size"] != expected_rec["size"]:
            modified.append({
                "path": path,
                "expected": expected_rec,
                "current": current_files[path],
            })

    for path in current_files:
        if path not in expected_files:
            added.append(path)

    passed = (len(modified) == 0 and len(deleted) == 0 and len(added) == 0)
    return {
        "passed": passed,
        "baseline_fingerprint": baseline["protected_data"]["fingerprint"],
        "current_fingerprint": current_inventory["fingerprint"],
        "file_count": current_inventory["file_count"],
        "total_bytes": current_inventory["total_bytes"],
        "modified": modified,
        "deleted": deleted,
        "added": added,
    }


def run_tests(root, log_path=None, test_pattern="test*.py"):
    root = direct(root)
    if log_path is None:
        target_log = root / DEFAULT_REPORT_DIR / "test-suite-run.log"
    else:
        target_log = Path(log_path)
        if not target_log.is_absolute():
            target_log = root / target_log

    target_log = safe_report_destination(root, target_log)
    target_log.parent.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-u", "-m", "unittest", "discover", "-s", "tests", "-p", test_pattern, "-v"]

    start_time = time.monotonic()
    timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
    process = None

    try:
        with target_log.open("w", encoding="utf-8") as stream:
            process = subprocess.Popen(
                command, cwd=str(root), stdout=stream, stderr=subprocess.STDOUT
            )
            exit_code = process.wait()
            outcome = "passed" if exit_code == 0 else "failed"
    except KeyboardInterrupt:
        if process:
            process.kill()
            process.wait()
        exit_code = -1
        outcome = "interrupted"

    duration = time.monotonic() - start_time
    log_content = target_log.read_text(encoding="utf-8", errors="replace")

    passed_count = log_content.count(" ... ok")
    skipped_count = log_content.count(" ... skipped")
    failed_count = log_content.count(" ... FAIL") + log_content.count(" ... ERROR")

    return {
        "command": " ".join(command),
        "timestamp": timestamp,
        "duration_seconds": round(duration, 3),
        "exit_code": exit_code,
        "outcome": outcome,
        "log_path": str(target_log),
        "counts": {
            "passed": passed_count,
            "skipped": skipped_count,
            "failed": failed_count,
        },
    }
