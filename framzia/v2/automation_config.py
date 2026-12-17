"""Explicit admission policy for the selected native draft runtime."""
import os
import shutil
from copy import deepcopy
from pathlib import Path

from ..storage import digest_bytes, digest_json
from .automation_store import automation_path, exclusive_lock, jobs, storage_bytes
from .store import read_document, rooted_path, update_document
from .transfer_store import read_manifest, require
from .validation import content_hash
from .runtime_backends import backend_settings, runtime_backend, validate_model

DEFAULT_LIMITS = {
    "max_queued_jobs": 100, "max_attempts": 2, "max_calls_per_run": 1, "max_total_calls": 20,
    "concurrency": 1, "timeout_seconds": 180, "max_input_bytes": 32 * 1024 * 1024,
    "max_output_bytes": 1024 * 1024, "max_log_bytes": 256 * 1024,
    "max_storage_bytes": 512 * 1024 * 1024, "observation_group_size": 12, "retry_backoff_seconds": 15}
LIMIT_BOUNDS = {
    "max_queued_jobs": (1, 1000), "max_attempts": (1, 5), "max_calls_per_run": (1, 20),
    "max_total_calls": (1, 10000), "concurrency": (1, 1), "timeout_seconds": (1, 1800),
    "max_input_bytes": (1024, 128 * 1024 * 1024), "max_output_bytes": (1024, 8 * 1024 * 1024),
    "max_log_bytes": (1024, 2 * 1024 * 1024), "max_storage_bytes": (4096, 8 * 1024 ** 3),
    "observation_group_size": (1, 30), "retry_backoff_seconds": (0, 3600)}


def default_config():
    return {"schema_version": 2, "kind": "automation-config", "enabled": False, "model": None,
            "executable": None, "usage_policy": None, "max_reported_cost_usd": None,
            "limits": deepcopy(DEFAULT_LIMITS)}


def validated_config(config):
    fields = set(default_config())
    if not isinstance(config, dict) or set(config) not in (fields, fields | {"backend"}):
        raise ValueError("Runtime configuration must contain exactly the documented configuration fields.")
    if config["schema_version"] != 2 or config["kind"] != "automation-config" or type(config["enabled"]) is not bool:
        raise ValueError("Invalid automation configuration envelope.")
    validate_model(config["model"], config)
    if config["usage_policy"] not in (None, "calls-only", "reported-cost"):
        raise ValueError("Choose usage_policy calls-only or reported-cost explicitly; neither is a hard provider billing cap.")
    cost = config["max_reported_cost_usd"]
    if cost is not None and (type(cost) not in (int, float) or not 0 < cost <= 10000):
        raise ValueError("Reported cost allowance must be a positive finite amount.")
    if config["usage_policy"] == "reported-cost" and cost is None:
        raise ValueError("reported-cost policy requires max_reported_cost_usd.")
    limits = config["limits"]
    if not isinstance(limits, dict) or set(limits) != set(LIMIT_BOUNDS):
        raise ValueError("Supply all documented finite runtime limits.")
    for key, (minimum, maximum) in LIMIT_BOUNDS.items():
        if type(limits[key]) is not int or not minimum <= limits[key] <= maximum:
            raise ValueError(f"Runtime limit {key} must be an integer from {minimum} through {maximum}.")
    if config["executable"] is not None and not isinstance(config["executable"], str):
        raise ValueError("executable must be an " + backend_settings(config)["label"] + " native executable path or null.")
    return config


def configuration(root):
    path = automation_path(root, "config.json")
    return validated_config(read_document(path)) if path.exists() else default_config()


def configure(root, relative):
    config = validated_config(read_document(rooted_path(root, relative)))
    with exclusive_lock(root, "queue"):
        update_document(root, Path("automation/config.json"), config)
    return runtime_status(root)


def native_executable(config):
    settings = backend_settings(config)
    path = Path(config["executable"]) if config["executable"] else None
    if path is None:
        found = next((found for name in settings["executables"] if (found := shutil.which(name))), None)
        if found:
            path = Path(found)
        elif runtime_backend(config) == "antigravity" and os.name == "nt" and os.environ.get("LOCALAPPDATA"):
            path = Path(os.environ["LOCALAPPDATA"]) / "agy" / "bin" / "agy.exe"
    if path is None or not path.is_file():
        raise ValueError(settings["label"] + " native executable is unavailable; configure its installed absolute path.")
    if path.name.lower() not in settings["executables"] or path.suffix.lower() in (".cmd", ".bat", ".ps1"):
        raise ValueError("Use the native " + settings["label"] + " executable; shell shims and arbitrary commands are not accepted.")
    return str(path.resolve())


