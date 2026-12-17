import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def identifier(name):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", name):
        raise ValueError("IDs must use 1–80 letters, digits, underscores or hyphens.")
    return name


def digest_bytes(content):
    return hashlib.sha256(content).hexdigest()


def digest_json(document):
    return digest_bytes(json.dumps(document, sort_keys=True, ensure_ascii=False).encode())


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, document):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(path.suffix + ".tmp")
    pending.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    pending.replace(path)


def local_path(parent, relative):
    resolved = (parent / relative).resolve()
    if not resolved.is_relative_to(parent.resolve()):
        raise ValueError(f"Path escapes its folder: {relative}")
    return resolved
