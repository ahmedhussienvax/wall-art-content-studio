"""Safe report destination validation and atomic writing (Task C02 / R02, F03)."""
import hashlib
import json
import math
import os
from pathlib import Path
import stat
import tempfile
import time

from ..storage import digest_json
from .store import json_bytes

from .transfer_store import direct, separate


def is_link_or_junction(path: Path) -> bool:
    """Check if a path or ancestor is a symlink, junction, or reparse point."""
    try:
        p = Path(path)
        if p.is_symlink():
            return True
        if hasattr(p, "is_junction") and p.is_junction():
            return True
        if os.path.islink(p):
            return True
        stat = os.lstat(p)
        if getattr(stat, "st_file_attributes", 0) & 0x0400:  # FILE_ATTRIBUTE_REPARSE_POINT
            return True
    except (OSError, ValueError):
        pass
    return False


def safe_report_destination(root, destination, allow_existing_scratch=False, allow_existing_external=False):
    root = direct(root)
    raw_path = Path(destination)
    if not raw_path.is_absolute():
        lexical_path = root / raw_path
    else:
        lexical_path = raw_path

    # F03: Inspect lexical path and ancestors BEFORE resolution
    for ancestor in [lexical_path] + list(lexical_path.parents):
        if ancestor.exists() and is_link_or_junction(ancestor):
            raise ValueError(f"Report destination or ancestor cannot be a symlink or junction: {ancestor}")

    dest = lexical_path.resolve()

    # Re-verify resolved destination and ancestors
    for ancestor in [dest] + list(dest.parents):
        if ancestor.exists() and is_link_or_junction(ancestor):
            raise ValueError(f"Resolved destination or ancestor cannot be a symlink or junction: {ancestor}")

    if dest.exists():
        if dest.is_dir():
            raise ValueError(f"Report destination cannot be an existing directory: {dest}")
        if dest.stat().st_nlink > 1:
            raise ValueError(f"Report destination cannot be a hard-linked file: {dest}")

    # Check whether the destination is inside the workspace root
    try:
        lexical_in_root = lexical_path.is_relative_to(root)
    except ValueError:
        lexical_in_root = False

    if lexical_in_root:
        if not dest.is_relative_to(root):
            raise ValueError(f"Report destination traversed outside workspace root: {destination}")
        rel_parts = dest.relative_to(root).parts
        # In-workspace reports must be in .tmp/
        if not rel_parts or rel_parts[0] != ".tmp":
            raise ValueError(
                f"In-workspace report destination must be inside '.tmp/'. "
                f"Protected, source, or document paths cannot be report destinations: {dest}"
            )
        # N04: Historical baseline, reference, and protected records cannot be overwritten even under .tmp/
        if len(rel_parts) > 1 and rel_parts[1] in ("baseline", "references"):
            raise ValueError(
                f"Historical baseline or reference path under .tmp/ cannot be a report destination: {dest}"
            )
        if any("baseline" in p.lower() and "record" in p.lower() for p in rel_parts):
            raise ValueError(f"Protected baseline record cannot be overwritten: {dest}")
        if dest.exists() and not allow_existing_scratch:
            raise ValueError(f"Report destination already exists: {dest}")
    else:
        # External destination: must be strictly separate from workspace
        separate(root, dest)
        if any(p.lower() in (".git", "credentials", "secrets") for p in dest.parts):
            raise ValueError(f"External destination cannot target credentials or git directories: {dest}")
        if dest.exists() and not allow_existing_external:
            raise ValueError(f"External report destination already exists: {dest}")

    return dest