def config_fingerprint(config):
    contracts = backend_settings(config)["contract_files"]
    if contracts:
        source = Path(__file__).parent
        identity = {name: digest_bytes(source.joinpath(name).read_bytes()) for name in contracts}
        return digest_json({"config": config, "runtime_contract": identity})
    return digest_json(config)


def executable_fingerprint(config):
    executable = Path(native_executable(config))
    return {"name": executable.name, "sha256": digest_bytes(executable.read_bytes())}


def retained_probe(root):
    probe_path = automation_path(root, "probe.json")
    if not probe_path.exists():
        return None
    probe = read_document(probe_path)
    retained = automation_path(root, Path("probe-records") / (digest_json(probe) + ".json"))
    if not retained.exists() or read_document(retained) != probe:
        raise ValueError("Probe pointer does not match its retained immutable capability evidence.")
    return probe


def probe_fingerprint(root, config):
    probe = retained_probe(root)
    if probe and probe.get("passed") and probe.get("config_fingerprint") == config_fingerprint(config):
        return digest_json(probe)
    return None


def verified_probe(root, config):
    probe = retained_probe(root)
    boundary = restore_boundary(root)
    if boundary and not restore_completed(root, boundary):
        raise ValueError("Restore is incomplete; retained runtime results cannot be applied.")
    restored = boundary["restore_id"] if boundary else None
    if restored and (not probe or probe.get("restore_context") != restored):
        raise ValueError("Restored probe is historical evidence; run a fresh image-capability probe in this restored workspace.")
    if probe and probe.get("executable") != executable_fingerprint(config):
        raise ValueError("Native " + backend_settings(config)["label"] + " executable changed; repeat the capability probe for its exact bytes.")
    return probe


def restore_boundary(root):
    marker = rooted_path(root, ".tmp/framzia-restore.json")
    if not marker.exists():
        require(not rooted_path(root, ".tmp/framzia-restore-complete.json").exists(),
                "Restore boundary is missing; runtime admission is blocked.")
        return None
    document = read_manifest(marker)
    fields = {"schema_version", "kind", "restore_id", "manifest_hash", "requires_fresh_probe"}
    require(set(document) == fields and document["schema_version"] == 2 and document["kind"] == "restore-boundary"
            and document["requires_fresh_probe"] is True, "Restored workspace boundary is malformed; runtime admission is blocked.")
    identity = document.get("restore_id")
    if not isinstance(identity, str) or len(identity) != 32 or any(char not in "0123456789abcdef" for char in identity):
        raise ValueError("Restored workspace boundary is malformed; runtime admission is blocked.")
    content_hash(document["manifest_hash"], "restore manifest hash")
    return document


def restore_context(root):
    boundary = restore_boundary(root)
    return boundary["restore_id"] if boundary else None


def restore_completed(root, boundary):
    path = rooted_path(root, ".tmp/framzia-restore-complete.json")
    if not path.exists():
        return False
    completed = read_manifest(path)
    fields = {"schema_version", "kind", "passed", "snapshot", "manifest_hash", "workspace_fingerprint", "file_count",
              "total_bytes", "excluded", "external_backup_verified", "production_ready", "restore_id"}
    require(set(completed) == fields and completed["schema_version"] == 2 and completed["kind"] == "restore-completion"
            and completed["passed"] is True and completed["external_backup_verified"] is False and completed["production_ready"] is False,
            "Restore completion metadata is malformed; runtime admission is blocked.")
    require(completed["restore_id"] == boundary["restore_id"] and completed["manifest_hash"] == boundary["manifest_hash"],
            "Restore completion belongs to another restore nonce or manifest; runtime admission is blocked.")
    content_hash(completed["workspace_fingerprint"], "restored workspace fingerprint")
    require(isinstance(completed["snapshot"], str) and completed["snapshot"] and isinstance(completed["excluded"], list)
            and all(type(completed[field]) is int and completed[field] >= 0 for field in ("file_count", "total_bytes")),
            "Restore completion counts/paths are malformed; runtime admission is blocked.")
    return True


