"""Advisory session/editor draft leases and stale lease recovery."""
import hashlib
import json
from pathlib import Path
import time

from ..storage import digest_bytes, digest_json, identifier
from .blockers import ConflictError, MutationLockedError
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

DEFAULT_LEASE_SECONDS = 300


def lease_folder(root):
    return output_path(root, Path("leases"))


def legacy_lease_file(root, relative_path_str):
    safe_name = relative_path_str.replace("/", "_").replace("\\", "_")
    return lease_folder(root) / f"{safe_name}.json"


def lease_file(root, relative_path_str):
    norm = str(Path(relative_path_str).as_posix()).strip().lower()
    key = hashlib.sha256(norm.encode("utf-8")).hexdigest()
    safe_prefix = "".join(c if (c.isalnum() or c in ".-_") else "_" for c in relative_path_str.replace("/", "_").replace("\\", "_"))[-24:]
    return lease_folder(root) / f"{safe_prefix}_{key}.json"


def get_draft_lease(root, relative_path_str):
    path = lease_file(root, relative_path_str)
    if not path.exists():
        legacy_path = legacy_lease_file(root, relative_path_str)
        if legacy_path.exists():
            path = legacy_path
        else:
            return None
    try:
        lease = read_document(path)
        if time.time() > lease.get("expires_at", 0):
            return {**lease, "is_stale": True}
        return {**lease, "is_stale": False}
    except Exception:
        return None


def acquire_draft_lease(root, relative_path_str, session_id, owner_name, timeout_seconds=DEFAULT_LEASE_SECONDS, expected_fingerprint=None):
    if not session_id or not owner_name:
        raise ValueError("Draft lease requires session_id and owner_name.")
    
    path = lease_file(root, relative_path_str)
    path.parent.mkdir(parents=True, exist_ok=True)

    with mutation_lock(root):
        now = time.time()
        existing = get_draft_lease(root, relative_path_str)
        if existing and not existing["is_stale"] and existing.get("session_id") != session_id:
            raise MutationLockedError(
                f"Draft '{relative_path_str}' is leased by {existing.get('owner_name')} until {existing.get('expires_at')}."
            )
        
        lease = {
            "schema_version": 2,
            "kind": "draft-lease",
            "path": relative_path_str,
            "session_id": session_id,
            "owner_name": owner_name,
            "acquired_at": now,
            "expires_at": now + timeout_seconds,
            "expected_fingerprint": expected_fingerprint,
        }
        path.write_bytes(json_bytes(lease))
        legacy = legacy_lease_file(root, relative_path_str)
        if legacy.exists() and legacy != path:
            try:
                legacy.unlink()
            except OSError:
                pass
        return lease


def renew_draft_lease(root, relative_path_str, session_id, timeout_seconds=DEFAULT_LEASE_SECONDS):
    with mutation_lock(root):
        lease = get_draft_lease(root, relative_path_str)
        if not lease:
            raise ConflictError(
                f"No active lease found to renew for '{relative_path_str}'.",
                diagnostic_code="MUTATION_LOCKED",
                stage="draft",
            )
        if lease.get("is_stale"):
            raise ConflictError(
                f"Lease for '{relative_path_str}' has expired.",
                diagnostic_code="MUTATION_LOCKED",
                stage="draft",
            )
        if lease.get("session_id") != session_id:
            raise MutationLockedError(
                f"Lease for '{relative_path_str}' is held by another session.",
                diagnostic_code="MUTATION_LOCKED",
                stage="draft",
            )
        now = time.time()
        lease["expires_at"] = now + timeout_seconds
        path = lease_file(root, relative_path_str)
        path.write_bytes(json_bytes(lease))
        return lease


def release_draft_lease(root, relative_path_str, session_id, force=False):
    path = lease_file(root, relative_path_str)
    legacy = legacy_lease_file(root, relative_path_str)
    target = path if path.exists() else (legacy if legacy.exists() else None)
    if target is None:
        return True
    
    with mutation_lock(root):
        for p in (path, legacy):
            if not p.exists():
                continue
            try:
                lease = read_document(p)
            except Exception:
                corrupt_path = p.with_suffix(".corrupt")
                try:
                    p.replace(corrupt_path)
                except Exception:
                    p.unlink(missing_ok=True)
                continue

            if force or lease.get("session_id") == session_id or time.time() > lease.get("expires_at", 0):
                p.unlink(missing_ok=True)
            else:
                raise ConflictError(
                    f"Cannot release lease held by session {lease.get('session_id')}.",
                    diagnostic_code="MUTATION_LOCKED",
                    stage="draft",
                )
        return True


def check_mutation_authority(root, relative_path_str, expected_revision, lease_token, current_revision, actor="editor"):
    """Validates expected_revision and advisory draft lease under mutation lock."""
    if expected_revision is None:
        raise ConflictError(
            f"Expected revision is required to save '{relative_path_str}'.",
            diagnostic_code="MISSING_REVISION_AUTHORITY",
            stage="draft",
            actor=actor,
        )
    if expected_revision != current_revision:
        raise ConflictError(
            f"Draft '{relative_path_str}' was modified concurrently: expected revision '{expected_revision}', but current revision is '{current_revision}'.",
            diagnostic_code="STALE_REVISION",
            stage="draft",
            actor=actor,
        )
    lease = get_draft_lease(root, relative_path_str)
    if lease and not lease.get("is_stale"):
        if lease.get("session_id") != lease_token:
            raise MutationLockedError(
                f"Draft '{relative_path_str}' is actively leased by {lease.get('owner_name')}.",
                diagnostic_code="MUTATION_LOCKED",
                stage="draft",
                actor=actor,
            )


def save_attempted_mutation(root, relative_path_str, payload, reason="conflict"):
    """Preserves rejected/competing mutation payload under .tmp/attempted/ for visible reconciliation."""
    now = time.time()
    norm = str(Path(relative_path_str).as_posix()).strip().lower()
    key = hashlib.sha256(f"{norm}:{now}".encode("utf-8")).hexdigest()[:16]
    attempted_folder = output_path(root, Path(".tmp/attempted"))
    attempted_folder.mkdir(parents=True, exist_ok=True)
    filename = f"attempted_{int(now)}_{key}.json"
    attempted_path = attempted_folder / filename
    rec = {
        "timestamp": now,
        "path": relative_path_str,
        "reason": reason,
        "payload": payload,
    }
    attempted_path.write_text(json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(relative_path(root, attempted_path))


def recover_stale_leases(root):
    folder = lease_folder(root)
    if not folder.exists():
        return []
    
    recovered = []
    now = time.time()
    with mutation_lock(root):
        for path in folder.glob("*.json"):
            try:
                lease = read_document(path)
                if now > lease.get("expires_at", 0):
                    recovered.append(lease.get("path", path.name))
                    path.unlink(missing_ok=True)
            except Exception:
                corrupt_path = path.with_suffix(".corrupt")
                try:
                    path.replace(corrupt_path)
                    recovered.append(path.name)
                except Exception:
                    path.unlink(missing_ok=True)
    return recovered
