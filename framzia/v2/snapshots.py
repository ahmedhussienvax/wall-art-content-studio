"""Verified workspace copies; restore only into a new destination."""
import hashlib
import os
import uuid
from contextlib import ExitStack, contextmanager
from pathlib import Path

from ..storage import digest_json, timestamp
from .automation_store import jobs
from .store import mutation_lock
from .transfer_store import (
    CHUNK,
    DEFAULT_LIMITS,
    contained,
    direct,
    exclusion,
    fingerprint,
    inventory,
    limits_checked,
    read_manifest,
    relative_name,
    require,
    save_document,
    separate,
)

RESTORE_MARKER = ".tmp/framzia-restore.json"


@contextmanager
def existing_lock(path):
    path = direct(path)
    if not path.exists():
        yield
        return
    with path.open("r+b") as stream:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError("Snapshot refused: automation worker or queue is active.") from error
        yield


@contextmanager
def snapshot_locks(root):
    from workflow import workspace_lock
    with ExitStack() as stack:
        stack.enter_context(existing_lock(contained(root, "work/v2/automation/worker.lock")))
        stack.enter_context(existing_lock(contained(root, "work/v2/automation/queue.lock")))
        stack.enter_context(workspace_lock(root))
        stack.enter_context(mutation_lock(root))
        require(not any(job["state"] == "running" for job in jobs(root)), "Resolve running jobs before taking a snapshot; no PID is assumed dead.")
        yield