def usage_totals(root):
    attempts = [attempt for job in jobs(root) for attempt in job["attempts"]]
    probe_path = automation_path(root, "probe-attempts.json")
    if probe_path.exists():
        attempts.extend(read_document(probe_path)["attempts"])
    reports = [attempt.get("usage") for attempt in attempts]
    known = [report["cost_usd"] for report in reports if report and report.get("cost_usd") is not None]

    input_tokens = []
    output_tokens = []
    reasoning_tokens = []

    for report in reports:
        if not report or not isinstance(report, dict):
            continue
        tok_data = report.get("tokens")
        if isinstance(tok_data, list):
            for item in tok_data:
                if isinstance(item, dict):
                    inp = item.get("input")
                    out = item.get("output")
                    rea = item.get("reasoning", 0)
                    if isinstance(inp, int):
                        input_tokens.append(inp)
                    if isinstance(out, int):
                        output_tokens.append(out)
                    if isinstance(rea, int):
                        reasoning_tokens.append(rea)
        elif isinstance(tok_data, dict):
            inp = tok_data.get("input")
            out = tok_data.get("output")
            rea = tok_data.get("reasoning", 0)
            if isinstance(inp, int):
                input_tokens.append(inp)
            if isinstance(out, int):
                output_tokens.append(out)
            if isinstance(rea, int):
                reasoning_tokens.append(rea)
        elif isinstance(report.get("input_tokens"), int) or isinstance(report.get("output_tokens"), int):
            inp = report.get("input_tokens")
            out = report.get("output_tokens")
            rea = report.get("reasoning_tokens", 0)
            if isinstance(inp, int):
                input_tokens.append(inp)
            if isinstance(out, int):
                output_tokens.append(out)
            if isinstance(rea, int):
                reasoning_tokens.append(rea)

    tokens = None
    if input_tokens or output_tokens or reasoning_tokens:
        total_inp = sum(input_tokens)
        total_out = sum(output_tokens)
        total_rea = sum(reasoning_tokens)
        tokens = {
            "input_tokens": total_inp,
            "output_tokens": total_out,
            "reasoning_tokens": total_rea,
            "total_tokens": total_inp + total_out + total_rea,
        }
    cost_unavailable = len(attempts) - len(known)
    result = {
        "calls": len(attempts),
        "reported_cost_usd": sum(known) if known else None,
        "cost_unavailable_calls": cost_unavailable,
        "tokens": tokens,
    }
    if tokens is None:
        result["tokens_reason"] = "Token metrics are unavailable from provider events."
    if cost_unavailable > 0:
        result["reconciliation_guidance"] = (
            "Provider cost reports are unavailable for prior calls; "
            "reconcile external billing before admission under reported-cost policy."
        )
    return result


def admission_issues(root, config):
    issues = []
    try:
        boundary = restore_boundary(root)
        if boundary and not restore_completed(root, boundary):
            issues.append("Restore is incomplete; no runtime work or capability probe is admitted.")
    except (OSError, ValueError) as error:
        issues.append("Restore evidence is invalid; runtime work and capability probes are blocked: " + str(error))
    if not config["enabled"]:
        issues.append("Real runtime admission is disabled; explicitly configure an allowed model and usage policy.")
    if not config["model"] or not config["usage_policy"]:
        issues.append("An exact allowed model and explicit calls-only or reported-cost policy are required.")
    try:
        native_executable(config)
    except ValueError as error:
        issues.append(str(error))
    usage = usage_totals(root)
    if usage["calls"] >= config["limits"]["max_total_calls"]:
        issues.append("Total runtime call allowance exhausted.")
    if config["usage_policy"] == "reported-cost":
        if usage["cost_unavailable_calls"]:
            issues.append("Provider cost is unavailable for prior calls; reported-cost policy requires operator reconciliation.")
        if (usage["reported_cost_usd"] or 0) >= (config["max_reported_cost_usd"] or 0):
            issues.append("Reported cost allowance exhausted; this is not a provider billing cap.")
    if storage_bytes(root) >= config["limits"]["max_storage_bytes"]:
        issues.append("Stored-work allowance exhausted.")
    return issues


def runtime_status(root):
    config = configuration(root)
    issues = admission_issues(root, config)
    try:
        probe = verified_probe(root, config)
    except ValueError as error:
        probe = None
        issues.append(str(error))
    if not probe or probe.get("config_fingerprint") != config_fingerprint(config) or not probe.get("passed"):
        issues.append("Run the bounded image-capability probe for this exact configuration; image capability is unverified.")
    return {"ready": not issues, "enabled": config["enabled"], "backend": runtime_backend(config), "model": config["model"], "issues": issues,
            "probe": probe, "limits": config["limits"], "usage": usage_totals(root),
            "usage_policy": config["usage_policy"], "config_fingerprint": config_fingerprint(config),
            "billing_notice": "Calls and reported usage are bounded locally; provider billing cannot be hard-capped by this adapter."}