def atomic_write_text(destination, content, encoding="utf-8", exclusive=True, allow_overwrite=False):
    dest = Path(destination)
    if (exclusive or not allow_overwrite) and dest.exists():
        raise FileExistsError(f"Destination already exists and exclusive write was requested: {dest}")

    # Inspect all ancestors before write
    for ancestor in [dest] + list(dest.parents):
        if ancestor.exists() and is_link_or_junction(ancestor):
            raise ValueError(f"Destination or ancestor cannot be a symlink or junction: {ancestor}")

    dest.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_path = tempfile.mkstemp(prefix=".report-", suffix=".tmp", dir=dest.parent)
    try:
        with os.fdopen(descriptor, "w", encoding=encoding) as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())

        # Re-verify destination and all ancestors at commit boundary
        for ancestor in [dest] + list(dest.parents):
            if ancestor.exists() and is_link_or_junction(ancestor):
                raise ValueError(f"Destination parent or ancestor cannot be a symlink or junction at write boundary: {ancestor}")

        if exclusive or not allow_overwrite:
            if dest.exists():
                raise FileExistsError(f"Collision detected: destination was created concurrently: {dest}")
            if os.name == "nt":
                try:
                    os.rename(temp_path, dest)
                except FileExistsError:
                    raise FileExistsError(f"Collision detected: destination was created concurrently: {dest}")
            else:
                try:
                    os.link(temp_path, dest)
                    os.unlink(temp_path)
                except FileExistsError:
                    raise FileExistsError(f"Collision detected: destination was created concurrently: {dest}")
                except OSError as err:
                    # D03: Unsupported atomic publication must fail safely, not silently downgrade protection
                    raise OSError(f"Atomic exclusive link failed and fallback is refused: {err}") from err
        else:
            if is_link_or_junction(dest):
                raise ValueError(f"Destination cannot be a symlink or junction: {dest}")
            os.replace(temp_path, dest)
    except Exception:
        if os.path.exists(temp_path):
            try:
                os.unlink(temp_path)
            except OSError:
                pass
        raise


MAX_DRAFT_BYTES = 1024 * 1024  # 1 MiB


def validate_safe_draft_file(path: Path, folder: Path, allow_missing: bool = True, max_bytes: int = MAX_DRAFT_BYTES) -> bool:
    """Validate that path is a safe, bounded, regular file strictly inside folder."""
    p = Path(path)
    f = Path(folder).resolve()

    try:
        p_parent = p.parent.resolve()
        if p_parent != f:
            raise ValueError(f"Draft file parent traversed outside folder: {p}")
    except (OSError, ValueError) as err:
        raise ValueError(f"Invalid draft file path: {p}: {err}") from err

    if is_link_or_junction(p):
        raise ValueError(f"Draft file or link cannot be a symlink or junction: {p}")

    if not p.exists():
        if allow_missing:
            return True
        raise FileNotFoundError(f"Draft file does not exist: {p}")

    try:
        st = os.lstat(p)
    except OSError as err:
        raise ValueError(f"Cannot stat draft file {p}: {err}") from err

    import stat
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"Draft file must be a regular file: {p}")

    if is_link_or_junction(p):
        raise ValueError(f"Draft file cannot be a symlink or reparse point: {p}")

    if st.st_nlink > 1:
        raise ValueError(f"Draft file cannot be a hard link (nlink={st.st_nlink}): {p}")

    if st.st_size > max_bytes:
        raise ValueError(f"Draft file exceeds maximum allowed size ({st.st_size} > {max_bytes}): {p}")

    return True


_DRAFT_LIVE = ("article.md", "metadata.json", ".commit.json")
_DRAFT_BACKUPS = (".article.bak", ".metadata.bak", ".commit.bak")
_DRAFT_STAGING = (".article.staging", ".metadata.staging", ".commit.staging")
_DRAFT_RECOVERY = (".article.recovery", ".metadata.recovery", ".commit.recovery")
_DRAFT_TRANSACTION = ".transaction.json"
_DRAFT_MARKER_STAGING = ".transaction.staging"
_DRAFT_TRANSIENTS = (*_DRAFT_BACKUPS, *_DRAFT_STAGING, *_DRAFT_RECOVERY, _DRAFT_MARKER_STAGING, _DRAFT_TRANSACTION)


def _draft_directory(folder_path):
    folder = Path(folder_path)
    for entry in (folder, *folder.parents):
        if is_link_or_junction(entry):
            raise ValueError(f"Draft folder or ancestor cannot be a symlink or junction: {entry}")
    folder.mkdir(parents=True, exist_ok=True)
    folder = folder.resolve()
    for name in (*_DRAFT_LIVE, *_DRAFT_TRANSIENTS):
        validate_safe_draft_file(folder / name, folder)
    return folder


def _draft_bytes(path):
    validate_safe_draft_file(path, path.parent, allow_missing=False)
    expected = path.lstat()
    with path.open("rb") as source:
        _validate_open_draft(source, expected)
        content = source.read(MAX_DRAFT_BYTES + 1)
    if len(content) > MAX_DRAFT_BYTES:
        raise ValueError("Draft file grew beyond its one MiB bound while reading.")
    return content


def _validate_open_draft(stream, expected=None):
    opened = os.fstat(stream.fileno())
    if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1 or opened.st_size > MAX_DRAFT_BYTES:
        raise ValueError("Opened draft must be a bounded regular file without hard links.")
    if expected and (opened.st_dev, opened.st_ino) != (expected.st_dev, expected.st_ino):
        raise ValueError("Draft file changed identity before opening; operation refused.")


