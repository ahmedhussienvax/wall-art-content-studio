"""Safe guided owner setup worksheet, draft validation, preview, and application."""
from copy import deepcopy
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from ..storage import digest_bytes, digest_json, identifier
from .automation_config import (
    DEFAULT_LIMITS,
    LIMIT_BOUNDS,
    configuration,
    config_fingerprint as runtime_fingerprint,
    default_config,
    retained_probe,
    validated_config,
)
from .automation_store import automation_path, completion_state, exclusive_lock
from .blockers import InvalidInputError, ConflictError
from .store import (
    decoded_document,
    json_bytes,
    mutation_lock,
    output_path,
    read_document,
    relative_path,
    rooted_path,
    update_document,
)
from .validation import content_hash, object_fields
from .runtime_backends import runtime_backend, validate_model

CREDENTIAL_PATTERN = re.compile(r"(?i)(password|secret|token|api[_-]?key|bearer|auth[_-]?key)")


def default_setup_draft(batch="Batch_001"):
    identifier(batch)
    return {
        "schema_version": 2,
        "kind": "owner-setup-draft",
        "batch": batch,
        "runtime": {
            "model": None,
            "usage_policy": None,
            "max_reported_cost_usd": None,
            "executable": None,
            "limits": deepcopy(DEFAULT_LIMITS),
        },
        "paths": {
            "product_photos": None,
            "clean_masters": None,
            "catalog": None,
        },
        "styling": {
            "selected_layouts": ["stage4-6", "illustrative-6"],
            "preferred_piece_counts": [6, 7, 8, 9, 10, 11, 12],
            "canonical_base_url": "https://framzia.com/articles/",
        },
        "intake_completed": False,
        "notes": "",
    }


def setup_draft_path(root, batch):
    identifier(batch)
    return output_path(root, Path(batch) / "setup-draft.json")


def check_no_credentials(data, path="draft"):
    if isinstance(data, dict):
        for key, value in data.items():
            if CREDENTIAL_PATTERN.search(str(key)):
                raise InvalidInputError(
                    f"Forbidden credential-like field '{key}' detected in {path}. "
                    "Setup drafts must never contain API keys, passwords, or tokens.",
                    diagnostic_code="CREDENTIALS_REJECTED",
                    stage="setup",
                )
            check_no_credentials(value, f"{path}.{key}")
    elif isinstance(data, list):
        for i, item in enumerate(data):
            check_no_credentials(item, f"{path}[{i}]")
    elif isinstance(data, str) and (len(data) > 30 and ("sk-" in data or "ghp_" in data)):
        raise InvalidInputError(
            f"Possible credential token detected in {path}. Setup drafts must never contain credentials.",
            diagnostic_code="CREDENTIALS_REJECTED",
            stage="setup",
        )