def copy_file(source, destination, expected):
    source, destination = direct(source), direct(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    digest, count = hashlib.sha256(), 0
    with source.open("rb") as incoming, destination.open("xb") as outgoing:
        while block := incoming.read(min(CHUNK, expected["size"] - count + 1)):
            count += len(block)
            require(count <= expected["size"], "Source grew during snapshot copy.")
            digest.update(block)
            outgoing.write(block)
        outgoing.flush()
        os.fsync(outgoing.fileno())
    require(count == expected["size"] and digest.hexdigest() == expected["sha256"], "Source changed during snapshot copy.")


def copy_inventory(source, destination, manifest):
    for name in manifest["directories"]:
        contained(destination, name).mkdir(parents=True, exist_ok=True)
    for name, expected in manifest["files"].items():
        copy_file(contained(source, name), contained(destination, name), expected)


def create_snapshot(root, destination, limits=None):
    root, destination = direct(root), direct(destination)
    separate(root, destination)
    require(not destination.exists(), "Snapshot destination is occupied; choose a new destination. Partial copies are preserved.")
    limits = limits_checked(DEFAULT_LIMITS.copy() if limits is None else limits)
    with snapshot_locks(root):
        before = inventory(root, limits)
        destination.mkdir(parents=True, exist_ok=False)
        payload = destination / "workspace"
        payload.mkdir()
        manifest = {"schema_version": 2, "kind": "workspace-snapshot", "created_at": timestamp(), "limits": limits,
                    **before, "workspace_fingerprint": fingerprint(before), "external_backup_verified": False}
        copy_inventory(root, payload, manifest)
        require(inventory(root, limits) == before, "Workspace changed during snapshot; incomplete output retained, use a new destination.")
        require(fingerprint(inventory(payload, limits)) == manifest["workspace_fingerprint"], "Snapshot copy did not preserve exact bytes.")
        save_document(destination / "manifest.json", manifest)
        save_document(destination / "complete.json", {"schema_version": 2, "kind": "snapshot-completion", "manifest_hash": digest_json(manifest)})
    return verify_snapshot(destination)


def validate_entries(manifest):
    require(isinstance(manifest["files"], dict) and isinstance(manifest["directories"], list), "Snapshot inventory has invalid types.")
    names = [*manifest["files"], *manifest["directories"]]
    require(all(isinstance(name, str) for name in names), "Snapshot paths must be text.")
    require(len(names) == len({name.casefold() for name in names}), "Snapshot contains duplicate/case-colliding paths.")
    require(len(names) <= manifest["limits"]["max_files"], "Snapshot entry allowance exceeded.")
    for name in names:
        relative_name(name)
        require(exclusion(name) is None, "Snapshot manifest attempts to restore an excluded path.")
        require(all(parent.as_posix() in manifest["directories"] for parent in Path(name).parents if str(parent) != "."),
                "Snapshot inventory omits a parent directory.")
    for record in manifest["files"].values():
        require(isinstance(record, dict) and set(record) == {"size", "sha256"}, "Invalid snapshot file record.")
        require(type(record["size"]) is int and record["size"] >= 0, "Invalid snapshot byte count.")
        require(isinstance(record["sha256"], str) and len(record["sha256"]) == 64 and all(char in "0123456789abcdef" for char in record["sha256"]),
                "Invalid snapshot SHA256.")


def snapshot_manifest(snapshot):
    snapshot = direct(snapshot)
    require(snapshot.is_dir() and {path.name for path in snapshot.iterdir()} == {"workspace", "manifest.json", "complete.json"},
            "Snapshot is incomplete or has unexpected files; preserve it and create a new destination.")
    manifest, completion = read_manifest(snapshot / "manifest.json"), read_manifest(snapshot / "complete.json")
    expected = {"schema_version", "kind", "created_at", "limits", "files", "directories", "excluded", "total_bytes", "file_count", "workspace_fingerprint", "external_backup_verified"}
    require(set(manifest) == expected and manifest["schema_version"] == 2 and manifest["kind"] == "workspace-snapshot", "Invalid snapshot envelope.")
    require(isinstance(manifest["created_at"], str) and manifest["created_at"] and manifest["external_backup_verified"] is False,
            "Invalid snapshot creation/external-backup declaration.")
    require(type(manifest["file_count"]) is int and type(manifest["total_bytes"]) is int, "Snapshot totals must be integers.")
    require(isinstance(manifest["excluded"], list), "Snapshot exclusions must be a list.")
    for entry in manifest["excluded"]:
        require(isinstance(entry, dict) and set(entry) == {"path", "reason"} and isinstance(entry["reason"], str), "Invalid excluded-path record.")
        require(exclusion(relative_name(entry["path"])) == entry["reason"], "Excluded-path reason does not match the documented policy.")
    require(completion == {"schema_version": 2, "kind": "snapshot-completion", "manifest_hash": digest_json(manifest)}, "Snapshot completion hash is invalid.")
    limits_checked(manifest["limits"])
    validate_entries(manifest)
    require(manifest["file_count"] == len(manifest["files"]) and manifest["total_bytes"] == sum(entry["size"] for entry in manifest["files"].values())
            and manifest["total_bytes"] <= manifest["limits"]["max_bytes"], "Snapshot totals or byte allowance are invalid.")
    require(manifest["workspace_fingerprint"] == fingerprint(manifest), "Snapshot inventory fingerprint is invalid.")
    return manifest


def verify_snapshot(snapshot):
    snapshot = direct(snapshot)
    manifest = snapshot_manifest(snapshot)
    actual = inventory(snapshot / "workspace", manifest["limits"], lambda name: None)
    require(actual["files"] == manifest["files"] and actual["directories"] == manifest["directories"], "Snapshot payload is missing, tampered or has unexpected files.")
    return {"schema_version": 2, "kind": "snapshot-verification", "passed": True, "snapshot": str(snapshot),
            "manifest_hash": digest_json(manifest), "workspace_fingerprint": manifest["workspace_fingerprint"],
            "file_count": manifest["file_count"], "total_bytes": manifest["total_bytes"], "excluded": manifest["excluded"],
            "external_backup_verified": False, "production_ready": False}


def restore_snapshot(snapshot, destination):
    snapshot, destination = direct(snapshot), direct(destination)
    separate(snapshot, destination)
    require(not destination.exists(), "Restore destination is occupied; choose a new destination. Partial restores are preserved.")
    verified = verify_snapshot(snapshot)
    manifest = snapshot_manifest(snapshot)
    destination.mkdir(parents=True, exist_ok=False)
    restore_id = uuid.uuid4().hex
    save_document(contained(destination, RESTORE_MARKER), {"schema_version": 2, "kind": "restore-boundary", "restore_id": restore_id,
                                                        "manifest_hash": verified["manifest_hash"], "requires_fresh_probe": True})
    copy_inventory(snapshot / "workspace", destination, manifest)
    require(verify_snapshot(snapshot)["manifest_hash"] == verified["manifest_hash"], "Snapshot changed during restore.")
    actual = inventory(destination, manifest["limits"])
    require(fingerprint(actual) == manifest["workspace_fingerprint"], "Restored workspace bytes differ; incomplete destination retained.")
    save_document(destination / ".tmp/framzia-restore-complete.json", {**verified, "kind": "restore-completion", "restore_id": restore_id})
    return {**verified, "kind": "snapshot-restore", "destination": str(destination), "fresh_runtime_probe_required": True,
            "historical_authority_preserved": True, "new_approvals": 0}