def _unique_draft_fields(pairs):
    document = dict(pairs)
    if len(document) != len(pairs):
        raise ValueError("Draft JSON cannot contain duplicate keys.")
    return document


def _draft_json(content):
    try:
        document = json.loads(content.decode("utf-8-sig"), object_pairs_hook=_unique_draft_fields)
        json_bytes(document)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError(f"Draft requires bounded UTF-8 JSON: {error}") from error
    if not isinstance(document, dict):
        raise ValueError("Draft JSON must be an object.")
    return document


def _draft_content(article_bytes, metadata_bytes):
    from ..seo import REQUIRED_FIELDS
    try:
        article = article_bytes.decode("utf-8-sig")
    except UnicodeError as error:
        raise ValueError("Article draft must use UTF-8 text.") from error
    metadata = _draft_json(metadata_bytes)
    for field in (*REQUIRED_FIELDS, "author", "robots"):
        if field in metadata and not isinstance(metadata[field], str):
            raise ValueError(f"Article metadata.{field} must be text.")
    revision = digest_json({"article": article, "metadata": metadata})
    return article, metadata, revision


def _draft_commit(article_bytes, metadata_bytes):
    return {"schema_version": 2, "kind": "article-draft-commit",
            "revision": _draft_content(article_bytes, metadata_bytes)[2],
            "article_sha256": hashlib.sha256(article_bytes).hexdigest(),
            "metadata_sha256": hashlib.sha256(metadata_bytes).hexdigest(),
            "committed_at": time.time()}


def _validate_draft_commit(commit):
    fields = {"schema_version", "kind", "revision", "article_sha256", "metadata_sha256", "committed_at"}
    version = commit.get("schema_version")
    if type(version) is not int or version not in (2, 3):
        raise ValueError("Draft commit must use a supported complete schema.")
    if version == 3:
        fields.add("article_exists")
        if commit.get("article_exists") is not False:
            raise ValueError("Prepared metadata commit must retain the absent article.")
    if set(commit) != fields:
        raise ValueError("Draft commit must use its complete declared schema.")
    if commit["kind"] != "article-draft-commit":
        raise ValueError("Draft commit kind is invalid.")
    for name in ("revision", "article_sha256", "metadata_sha256"):
        fingerprint = commit[name]
        if not isinstance(fingerprint, str) or len(fingerprint) != 64 or any(c not in "0123456789abcdef" for c in fingerprint):
            raise ValueError(f"Draft commit {name} must be a SHA-256 fingerprint.")
    stamp = commit["committed_at"]
    if type(stamp) not in (int, float) or not math.isfinite(stamp) or stamp < 0:
        raise ValueError("Draft commit timestamp is invalid.")
    return commit


def _committed_content(folder, commit):
    article_path, metadata_path = (folder / name for name in _DRAFT_LIVE[:2])
    if not metadata_path.is_file() or article_path.is_file() != commit.get("article_exists", True):
        return None
    article_bytes = _draft_bytes(article_path) if commit.get("article_exists", True) else b""
    metadata_bytes = _draft_bytes(metadata_path)
    if (hashlib.sha256(article_bytes).hexdigest() != commit["article_sha256"]
            or hashlib.sha256(metadata_bytes).hexdigest() != commit["metadata_sha256"]):
        return None
    content = _draft_content(article_bytes, metadata_bytes)
    if content[2] != commit["revision"]:
        raise ValueError("Draft commit revision does not match its exact content.")
    return content


def _write_draft_bytes(path, content):
    validate_safe_draft_file(path, path.parent)
    if len(content) > MAX_DRAFT_BYTES:
        raise ValueError("Draft content exceeds one MiB.")
    expected = path.lstat() if path.exists() else None
    with path.open("r+b" if expected else "xb") as target:
        _validate_open_draft(target, expected)
        target.truncate(0)
        target.write(content)
        target.flush()
        os.fsync(target.fileno())


def _cleanup_draft_transaction(folder):
    """Cleanup is retryable housekeeping after a verified commit, never rollback."""
    pending = []
    for name in _DRAFT_TRANSIENTS:
        path = folder / name
        validate_safe_draft_file(path, folder)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pending.append(name)
    return pending