def validate_setup_draft(root, draft):
    if not isinstance(draft, dict):
        raise InvalidInputError("Setup draft must be a JSON object.", diagnostic_code="INVALID_INPUT", stage="setup")

    check_no_credentials(draft)

    expected_keys = {"schema_version", "kind", "batch", "runtime", "paths", "styling", "intake_completed", "notes"}
    missing = expected_keys - set(draft)
    if missing:
        raise InvalidInputError(
            f"Setup draft missing required fields: {', '.join(sorted(missing))}",
            diagnostic_code="INVALID_INPUT",
            stage="setup",
        )

    if draft["schema_version"] != 2 or draft["kind"] != "owner-setup-draft":
        raise InvalidInputError("Invalid setup draft envelope.", diagnostic_code="INVALID_INPUT", stage="setup")

    batch = identifier(draft["batch"])
    issues = []
    diagnostic_codes = []

    # Validate runtime section
    runtime = draft.get("runtime", {})
    if not isinstance(runtime, dict):
        issues.append("runtime must be an object.")
        diagnostic_codes.append("INVALID_INPUT")
    else:
        try:
            validate_model(runtime.get("model"), runtime)
        except ValueError as error:
            issues.append(str(error))
            diagnostic_codes.append("INVALID_INPUT")

        policy = runtime.get("usage_policy")
        if policy not in (None, "calls-only", "reported-cost"):
            issues.append("Choose usage_policy calls-only or reported-cost explicitly; neither is a hard provider billing cap.")
            diagnostic_codes.append("INVALID_INPUT")

        cost = runtime.get("max_reported_cost_usd")
        if cost is not None and (type(cost) not in (int, float) or not 0 < cost <= 10000):
            issues.append("Reported cost allowance must be a positive finite amount <= 10000.")
            diagnostic_codes.append("INVALID_INPUT")

        if policy == "reported-cost" and cost is None:
            issues.append("reported-cost policy requires max_reported_cost_usd.")
            diagnostic_codes.append("INVALID_INPUT")

        limits = runtime.get("limits")
        if limits is not None:
            if not isinstance(limits, dict):
                issues.append("runtime.limits must be an object.")
                diagnostic_codes.append("INVALID_INPUT")
            else:
                for key, (minimum, maximum) in LIMIT_BOUNDS.items():
                    val = limits.get(key)
                    if val is not None and (type(val) is not int or not minimum <= val <= maximum):
                        issues.append(f"Runtime limit {key} must be an integer from {minimum} through {maximum}.")
                        diagnostic_codes.append("INVALID_INPUT")

        executable = runtime.get("executable")
        if executable is not None and not isinstance(executable, str):
            issues.append("executable must be a native runtime executable path or null.")
            diagnostic_codes.append("INVALID_INPUT")

    # Validate paths section
    paths = draft.get("paths", {})
    if not isinstance(paths, dict):
        issues.append("paths must be an object.")
        diagnostic_codes.append("INVALID_INPUT")
    else:
        for path_field in ("product_photos", "clean_masters"):
            declared = paths.get(path_field)
            if declared is not None:
                if not isinstance(declared, str) or not declared.strip():
                    issues.append(f"paths.{path_field} must be a non-empty string or null.")
                    diagnostic_codes.append("INVALID_INPUT")
                else:
                    try:
                        resolved = rooted_path(root, declared)
                        if resolved.is_relative_to(root / "work" / "v2"):
                            issues.append(f"paths.{path_field} cannot be located inside work/v2.")
                            diagnostic_codes.append("INVALID_INPUT")
                    except ValueError as err:
                        issues.append(f"paths.{path_field} path escape error: {err}")
                        diagnostic_codes.append("INVALID_INPUT")

    # Validate styling section
    styling = draft.get("styling", {})
    if not isinstance(styling, dict):
        issues.append("styling must be an object.")
        diagnostic_codes.append("INVALID_INPUT")
    else:
        layouts = styling.get("selected_layouts")
        if layouts is not None:
            if not isinstance(layouts, list) or not all(isinstance(l, str) and l.strip() for l in layouts):
                issues.append("styling.selected_layouts must be a list of non-empty strings.")
                diagnostic_codes.append("INVALID_INPUT")

        counts = styling.get("preferred_piece_counts")
        if counts is not None:
            if not isinstance(counts, list) or not all(type(c) is int and 6 <= c <= 12 for c in counts):
                issues.append("styling.preferred_piece_counts must be integers between 6 and 12.")
                diagnostic_codes.append("INVALID_INPUT")

        base_url = styling.get("canonical_base_url")
        if base_url is not None:
            if not isinstance(base_url, str):
                issues.append("styling.canonical_base_url must be an HTTPS URL string.")
                diagnostic_codes.append("INVALID_INPUT")
            else:
                try:
                    parsed = urlsplit(base_url)
                    if parsed.scheme != "https" or not parsed.netloc:
                        issues.append("styling.canonical_base_url must be a valid HTTPS URL.")
                        diagnostic_codes.append("INVALID_INPUT")
                except ValueError:
                    issues.append("styling.canonical_base_url is not a valid URL.")
                    diagnostic_codes.append("INVALID_INPUT")

    valid = len(issues) == 0
    return {
        "valid": valid,
        "issues": issues,
        "diagnostic_codes": list(dict.fromkeys(diagnostic_codes)),
    }


