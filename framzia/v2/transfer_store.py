"""Bounded direct-file inventories shared by portable snapshots and handoffs."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath

from ..storage import digest_json
from .store import json_bytes

DEFAULT_LIMITS = {"max_files": 100000, "max_bytes": 50 * 1024 ** 3}
TRANSIENT = {".git", ".tmp", ".ruff_cache", ".pytest_cache", "__pycache__", ".venv", "node_modules"}
SECRETS = {".aws", ".ssh", ".npmrc", ".pypirc", ".netrc", "credentials.json", "auth.json"}
LOCKS = {".workflow.lock", "work/v2/.lock", "work/v2/automation/worker.lock", "work/v2/automation/queue.lock"}
CHUNK = 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def limits_checked(limits):
    require(isinstance(limits, dict) and set(limits) == set(DEFAULT_LIMITS), "Supply exact finite snapshot limits.")
    require(type(limits["max_files"]) is int and 1 <= limits["max_files"] <= 1000000, "max-files must be 1..1000000.")
    require(type(limits["max_bytes"]) is int and 1 <= limits["max_bytes"] <= 1024 ** 4, "max-bytes must be 1..1TiB.")
    return limits


def direct(path):
    path = Path(path).absolute()
    for ancestor in (path, *path.parents):
        require(not ancestor.is_symlink() and not ancestor.is_junction(), f"Linked path is forbidden: {ancestor}")
    require(path.resolve() == path, f"Non-direct path is forbidden: {path}")
    require(not path.is_file() or path.stat().st_nlink == 1, f"Hard-linked file is forbidden: {path}")
    return path


def relative_name(name):
    require(isinstance(name, str) and name and "\\" not in name and ":" not in name and "\x00" not in name,
            "Snapshot paths must be portable relative paths.")
    path = PurePosixPath(name)
    require(not path.is_absolute() and not PureWindowsPath(name).anchor and path.as_posix() == name,
            "Snapshot path is not canonical and relative.")
    require(all(part not in (".", "..") and not part.endswith((".", " ")) for part in path.parts), "Unsafe snapshot path component.")
    require(all(not PureWindowsPath(part).is_reserved() for part in path.parts), "Reserved snapshot path component.")
    return name


def contained(root, name):
    return direct(direct(root) / relative_name(name))


def separate(left, right):
    left, right = direct(left), direct(right)
    require(not left.is_relative_to(right) and not right.is_relative_to(left), "Source and destination must not overlap.")


def exclusion(name):
    parts = PurePosixPath(name).parts
    if any(part.lower() in SECRETS or (part.lower().startswith(".env") and part.lower() != ".env.example") for part in parts):
        return "secret/account configuration"
    if any(part in TRANSIENT for part in parts) or name.endswith((".pyc", ".pyo")):
        return "transient cache, dependency or generated backup workspace"
    if name in LOCKS:
        return "operational lock"
    return None


def file_record(path, remaining):
    path = direct(path)
    before = path.stat()
    require(before.st_size <= remaining, "Snapshot byte allowance exceeded.")
    digest, count = hashlib.sha256(), 0
    with path.open("rb") as stream:
        while block := stream.read(min(CHUNK, remaining - count + 1)):
            count += len(block)
            require(count <= remaining, "Snapshot byte allowance exceeded while reading.")
            digest.update(block)
    after = direct(path).stat()
    require((before.st_size, before.st_mtime_ns, before.st_ino) == (after.st_size, after.st_mtime_ns, after.st_ino)
            and count == before.st_size, f"File changed while reading: {path}")
    return {"size": count, "sha256": digest.hexdigest()}

def inventory(root, limits, classifier=exclusion):
    root, limits = direct(root), limits_checked(limits)
    require(root.is_dir(), "Workspace directory is missing.")
    files, directories, excluded, names = {}, [], [], set()
    total = 0
    pending = [root]
    while pending:
        folder = pending.pop()
        for path in sorted(folder.iterdir()):
            path = direct(path)
            name = relative_name(path.relative_to(root).as_posix())
            require(name.casefold() not in names, "Case-colliding workspace paths are not portable.")
            names.add(name.casefold())
            require(len(names) <= 1000000, "Snapshot scan entry allowance exceeded.")
            reason = classifier(name)
            if reason:
                excluded.append({"path": name, "reason": reason})
                continue
            require(len(files) + len(directories) < limits["max_files"], "Snapshot entry allowance exceeded.")
            if path.is_dir():
                directories.append(name)
                pending.append(path)
            else:
                require(path.is_file(), f"Unsupported non-regular file: {name}")
                files[name] = file_record(path, limits["max_bytes"] - total)
                total += files[name]["size"]
    return {"files": dict(sorted(files.items())), "directories": sorted(directories), "excluded": sorted(excluded, key=lambda entry: entry["path"]),
            "total_bytes": total, "file_count": len(files)}


def fingerprint(inventory_record):
    return digest_json({field: inventory_record[field] for field in ("files", "directories")})


def create_file(path, content):
    path = direct(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def read_manifest(path):
    path = direct(path)
    require(path.stat().st_size <= 64 * 1024 ** 2, "Transfer metadata exceeds 64MiB.")
    def distinct_pairs(pairs):
        document = {}
        for key, entry in pairs:
            require(key not in document, "Transfer metadata has duplicate JSON keys.")
            document[key] = entry
        return document
    try:
        document = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=distinct_pairs)
        json_bytes(document)
    except (RecursionError, UnicodeError) as error:
        raise ValueError("Transfer metadata is too deeply nested or invalid UTF-8.") from error
    require(isinstance(document, dict), "Transfer metadata must be an object.")
    return document


def save_document(path, document):
    create_file(path, json_bytes(document))