def _restore_draft_commit(folder, commit, commit_bytes):
    sources = []
    for live, backup, fingerprint in zip(_DRAFT_LIVE[:2], _DRAFT_BACKUPS[:2], (commit["article_sha256"], commit["metadata_sha256"])):
        if live == "article.md" and not commit.get("article_exists", True):
            sources.append(b"")
            continue
        matches = [path for name in (backup, live) if (path := folder / name).is_file()
                   and hashlib.sha256(_draft_bytes(path)).hexdigest() == fingerprint]
        if not matches:
            raise ValueError("Interrupted draft has no complete coherent previous revision; recovery evidence retained.")
        sources.append(_draft_bytes(matches[0]))
    content = _draft_content(*sources)
    if content[2] != commit["revision"]:
        raise ValueError("Previous draft revision does not match its recovery bytes.")
    for name, live, content_bytes in zip(_DRAFT_RECOVERY, _DRAFT_LIVE, (*sources, commit_bytes)):
        if live == "article.md" and not commit.get("article_exists", True):
            (folder / live).unlink(missing_ok=True)
        else:
            _write_draft_bytes(folder / name, content_bytes)
            os.replace(folder / name, folder / live)
    return content


def _transaction_record(folder):
    path = folder / _DRAFT_TRANSACTION
    if not path.is_file():
        return None
    transaction = _draft_json(_draft_bytes(path))
    fields = {"schema_version", "kind", "previous_revision", "next_revision"}
    if (set(transaction) != fields or type(transaction["schema_version"]) is not int
            or transaction["schema_version"] != 2 or transaction["kind"] != "article-draft-transaction"):
        raise ValueError("Interrupted draft transaction marker is invalid; evidence retained.")
    for field in ("previous_revision", "next_revision"):
        revision = transaction[field]
        if not isinstance(revision, str) or len(revision) != 64 or any(c not in "0123456789abcdef" for c in revision):
            raise ValueError("Interrupted draft transaction revision is invalid; evidence retained.")
    return transaction


def commit_prepared_metadata(folder_path, expected_metadata_sha256):
    """Bind a queued metadata-only initial draft without creating an article file."""
    folder = _draft_directory(folder_path)
    if any((folder / name).exists() for name in ("article.md", ".commit.json", *_DRAFT_TRANSIENTS)):
        raise ValueError("Prepared metadata requires an untouched initial draft.")
    metadata_bytes = _draft_bytes(folder / "metadata.json")
    if hashlib.sha256(metadata_bytes).hexdigest() != expected_metadata_sha256:
        raise ValueError("Prepared metadata differs from the queued input identity.")
    commit = {**_draft_commit(b"", metadata_bytes), "schema_version": 3, "article_exists": False}
    _write_draft_bytes(folder / ".commit.staging", json_bytes(commit))
    os.replace(folder / ".commit.staging", folder / ".commit.json")


def _recover_prepared_metadata(folder):
    staged = folder / ".commit.staging"
    if ((folder / ".commit.json").exists() or not staged.is_file()
            or (folder / "article.md").exists() or not (folder / "metadata.json").is_file()
            or (folder / _DRAFT_TRANSACTION).exists()):
        return
    commit = _validate_draft_commit(_draft_json(_draft_bytes(staged)))
    if commit["schema_version"] != 3:
        return
    if _committed_content(folder, commit) is None:
        raise ValueError("Prepared metadata recovery bytes changed; evidence retained.")
    os.replace(staged, folder / ".commit.json")


