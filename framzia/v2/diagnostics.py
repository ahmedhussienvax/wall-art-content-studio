"""Unified read-only setup and machine readiness diagnostic report."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import sys

from ..storage import digest_bytes
from .automation_config import (
    configuration,
    config_fingerprint,
    default_config,
    executable_fingerprint,
    native_executable,
    retained_probe,
    restore_boundary,
    restore_completed,
    runtime_status,
    usage_totals,
    validated_config,
)
from .automation_store import automation_path, completion_state, storage_bytes
from .registry import status as batch_status
from .store import output_path, read_document, rooted_path
from .transfer_store import direct, relative_name
from .runtime_backends import backend_settings, runtime_backend


KNOWN_NATIVE_LOCATIONS = [
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "OpenCode" / "opencode.exe",
    Path(os.environ.get("PROGRAMFILES", "")) / "OpenCode" / "opencode.exe",
    Path.home() / ".opencode" / "bin" / "opencode",
    Path("/usr/local/bin/opencode"),
    Path("/usr/bin/opencode"),
]


def check_interpreter():
    version_info = sys.version_info
    supported = version_info >= (3, 12)
    pillow_ver = None
    pillow_ok = False
    try:
        import PIL
        pillow_ver = getattr(PIL, "__version__", None)
        pillow_ok = True
    except ImportError:
        pass

    issues = []
    if not supported:
        issues.append(f"Python 3.12+ is required; current interpreter is {sys.version.split()[0]}.")
    if not pillow_ok:
        issues.append("Pillow is not installed; run pip install -r requirements.txt.")

    return {
        "ready": supported and pillow_ok,
        "python_version": sys.version.split()[0],
        "python_executable": sys.executable,
        "supported": supported,
        "pillow_installed": pillow_ok,
        "pillow_version": pillow_ver,
        "platform": platform.platform(),
        "issues": issues,
    }


def check_workspace_paths(root):
    root = direct(root)
    issues = []
    paths_checked = {}

    for sub in ("inbox", "work", "exports", ".tmp"):
        path = root / sub
        exists = path.exists()
        writable = False
        if exists:
            try:
                # Test writability by checking directory access
                writable = os.access(path, os.W_OK)
            except Exception:
                writable = False
        paths_checked[sub] = {"exists": exists, "writable": writable}
        if not exists and sub not in (".tmp", "exports"):
            issues.append(f"Directory {sub}/ is missing.")
        elif exists and not writable:
            issues.append(f"Directory {sub}/ is not writable.")

    lock_file = root / ".workflow.lock"
    v2_lock = root / "work" / "v2" / ".lock"
    locks_active = {
        "workflow_lock": lock_file.exists(),
        "v2_lock": v2_lock.exists(),
    }
    if lock_file.exists():
        issues.append("Active .workflow.lock detected. Verify no command is running before removing it.")

    return {
        "ready": len(issues) == 0,
        "root": str(root),
        "paths": paths_checked,
        "locks": locks_active,
        "issues": issues,
    }


def discover_executable_candidates(config=None):
    selected = config or {}
    settings = backend_settings(selected)
    candidates = []
    checked_paths = set()

    for name in settings["executables"]:
        which_path = shutil.which(name)
        if which_path:
            p = Path(which_path)
            if p not in checked_paths:
                checked_paths.add(p)
                candidates.append(p)

    locations = KNOWN_NATIVE_LOCATIONS if runtime_backend(selected) == "opencode" else (
        Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe",
        Path.home() / ".local" / "bin" / "agy", Path("/usr/local/bin/agy"), Path("/usr/bin/agy"))
    for loc in locations:
        if loc.is_file() and loc not in checked_paths:
            checked_paths.add(loc)
            candidates.append(loc)

    results = []
    for candidate in candidates:
        is_shim = candidate.suffix.lower() in (".cmd", ".bat", ".ps1")
        info = {
            "path": str(candidate),
            "is_file": candidate.is_file(),
            "is_shim": is_shim,
            "acceptable": candidate.is_file() and not is_shim and candidate.name.lower() in settings["executables"],
        }
        if info["acceptable"]:
            try:
                info["sha256"] = digest_bytes(candidate.read_bytes())
            except Exception:
                info["sha256"] = None
        results.append(info)

    return results


def check_native_runtime(root, config):
    candidates = discover_executable_candidates(config)
    issues = []
    active_path = None
    active_sha = None

    try:
        active_path = native_executable(config)
        p = Path(active_path)
        active_sha = digest_bytes(p.read_bytes())
    except ValueError as error:
        issues.append(str(error))

    return {
        "ready": active_path is not None,
        "backend": runtime_backend(config),
        "configured_executable": config.get("executable"),
        "active_executable": active_path,
        "executable_sha256": active_sha,
        "candidates": candidates,
        "issues": issues,
    }


def check_configuration_validity(root):
    path = automation_path(root, "config.json")
    if not path.exists():
        return {
            "exists": False,
            "valid": False,
            "config": default_config(),
            "issues": ["Configuration work/v2/automation/config.json is missing; admission is disabled by default."],
        }

    try:
        raw = read_document(path)
        valid = validated_config(raw)
        return {"exists": True, "valid": True, "config": valid, "issues": []}
    except ValueError as error:
        return {
            "exists": True,
            "valid": False,
            "config": None,
            "issues": [f"Configuration is invalid: {error}"],
        }


def check_probe_and_restore(root, config):
    issues = []
    restore_info = {"restored_workspace": False, "restore_id": None, "complete": False, "requires_fresh_probe": False}

    try:
        boundary = restore_boundary(root)
        if boundary:
            is_complete = restore_completed(root, boundary)
            restore_info = {
                "restored_workspace": True,
                "restore_id": boundary["restore_id"],
                "complete": is_complete,
                "requires_fresh_probe": boundary.get("requires_fresh_probe", True),
            }
            if not is_complete:
                issues.append("Restored workspace is incomplete; runtime admission blocked.")
    except (OSError, ValueError) as error:
        issues.append(f"Restore evidence invalid: {error}")

    probe_info = {"present": False, "passed": False, "matches_config": False, "matches_executable": False}
    try:
        probe = retained_probe(root)
        if probe:
            probe_info["present"] = True
            probe_info["passed"] = bool(probe.get("passed"))
            probe_info["matches_config"] = (probe.get("config_fingerprint") == config_fingerprint(config))
            try:
                expected_exec = executable_fingerprint(config)
                probe_info["matches_executable"] = (probe.get("executable") == expected_exec)
            except Exception:
                probe_info["matches_executable"] = False

            if not probe_info["passed"]:
                issues.append("Image capability probe failed; real runtime execution is unavailable.")
            elif not probe_info["matches_config"]:
                issues.append("Image capability probe was run under different configuration; re-run probe.")
            elif not probe_info["matches_executable"]:
                issues.append(backend_settings(config)["label"] + " native executable changed since last probe; repeat probe.")
            elif restore_info["restored_workspace"] and probe.get("restore_context") != restore_info["restore_id"]:
                issues.append("Restored workspace requires a fresh image-capability probe.")
        else:
            issues.append("Image capability probe is absent; admission remains disabled.")
    except ValueError as error:
        issues.append(str(error))

    return {
        "ready": len(issues) == 0,
        "restore": restore_info,
        "probe": probe_info,
        "issues": issues,
    }


def check_allowances(root, config):
    usage = usage_totals(root)
    limits = config.get("limits", {})
    issues = []

    max_calls = limits.get("max_total_calls", 20)
    calls_exhausted = usage["calls"] >= max_calls
    if calls_exhausted:
        issues.append(f"Call allowance exhausted ({usage['calls']}/{max_calls}).")

    cost_policy = config.get("usage_policy") == "reported-cost"
    cost_exhausted = False
    cost_blocked = False
    if cost_policy:
        max_cost = config.get("max_reported_cost_usd") or 0
        current_cost = usage["reported_cost_usd"] or 0
        if current_cost >= max_cost:
            cost_exhausted = True
            cost_blocked = True
            issues.append(f"Reported cost allowance exhausted (${current_cost:.2f}/${max_cost:.2f}).")
        if usage.get("cost_unavailable_calls", 0) > 0:
            cost_blocked = True
            issues.append("Some prior calls did not report cost; runtime admission blocked pending operator reconciliation.")

    used_storage = storage_bytes(root)
    max_storage = limits.get("max_storage_bytes", 512 * 1024 * 1024)
    storage_exhausted = used_storage >= max_storage
    if storage_exhausted:
        issues.append(f"Storage allowance exhausted ({used_storage}/{max_storage} bytes).")

    return {
        "ready": not (calls_exhausted or cost_blocked or storage_exhausted),
        "usage": usage,
        "storage_bytes": used_storage,
        "max_storage_bytes": max_storage,
        "exhausted": {
            "calls": calls_exhausted,
            "cost": cost_exhausted,
            "storage": storage_exhausted,
            "cost_blocked": cost_blocked,
        },
        "issues": issues,
    }


def check_batch_inputs(root, batch):
    root = direct(root)
    folder = root / "inbox" / batch
    if not folder.is_dir():
        return {
            "batch": batch,
            "exists": False,
            "issues": [f"Batch inbox/{batch} does not exist."],
        }

    marker = completion_state(root, batch)
    status_summary = batch_status(root, batch)

    issues = []
    if not marker["input_current"]:
        issues.append("Intake completion marker is missing or stale. Finish copying and run 'v2 automation complete'.")

    # Check source mappings
    unresolved_sources = status_summary.get("unresolved_artwork_sources", 0)
    if unresolved_sources > 0:
        issues.append(f"{unresolved_sources} artwork sources lack verified clean master mappings.")

    # Check unverified facts
    unverified_facts = status_summary.get("unverified_product_records", 0)
    if unverified_facts > 0:
        issues.append(f"{unverified_facts} product facts are unverified.")

    return {
        "batch": batch,
        "exists": True,
        "marked_complete": marker["marked_complete"],
        "input_current": marker["input_current"],
        "total_files": status_summary.get("prepared_files", 0),
        "distinct_images": status_summary.get("distinct_images", 0),
        "unresolved_sources": unresolved_sources,
        "unverified_facts": unverified_facts,
        "issues": issues,
    }


def check_backup_config(root):
    # Check if a backup directory exists or snapshots have been created
    snapshots_dir = root / "snapshots"
    backups_dir = root / "backups"

    has_snapshots = snapshots_dir.is_dir() and any(snapshots_dir.iterdir())
    has_backups = backups_dir.is_dir() and any(backups_dir.iterdir())

    return {
        "snapshots_present": has_snapshots,
        "backups_present": has_backups,
        "external_backup_verified": False,
        "notice": "Local snapshots/backups provide local recovery. External disaster recovery verification requires separate verified off-site storage.",
    }


def run_diagnostics(root, batch=None, expensive_verify=False):
    from .blockers import classify_issue
    root = direct(root)

    interpreter = check_interpreter()
    workspace = check_workspace_paths(root)
    cfg_check = check_configuration_validity(root)
    config = cfg_check["config"] if cfg_check["valid"] else default_config()
    native = check_native_runtime(root, config)
    probe_restore = check_probe_and_restore(root, config)
    allowances = check_allowances(root, config)
    backup = check_backup_config(root)

    batch_reports = []
    if batch:
        batch_reports.append(check_batch_inputs(root, batch))
    else:
        inbox = root / "inbox"
        if inbox.is_dir():
            for p in sorted(inbox.iterdir()):
                if p.is_dir() and not p.name.startswith("."):
                    batch_reports.append(check_batch_inputs(root, p.name))

    expensive_report = None
    if expensive_verify:
        from .baseline import protected_data_inventory
        inv = protected_data_inventory(root)
        expensive_report = {
            "verified": True,
            "protected_file_count": inv["file_count"],
            "protected_total_bytes": inv["total_bytes"],
            "protected_fingerprint": inv["fingerprint"],
        }
    else:
        expensive_report = {
            "verified": False,
            "status": "unavailable (request with --expensive-verify)",
        }

    all_issues = (
        interpreter["issues"]
        + workspace["issues"]
        + cfg_check["issues"]
        + native["issues"]
        + probe_restore["issues"]
        + allowances["issues"]
    )
    if not config.get('enabled', False):
        all_issues.append('Real runtime admission is disabled; explicitly configure an allowed model and usage policy.')
    for b in batch_reports:
        all_issues.extend(b["issues"])

    ready = (
        interpreter["ready"]
        and workspace["ready"]
        and cfg_check["valid"]
        and native["ready"]
        and probe_restore["ready"]
        and allowances["ready"]
        and config.get("enabled", False)
    )

    report = {
        "schema_version": 2,
        "kind": "diagnostic-report",
        "ready": ready,
        "interpreter": interpreter,
        "workspace": workspace,
        "configuration": cfg_check,
        "native_runtime": native,
        "probe_and_restore": probe_restore,
        "allowances": allowances,
        "batches": batch_reports,
        "backup": backup,
        "expensive_verification": expensive_report,
        "all_issues": all_issues,
        "blockers": [{**classify_issue(issue), 'diagnostic_code': classify_issue(issue)['code'],
                      'remedy': classify_issue(issue)['next_action']} for issue in all_issues],
        "production_ready": False,
        "billing_notice": "Calls and reported usage are bounded locally; provider billing cannot be hard-capped by this adapter.",
    }
    return report


def format_diagnostic_summary(report):
    lines = []
    lines.append("=== Framzia System Setup Diagnostics ===")
    status_label = "READY" if report["ready"] else "SETUP NEEDED / BLOCKED"
    lines.append(f"Overall Runtime Status: {status_label}")
    lines.append(f"Global Production Ready: False (intentional boundary)")
    lines.append("")

    lines.append("1. Interpreter & Dependencies:")
    interp = report["interpreter"]
    lines.append(f"   Python: {interp['python_version']} ({'OK' if interp['supported'] else 'UNSUPPORTED'})")
    lines.append(f"   Pillow: {interp['pillow_version'] or 'Not installed'} ({'OK' if interp['pillow_installed'] else 'MISSING'})")
    lines.append(f"   Platform: {interp['platform']}")

    lines.append("2. Workspace Paths & Writability:")
    ws = report["workspace"]
    lines.append(f"   Root: {ws['root']}")
    for sub, info in ws["paths"].items():
        lines.append(f"   {sub}/: exists={info['exists']}, writable={info['writable']}")
    if ws["locks"]["workflow_lock"]:
        lines.append("   WARNING: Active .workflow.lock")

    lines.append("3. Configuration & Runtime Admission:")
    cfg = report["configuration"]
    config_dict = cfg.get("config") or {}
    lines.append(f"   Config file: {'VALID' if cfg.get('valid') else 'INVALID / MISSING'}")
    lines.append(f"   Runtime enabled: {config_dict.get('enabled', False)}")
    lines.append(f"   Selected model: {config_dict.get('model', 'None')}")
    lines.append(f"   Usage policy: {config_dict.get('usage_policy', 'None')}")

    lines.append("4. " + backend_settings(config_dict)["label"] + " Native Executable:")
    nat = report["native_runtime"]
    lines.append(f"   Active executable: {nat['active_executable'] or 'None'}")
    if nat["candidates"]:
        lines.append(f"   Discovered candidates: {len(nat['candidates'])}")
        for c in nat["candidates"]:
            lines.append(f"     - {c['path']} (native={c['acceptable']}, shim={c['is_shim']})")
    else:
        lines.append("   Discovered candidates: None found in standard locations")

    lines.append("5. Capability Probe & Restore Boundary:")
    pr = report["probe_and_restore"]
    lines.append(f"   Restored workspace: {pr['restore']['restored_workspace']}")
    lines.append(f"   Probe present: {pr['probe']['present']}, passed: {pr['probe']['passed']}")
    lines.append(f"   Probe matches config: {pr['probe']['matches_config']}, matches executable: {pr['probe']['matches_executable']}")

    lines.append("6. Quotas & Allowances:")
    allow = report["allowances"]
    limits = config_dict.get("limits") or {}
    max_calls = limits.get("max_total_calls", 20)
    lines.append(f"   Calls: {allow['usage']['calls']}/{max_calls}")
    lines.append(f"   Storage: {allow['storage_bytes']}/{allow['max_storage_bytes']} bytes")

    lines.append("7. Batch Inputs:")
    for b in report["batches"]:
        lines.append(f"   Batch {b['batch']}: complete_marker={b.get('input_current', False)}, unresolved_sources={b.get('unresolved_sources', 0)}, unverified_facts={b.get('unverified_facts', 0)}")

    if report["all_issues"]:
        lines.append("")
        lines.append(f"Actionable Issues ({len(report['all_issues'])}):")
        for i, issue in enumerate(report["all_issues"], 1):
            lines.append(f"   [{i}] {issue}")
        for blocker in report.get('blockers', []):
            lines.append(f"   {blocker['diagnostic_code']} | {blocker['stage']} | {blocker['actor']} | {blocker['remedy']}")
    else:
        lines.append("")
        lines.append("No configuration blockers detected.")

    return "\n".join(lines)