def merge_setup_draft(existing, patch):
    merged = deepcopy(existing)
    if not isinstance(patch, dict):
        return merged
    if "schema_version" in patch:
        merged["schema_version"] = patch["schema_version"]
    if "kind" in patch:
        merged["kind"] = patch["kind"]
    if "batch" in patch:
        merged["batch"] = patch["batch"]
    if "notes" in patch:
        merged["notes"] = patch["notes"]
    if "intake_completed" in patch:
        merged["intake_completed"] = patch["intake_completed"]
    if "runtime" in patch and isinstance(patch["runtime"], dict):
        rt_patch = patch["runtime"]
        for k in ("backend", "model", "usage_policy", "max_reported_cost_usd", "executable"):
            if k in rt_patch:
                merged["runtime"][k] = rt_patch[k]
        if "limits" in rt_patch and isinstance(rt_patch["limits"], dict):
            for lk, lv in rt_patch["limits"].items():
                merged["runtime"]["limits"][lk] = lv
    if "paths" in patch and isinstance(patch["paths"], dict):
        for pk, pv in patch["paths"].items():
            merged["paths"][pk] = pv
    if "styling" in patch and isinstance(patch["styling"], dict):
        for sk, sv in patch["styling"].items():
            merged["styling"][sk] = sv
    return merged


def load_setup_draft(root, batch="Batch_001"):
    path = setup_draft_path(root, batch)
    if path.exists():
        draft = read_document(path)
        check_no_credentials(draft)
        return draft
    return default_setup_draft(batch)


def save_setup_draft(root, batch, draft, expected_fingerprint=None, lease_token=None, actor="owner"):
    batch = identifier(batch)
    if not isinstance(draft, dict):
        raise InvalidInputError("Draft payload must be an object.")
    if "batch" in draft and draft["batch"] != batch:
        raise ConflictError(
            f"Draft batch '{draft['batch']}' does not match target batch '{batch}'.",
            diagnostic_code="BATCH_MISMATCH",
            stage="setup",
            actor=actor,
            remedy="Ensure setup draft is targeted to the active batch."
        )

    rel_str = f"{batch}/setup-draft.json"
    from .draft_leases import get_draft_lease
    lease = get_draft_lease(root, rel_str)
    if lease and not lease.get("is_stale"):
        if lease.get("session_id") != lease_token:
            raise ConflictError(
                f"Draft is actively leased by {lease.get('owner_name')}.",
                diagnostic_code="MUTATION_LOCKED",
                stage="setup",
                actor=actor,
                remedy="Wait for lease to expire or use active session.",
            )

    relative = Path(batch) / "setup-draft.json"
    path = output_path(root, relative)
    path.parent.mkdir(parents=True, exist_ok=True)

    with mutation_lock(root):
        existing = load_setup_draft(root, batch)
        existing_fp = digest_json(existing)

        if expected_fingerprint is not None:
            valid_fps = {existing_fp}
            if not path.exists():
                valid_fps.add("0000000000000000000000000000000000000000000000000000000000000000")
            current_cfg = configuration(root)
            cfg_fp = runtime_fingerprint(current_cfg)
            diff = compute_setup_diff(current_cfg, existing)
            expected_preview_auth = digest_json({
                "batch": batch,
                "draft_revision": existing_fp,
                "config_revision": cfg_fp,
                "diff": diff,
            })
            valid_fps.add(expected_preview_auth)

            if expected_fingerprint not in valid_fps:
                raise ConflictError(
                    f"Setup draft fingerprint mismatch: expected '{expected_fingerprint}', "
                    f"but current draft fingerprint is '{existing_fp}'. State was modified concurrently.",
                    diagnostic_code="CONCURRENT_MODIFICATION",
                    stage="setup",
                    actor=actor,
                    remedy="Reload the latest setup draft and reconcile changes.",
                )

            from .draft_leases import check_mutation_authority
            check_mutation_authority(root, rel_str, expected_fingerprint, lease_token, existing_fp if path.exists() else expected_fingerprint, actor=actor)

        merged = merge_setup_draft(existing, draft)
        validation = validate_setup_draft(root, merged)
        if not validation["valid"]:
            raise InvalidInputError(
                f"Cannot save invalid setup draft: {'; '.join(validation['issues'])}",
                diagnostic_code=validation["diagnostic_codes"][0] if validation["diagnostic_codes"] else "INVALID_INPUT",
                stage="setup",
                actor=actor,
                remedy="Correct the setup draft fields and retry.",
            )
        update_document(root, relative, merged)
    return {
        "ok": True,
        "batch": batch,
        "path": relative_path(root, path),
        "fingerprint": digest_json(merged),
        "valid": True,
        "draft": merged,
    }