def recover_coherent_draft_state(folder_path):
    """Return a bounded coherent draft; interrupted writes never become external edits.

    Publication is durable at the commit replacement. Backups are copied during
    recovery and retained until all live members validate, allowing recovery to
    be interrupted repeatedly. A transient-free direct editor change remains a
    supported editable draft, distinct from any marked transaction.
    """
    folder = _draft_directory(folder_path)
    _recover_prepared_metadata(folder)
    transaction = _transaction_record(folder)
    commit_path = folder / ".commit.json"
    commit = _validate_draft_commit(_draft_json(_draft_bytes(commit_path))) if commit_path.is_file() else None
    content = _committed_content(folder, commit) if commit else None
    if content is not None:
        if transaction and content[2] not in (transaction["previous_revision"], transaction["next_revision"]):
            raise ValueError("Draft transaction does not bind the live revision; evidence retained.")
        _cleanup_draft_transaction(folder)
        return content
    backup_commit_path = folder / ".commit.bak"
    if backup_commit_path.is_file():
        commit_bytes = _draft_bytes(backup_commit_path)
        backup_commit = _validate_draft_commit(_draft_json(commit_bytes))
        if transaction and backup_commit["revision"] != transaction["previous_revision"]:
            raise ValueError("Draft backup differs from transaction authority; evidence retained.")
        content = _restore_draft_commit(folder, backup_commit, commit_bytes)
        _cleanup_draft_transaction(folder)
        return content
    if transaction:
        if transaction["previous_revision"] != "0" * 64:
            raise ValueError("Interrupted draft has no previous commit; evidence retained.")
        for name in _DRAFT_LIVE:
            (folder / name).unlink(missing_ok=True)
        _cleanup_draft_transaction(folder)
        return "", {}, "0" * 64
    if all((folder / name).is_file() for name in _DRAFT_BACKUPS[:2]):
        article_bytes, metadata_bytes = (_draft_bytes(folder / name) for name in _DRAFT_BACKUPS[:2])
        legacy_commit = _draft_commit(article_bytes, metadata_bytes)
        content = _restore_draft_commit(folder, legacy_commit, json_bytes(legacy_commit))
        _cleanup_draft_transaction(folder)
        return content
    if not any((folder / name).exists() for name in (*_DRAFT_LIVE, *_DRAFT_BACKUPS, *_DRAFT_RECOVERY)):
        _cleanup_draft_transaction(folder)
        return "", {}, "0" * 64
    if any((folder / name).exists() for name in _DRAFT_TRANSIENTS):
        raise ValueError("Uncommitted draft transaction cannot be certified; evidence retained.")
    if all((folder / name).is_file() for name in _DRAFT_LIVE[:2]):
        article_bytes, metadata_bytes = (_draft_bytes(folder / name) for name in _DRAFT_LIVE[:2])
        external_commit = _draft_commit(article_bytes, metadata_bytes)
        _write_draft_bytes(commit_path, json_bytes(external_commit))
        return _draft_content(article_bytes, metadata_bytes)
    if not any((folder / name).exists() for name in _DRAFT_LIVE):
        return "", {}, "0" * 64
    raise ValueError("Incoherent draft state: partial live draft files; evidence retained.")


def atomic_write_draft_pair(folder_path, article_text, metadata_dict, expected_revision=None):
    """Publish an exact draft pair, preserving prior state until commit replacement.

    A successful commit is not rolled back by a later cleanup error. Deferred
    cleanup is reported explicitly and retried by the next bounded draft read.
    Callers serialize this operation with the workspace mutation lock.
    """
    article_bytes, metadata_bytes = article_text.encode("utf-8"), json_bytes(metadata_dict)
    next_commit = _draft_commit(article_bytes, metadata_bytes)
    if max(len(article_bytes), len(metadata_bytes)) > MAX_DRAFT_BYTES:
        raise ValueError("Draft content exceeds one MiB.")
    folder = _draft_directory(folder_path)
    previous_revision = recover_coherent_draft_state(folder)[2]
    if expected_revision is not None and expected_revision != previous_revision:
        raise ValueError(f"Draft revision mismatch: expected '{expected_revision}', current is '{previous_revision}'")
    if any((folder / name).exists() for name in _DRAFT_TRANSIENTS):
        raise OSError("Previous committed draft cleanup is pending; retry without overwriting recovery evidence.")
    try:
        if (folder / ".commit.json").is_file():
            for live, backup in zip(_DRAFT_LIVE, _DRAFT_BACKUPS):
                if (folder / live).is_file():
                    _write_draft_bytes(folder / backup, _draft_bytes(folder / live))
        for name, content in zip(_DRAFT_STAGING, (article_bytes, metadata_bytes, json_bytes(next_commit))):
            _write_draft_bytes(folder / name, content)
        marker = {"schema_version": 2, "kind": "article-draft-transaction",
                  "previous_revision": previous_revision, "next_revision": next_commit["revision"]}
        _write_draft_bytes(folder / _DRAFT_MARKER_STAGING, json_bytes(marker))
        os.replace(folder / _DRAFT_MARKER_STAGING, folder / _DRAFT_TRANSACTION)
        for staged, live in zip(_DRAFT_STAGING, _DRAFT_LIVE):
            os.replace(folder / staged, folder / live)
    except OSError as publication_error:
        try:
            recover_coherent_draft_state(folder)
        except (OSError, ValueError) as recovery_error:
            publication_error.add_note(f"Draft recovery pending; original evidence retained: {recovery_error}")
        raise
    pending = _cleanup_draft_transaction(folder)
    return {"ok": True, "revision": next_commit["revision"],
            "article_sha256": next_commit["article_sha256"], "metadata_sha256": next_commit["metadata_sha256"],
            "cleanup_pending": pending}
