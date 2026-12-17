from contextlib import contextmanager
import io
import json
import os
from pathlib import Path, PureWindowsPath
import tempfile
import threading
import weakref

from PIL import Image, UnidentifiedImageError

from ..intake import EXTENSIONS
from ..storage import digest_bytes


def relative_input_path(relative):
    if not isinstance(relative, (str, os.PathLike)):
        raise ValueError("V2 paths must be workspace-relative text paths.")
    relative = Path(relative)
    windows_path = PureWindowsPath(relative)
    if relative.is_absolute() or windows_path.anchor or ".." in relative.parts or ".." in windows_path.parts:
        raise ValueError("V2 paths must be relative to the workspace without '..'.")
    return relative


def rooted_path(root, relative):
    relative = relative_input_path(relative)
    candidate = root.resolve() / relative
    try:
        resolved = candidate.resolve()
    except (OSError, RuntimeError) as error:
        raise ValueError(f"Cannot resolve V2 workspace path: {relative}") from error
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError("V2 path escapes the workspace.")
    if resolved != candidate:
        raise ValueError("V2 input paths cannot use symbolic links or junctions.")
    return resolved


def output_path(root, relative):
    base = root.resolve() / "work" / "v2"
    destination = base / relative_input_path(relative)
    try:
        resolved = destination.resolve()
    except (OSError, RuntimeError) as error:
        raise ValueError(f"Cannot resolve V2 output path: {relative}") from error
    if resolved != destination or not destination.is_relative_to(base):
        raise ValueError("V2 output cannot use linked paths or escape work/v2.")
    return destination


def relative_path(root, path):
    return path.relative_to(root.resolve()).as_posix()


def source_image_paths(root, folder):
    pending, images = [folder], []
    generated = output_path(root, ".")
    while pending:
        directory = pending.pop()
        for path in sorted(directory.iterdir()):
            path = rooted_path(root, relative_path(root, path))
            if path.is_relative_to(generated):
                continue
            if path.is_dir():
                pending.append(path)
            elif path.is_file() and path.suffix.lower() in EXTENSIONS:
                images.append(path)
    return sorted(images)


def distinct_pairs(pairs):
    document = {}
    for key, entry in pairs:
        if key in document:
            raise ValueError(f"Duplicate JSON key: '{key}'.")
        document[key] = entry
    return document


def decoded_document(content, label):
    try:
        document = json.loads(content.decode("utf-8-sig"), object_pairs_hook=distinct_pairs)
    except (ValueError, RecursionError) as error:
        raise ValueError(f"{label}: invalid UTF-8 JSON: {error}") from error
    try:
        json.dumps(document, allow_nan=False)
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError(f"{label}: JSON must contain only finite values.") from error
    return document


def read_document(path):
    return decoded_document(path.read_bytes(), path.name)


def json_bytes(document):
    return (json.dumps(document, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def immutable_bytes(root, relative, content):
    destination = output_path(root, relative)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if destination.read_bytes() != content:
            raise ValueError(f"Immutable V2 file changed: {relative}")
        return destination
    descriptor, temporary = tempfile.mkstemp(prefix=".v2-", suffix=".tmp", dir=destination.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, destination)
        except FileExistsError:
            if destination.read_bytes() != content:
                raise ValueError(f"Immutable V2 file changed: {relative}") from None
    finally:
        os.unlink(temporary)
    return destination


def update_document(root, relative, document):
    destination = output_path(root, relative)
    if destination.is_file() and destination.stat().st_nlink > 1:
        raise ValueError("Mutable V2 records cannot use a hard link.")
    content = json_bytes(document)
    if destination.exists() and destination.read_bytes() == content:
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".v2-", suffix=".tmp", dir=destination.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def snapshot(root, content):
    fingerprint = digest_bytes(content)
    path = immutable_bytes(root, Path("blobs") / fingerprint, content)
    return {"sha256": fingerprint, "snapshot": relative_path(root, path)}


def verified_snapshot(root, reference):
    if not isinstance(reference, dict):
        raise ValueError("V2 snapshot reference must be an object.")
    fingerprint = reference.get("sha256")
    if (not isinstance(fingerprint, str) or len(fingerprint) != 64
            or any(char not in "0123456789abcdef" for char in fingerprint)):
        raise ValueError("Invalid V2 snapshot SHA256.")
    expected = Path("blobs") / fingerprint
    path = output_path(root, expected)
    if reference.get("snapshot") != relative_path(root, path):
        raise ValueError("V2 snapshot path does not match its content identity.")
    import stat
    from .safe_io import is_link_or_junction
    for ancestor in [path] + list(path.parents):
        if is_link_or_junction(ancestor):
            raise ValueError("V2 snapshot cannot use symbolic links, junctions or reparse points.")
    details = path.lstat()
    if not stat.S_ISREG(details.st_mode) or details.st_nlink != 1 or details.st_size > 64 * 1024 * 1024:
        raise ValueError("V2 snapshot must be a bounded regular non-hardlinked file within 64 MiB.")
    content = path.read_bytes()
    if digest_bytes(content) != fingerprint:
        raise ValueError(f"V2 snapshot integrity failure: {fingerprint}")
    return content


def image_record(root, path):
    content = path.read_bytes()
    try:
        with Image.open(io.BytesIO(content)) as source:
            source.load()
            width, height = source.size
            if source.getexif().get(274) in (5, 6, 7, 8):
                width, height = height, width
            media_type = Image.MIME.get(source.format, "application/octet-stream")
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as error:
        raise ValueError(f"Cannot decode source image {relative_path(root, path)}: {error}") from error
    return {**snapshot(root, content), "aliases": [relative_path(root, path)],
            "media_type": media_type, "width_px": width, "height_px": height,
            "source_kind": "unknown", "review_status": "unreviewed"}


_LOCAL_LOCK = threading.local()
_ROOT_THREAD_LOCKS = weakref.WeakValueDictionary()
_ROOT_THREAD_LOCKS_GUARD = threading.Lock()


@contextmanager
def mutation_lock(root):
    path = output_path(root, ".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    key = os.path.normcase(str(path))
    with _ROOT_THREAD_LOCKS_GUARD:
        local = _ROOT_THREAD_LOCKS.get(key)
        if local is None:
            local = threading.RLock()
            _ROOT_THREAD_LOCKS[key] = local
    # Local HTTP threads queue before attempting the cross-process lease. A
    # long local review must not be mistaken for a foreign process conflict.
    with local:
        depths = getattr(_LOCAL_LOCK, 'depths', None)
        if depths is None:
            depths = _LOCAL_LOCK.depths = {}
        if depths.get(key, 0):
            depths[key] += 1
            try:
                yield
            finally:
                depths[key] -= 1
            return
        import time
        descriptor = None
        for attempt in range(100):
            try:
                descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except FileExistsError:
                if attempt == 99:
                    raise ValueError("V2 preparation is busy; verify the other process stopped before removing work/v2/.lock.") from None
                time.sleep(0.04)
        depths[key] = 1
        try:
            with os.fdopen(descriptor, "w") as stream:
                stream.write(str(os.getpid()))
            yield
        finally:
            depths.pop(key, None)
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