def compute_setup_diff(current_cfg, draft):
    """Computes exact diff between current configuration and proposed draft, including runtime and limits."""
    proposed_runtime = draft.get("runtime", {}) if isinstance(draft, dict) else {}
    runtime_changes = {}
    current_backend = runtime_backend(current_cfg)
    proposed_backend = proposed_runtime.get("backend", current_backend)
    if current_backend != proposed_backend:
        runtime_changes["backend"] = {"current": current_backend, "proposed": proposed_backend}
    for key in ("model", "usage_policy", "max_reported_cost_usd", "executable"):
        cur_val = current_cfg.get(key)
        prop_val = proposed_runtime.get(key)
        if cur_val != prop_val:
            runtime_changes[key] = {"current": cur_val, "proposed": prop_val}

    current_limits = current_cfg.get("limits") or deepcopy(DEFAULT_LIMITS)
    proposed_limits = proposed_runtime.get("limits") or {}
    limits_changes = {}
    for k in DEFAULT_LIMITS:
        cur_lim = current_limits.get(k)
        prop_lim = proposed_limits.get(k, cur_lim)
        if cur_lim != prop_lim:
            limits_changes[k] = {"current": cur_lim, "proposed": prop_lim}

    return {
        "runtime": runtime_changes,
        "limits": limits_changes,
    }


def preview_setup(root, batch="Batch_001"):
    draft = load_setup_draft(root, batch)
    validation = validate_setup_draft(root, draft)
    draft_fingerprint = digest_json(draft)
    current_cfg = configuration(root)
    config_fingerprint = runtime_fingerprint(current_cfg)

    diff = compute_setup_diff(current_cfg, draft)
    runtime_changes = diff["runtime"]
    limits_changes = diff["limits"]

    preview_authority = digest_json({
        "batch": batch,
        "draft_revision": draft_fingerprint,
        "config_revision": config_fingerprint,
        "diff": diff,
    })

    proposed_runtime = draft.get("runtime", {})
    paths = draft.get("paths", {})
    path_evaluations = {}
    for path_key in ("product_photos", "clean_masters"):
        declared = paths.get(path_key)
        if declared:
            try:
                full_path = rooted_path(root, declared)
                exists = full_path.is_dir()
                count = len(list(full_path.iterdir())) if exists else 0
                path_evaluations[path_key] = {"path": declared, "exists": exists, "entries": count}
            except Exception as e:
                path_evaluations[path_key] = {"path": declared, "exists": False, "error": str(e)}
        else:
            path_evaluations[path_key] = {"path": None, "status": "unconfigured"}

    try:
        marker = completion_state(root, batch)
    except Exception:
        marker = {"marked_complete": False, "input_current": False}
    probe = retained_probe(root)

    warnings = []
    codes = list(validation["diagnostic_codes"])
    if not proposed_runtime.get("model"):
        warnings.append("Runtime model is unconfigured; execution cannot be planned.")
        codes.append("UNCONFIGURED_RUNTIME")
    if not proposed_runtime.get("usage_policy"):
        warnings.append("Usage policy is unconfigured.")
        codes.append("UNCONFIGURED_RUNTIME")
    if not probe:
        warnings.append("No active capability probe exists; an authorized operator probe is required before jobs run.")
        codes.append("ABSENT_PROBE")
    if not marker.get("marked_complete"):
        warnings.append("Batch intake is not marked complete.")
        codes.append("MISSING_COMPLETION_MARKER")

    ready_to_apply = (
        validation["valid"]
        and proposed_runtime.get("model") is not None
        and proposed_runtime.get("usage_policy") is not None
    )

    return {
        "batch": batch,
        "preview_authority": preview_authority,
        "draft_fingerprint": preview_authority,
        "draft_revision": draft_fingerprint,
        "config_revision": config_fingerprint,
        "diff": diff,
        "valid_draft": validation["valid"],
        "draft_issues": validation["issues"],
        "runtime_changes": runtime_changes,
        "limits_changes": limits_changes,
        "path_evaluations": path_evaluations,
        "warnings": warnings,
        "diagnostic_codes": list(dict.fromkeys(codes)),
        "ready_to_apply": ready_to_apply,
        "notice": (
            "Applying setup updates runtime configuration safely. "
            "It does NOT grant admission, run probes, approve stages, or mark intake complete implicitly. "
            f"Pass --preview-authority {preview_authority} to apply this preview via CLI."
        ),
    }


def apply_setup(root, batch="Batch_001", preview_authority=None, expected_fingerprint=None):
    batch = identifier(batch)
    authority = preview_authority or expected_fingerprint
    if authority is None:
        raise InvalidInputError(
            "Applying setup requires an explicit --preview-authority obtained from preview.",
            diagnostic_code="MISSING_PREVIEW_AUTHORITY",
            stage="setup",
            actor="owner",
            remedy="Run setup preview first to obtain preview_authority, then pass it via --preview-authority.",
        )

    with mutation_lock(root), exclusive_lock(root, "queue"):
        draft = load_setup_draft(root, batch)
        if draft.get("batch") and draft["batch"] != batch:
            raise ConflictError(
                f"Draft batch '{draft.get('batch')}' does not match target batch '{batch}'.",
                diagnostic_code="BATCH_MISMATCH",
                stage="setup",
                actor="owner",
                remedy="Target draft to the active batch.",
            )

        current_draft_fp = digest_json(draft)
        current_cfg = configuration(root)
        current_cfg_fp = runtime_fingerprint(current_cfg)
        diff = compute_setup_diff(current_cfg, draft)
        computed_authority = digest_json({
            "batch": batch,
            "draft_revision": current_draft_fp,
            "config_revision": current_cfg_fp,
            "diff": diff,
        })

        if authority != computed_authority:
            raise ConflictError(
                f"Setup draft or current configuration was modified after preview: expected authority '{authority}', "
                f"but current authority is '{computed_authority}'.",
                diagnostic_code="STALE_PREVIEW",
                stage="setup",
                actor="owner",
                remedy="Generate a fresh preview before applying.",
            )

        validation = validate_setup_draft(root, draft)
        if not validation["valid"]:
            raise InvalidInputError(
                f"Cannot apply invalid setup draft: {'; '.join(validation['issues'])}",
                diagnostic_code=validation["diagnostic_codes"][0] if validation["diagnostic_codes"] else "INVALID_INPUT",
                stage="setup",
            )

        runtime = draft.get("runtime", {})
        if not runtime.get("model") or not runtime.get("usage_policy"):
            raise InvalidInputError(
                "Both model and usage_policy must be configured before applying setup.",
                diagnostic_code="UNCONFIGURED_RUNTIME",
                stage="setup",
            )

        limits = deepcopy(DEFAULT_LIMITS)
        if isinstance(runtime.get("limits"), dict):
            for k, v in runtime["limits"].items():
                if k in limits and type(v) is int:
                    limits[k] = v

        config_envelope = {
            "schema_version": 2,
            "kind": "automation-config",
            "enabled": False,  # Safety invariant: defaults never enable execution implicitly
            "model": runtime["model"],
            "executable": runtime.get("executable"),
            "usage_policy": runtime["usage_policy"],
            "max_reported_cost_usd": runtime.get("max_reported_cost_usd"),
            "limits": limits,
        }
        backend = runtime.get("backend", runtime_backend(current_cfg))
        if backend != "opencode" or "backend" in current_cfg:
            config_envelope["backend"] = backend

        validated = validated_config(config_envelope)
        update_document(root, Path("automation/config.json"), validated)

        return {
            "ok": True,
            "batch": batch,
            "preview_authority": computed_authority,
            "applied_model": validated["model"],
            "applied_policy": validated["usage_policy"],
            "applied_limits": validated["limits"],
            "enabled": validated["enabled"],
            "status": "applied_safely",
            "notice": (
                "Runtime configuration saved. "
                "Execution remains disabled (enabled: false) until explicit operator probe/authorization."
            ),
        }
