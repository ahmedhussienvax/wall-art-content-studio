"""Reproducible local release manifest generation, verification and packaging (Tasks I14, C01, C02)."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import time

from ..storage import digest_json
from .safe_io import atomic_write_text, safe_report_destination
from .transfer_store import direct

ALLOWED_ROOT_FILES = {
    ".gitignore",
    "AGENTS.md",
    "CLAUDE.md",
    "START_HERE.md",
    "README.md",
    "SEO_STRATEGY.md",
    "USER_HANDBOOK.md",
    "VERIFICATION.md",
    "workflow.py",
    "start.cmd",
    "workflow_config.json",
    "requirements.txt",
    "requirements-dev.txt",
    "GLM_IMPLEMENTATION_BRIEF.md",
    "FRAMZIA_IMPROVEMENT_PLAN.md",
    "GLM_CORRECTION_BRIEF.md",
    "FRAMZIA_CORRECTION_PLAN.md",
}

ALLOWED_TOP_DIRECTORIES = {"framzia", "tests", "docs", "examples", "tools"}

FORBIDDEN_DIR_NAMES = {
    ".git",
    ".tmp",
    "inbox",
    "work",
    "exports",
    "backups",
    "snapshots",
    ".aws",
    ".ssh",
    ".claude",
    ".opencode",
    ".codex",
    ".mcp",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
}

EXCLUDED_DIRECTORIES = FORBIDDEN_DIR_NAMES

EXCLUDED_FILES = {
    ".workflow.lock",
    "workflow.lock",
    ".ds_store",
    "thumbs.db",
    ".env",
    "credentials.json",
    "auth.json",
    "secrets.json",
    "token.json",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    ".npmrc",
    ".netrc",
    ".pypirc",
    "owner_setup_inputs.md",
}

FORBIDDEN_EXTENSIONS = {
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".crt",
    ".cer",
    ".csv",
    ".log",
    ".pyc",
    ".pyo",
    ".tmp",
    ".lock",
    ".bak",
}

MEDIA_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".tif",
    ".tiff",
    ".gif",
    ".pdf",
    ".mp4",
}

RELEASE_CLEAN_PROCEDURE = [
    "1. git clone or extract release archive to a clean destination directory.",
    "2. python -m venv .venv",
    "3. On Windows: .venv\\Scripts\\activate | On POSIX: source .venv/bin/activate",
    "4. pip install -r requirements.txt -r requirements-dev.txt",
    "5. playwright install chromium (for browser UI smoke verification)",
    "6. python workflow.py v2 doctor",
    "7. python -m unittest discover -s tests -v",
]

RELEASE_PACKAGING_PROCEDURE = [
    "1. Run 'python workflow.py v2 baseline verify' to confirm protected data invariants.",
    "2. Run 'python workflow.py v2 release build' to generate the release manifest.",
    "3. Run 'python workflow.py v2 release verify' to confirm all release files match manifest.",
    "4. Package only tracked code, docs, tests, and configuration from the verified allowlist.",
    "5. Strictly exclude inbox/, work/, exports/, .tmp/, backups/, credentials, and user data.",
]

ROLLBACK_PROCEDURE = [
    "1. Never delete work/ or unapproved user drafts during a rollback.",
    "2. Restore code files from previous validated release manifest or git commit.",
    "3. Validate restored state with 'python workflow.py v2 baseline verify'.",
    "4. Run 'python workflow.py v2 doctor' to confirm local runtime health.",
]


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def is_forbidden_file(rel_parts):
    filename = rel_parts[-1].lower()
    posix_path = "/".join(rel_parts).lower()

    # Reject cloud/credential/tool directories at any depth
    for part in rel_parts[:-1]:
        part_lower = part.lower()
        if part_lower in FORBIDDEN_DIR_NAMES or part_lower.startswith(".env") or part_lower == ".git":
            return True, f"forbidden directory component '{part}'"

    # Reject excluded credential/runtime files at any depth
    if filename in EXCLUDED_FILES:
        return True, f"excluded credential/runtime file '{filename}'"

    # Reject credential / token / netrc / pypirc / npmrc files anywhere
    if any(filename.endswith(ext) for ext in (".npmrc", ".netrc", ".pypirc", ".key", ".pem", ".p12", ".pfx", ".crt", ".cer")):
        return True, f"credential or certificate file pattern '{filename}'"

    if filename == "token.json" or filename.endswith(".token.json"):
        return True, "token credentials file"

    # Reject environment files (allow only explicit example)
    if filename.startswith(".env") and filename != ".env.example":
        return True, "environment configuration file"

    # Reject secrets and credentials
    if any(keyword in filename for keyword in ("credential", "service-account", "service_account", "secret")):
        return True, "credential or secret file"

    if any(filename.startswith(prefix) for prefix in ("id_rsa", "id_ed25519", "id_ecdsa", "id_dsa")):
        return True, "private key file"

    ext = Path(filename).suffix.lower()
    if ext == ".csv":
        if posix_path == "examples/products.csv":
            return False, None
        return True, "csv files are excluded outside examples/products.csv"

    if ext in FORBIDDEN_EXTENSIONS:
        return True, f"forbidden extension '{ext}'"

    # Reject artwork/media files outside app assets
    if ext in MEDIA_EXTENSIONS and not posix_path.startswith("framzia/v2/app/"):
        return True, f"unapproved media file '{ext}'"

    return False, None


def release_candidates(root):
    """Visit only source membership roots, never excluded runtime/private trees."""
    for name in sorted(ALLOWED_ROOT_FILES):
        yield root / name
    for name in sorted(ALLOWED_TOP_DIRECTORIES):
        folder = root / name
        try:
            direct(folder)
        except ValueError:
            continue
        if not folder.is_dir():
            continue
        for directory, children, filenames in os.walk(folder, followlinks=False):
            children[:] = sorted(child for child in children
                if child.lower() not in FORBIDDEN_DIR_NAMES and not child.lower().startswith('.env')
                and not (Path(directory) / child).is_symlink() and not (Path(directory) / child).is_junction())
            for filename in sorted(filenames):
                yield Path(directory) / filename


def scan_release_files(root):
    root = direct(root)
    files = {}
    seen_lower = {}

    for path in sorted(release_candidates(root)):
        if not path.is_file():
            continue

        try:
            direct_path = direct(path)
        except ValueError:
            # Skip linked/junction/hardlinked paths
            continue

        rel_parts = path.relative_to(root).parts
        if not rel_parts:
            continue

        top = rel_parts[0]
        # Check allowlist
        if len(rel_parts) == 1:
            if top not in ALLOWED_ROOT_FILES:
                continue
        elif top in ALLOWED_TOP_DIRECTORIES:
            pass
        else:
            # Top-level directory is not allowed
            continue

        forbidden, reason = is_forbidden_file(rel_parts)
        if forbidden:
            continue

        rel_posix = path.relative_to(root).as_posix()
        posix_lower = rel_posix.lower()
        if posix_lower in seen_lower:
            raise ValueError(f"Case collision detected in release files: '{rel_posix}' collides with '{seen_lower[posix_lower]}'.")
        seen_lower[posix_lower] = rel_posix

        files[rel_posix] = {
            "sha256": file_sha256(direct_path),
            "size": direct_path.stat().st_size,
        }

    return files


def strict_json_loads(text: str):
    def check_pairs(pairs):
        seen = set()
        d = {}
        for k, v in pairs:
            if k in seen:
                raise ValueError(f"Duplicate key in JSON: {k}")
            seen.add(k)
            d[k] = v
        return d
    return json.loads(text, object_pairs_hook=check_pairs)


def build_release_manifest(root, output_file=None):
    root = direct(root)
    files = scan_release_files(root)
    code_fingerprint = digest_json(files)

    manifest = {
        "schema_version": 2,
        "kind": "release-manifest",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "code_fingerprint": code_fingerprint,
        "file_count": len(files),
        "total_bytes": sum(f["size"] for f in files.values()),
        "files": files,
        "procedure": {
            "clean_install": RELEASE_CLEAN_PROCEDURE,
            "packaging": RELEASE_PACKAGING_PROCEDURE,
            "rollback": ROLLBACK_PROCEDURE,
        },
    }

    default_manifest_target = root / ".tmp/release/release-manifest.json"
    is_custom = bool(output_file)
    target = safe_report_destination(
        root,
        output_file or default_manifest_target,
        allow_existing_scratch=(not is_custom),
    )
    atomic_write_text(
        target,
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        allow_overwrite=(not is_custom),
    )

    return manifest


def verify_release_manifest(root, manifest_path=None):
    root = direct(root)
    if manifest_path is None:
        manifest_path = root / ".tmp/release/release-manifest.json"

    manifest_file = Path(manifest_path).resolve()
    if not manifest_file.exists():
        raise FileNotFoundError(f"Release manifest file not found: {manifest_file}")

    manifest_raw = manifest_file.read_text(encoding="utf-8")
    manifest = strict_json_loads(manifest_raw)

    if manifest.get("schema_version") != 2 or manifest.get("kind") != "release-manifest":
        raise ValueError("Invalid release manifest document.")

    decl_count = manifest.get("file_count")
    decl_bytes = manifest.get("total_bytes")
    decl_fp = manifest.get("code_fingerprint")

    mismatches = []
    missing = []

    # Exclude boolean and negative counts/sizes
    if type(decl_count) is not int or decl_count < 0:
        mismatches.append({"path": "<manifest>", "reason": f"Invalid declared file_count: {decl_count}"})
    if type(decl_bytes) is not int or decl_bytes < 0:
        mismatches.append({"path": "<manifest>", "reason": f"Invalid declared total_bytes: {decl_bytes}"})
    if not isinstance(decl_fp, str) or len(decl_fp) != 64 or any(c not in "0123456789abcdef" for c in decl_fp):
        mismatches.append({"path": "<manifest>", "reason": f"Invalid declared code_fingerprint format: {decl_fp}"})

    files = manifest.get("files")
    if not isinstance(files, dict):
        raise ValueError("Manifest 'files' must be an object.")

    verified_inventory = {}

    from .safe_io import is_link_or_junction

    # Check for case alias collisions across manifest entries
    case_map = {}
    for p in files:
        if isinstance(p, str):
            low = p.lower()
            if low in case_map:
                mismatches.append({"path": p, "reason": f"Path case alias collision with '{case_map[low]}'."})
            else:
                case_map[low] = p

    for rel_posix, meta in files.items():
        if not isinstance(rel_posix, str) or not rel_posix:
            mismatches.append({"path": str(rel_posix), "reason": "Manifest entry path must be non-empty string."})
            continue

        # Reject path traversal, absolute, UNC, drive letter, ADS, duplicate slashes
        if (
            "\\" in rel_posix
            or "//" in rel_posix
            or rel_posix.startswith("/")
            or rel_posix.endswith("/")
            or ":" in rel_posix
            or "\x00" in rel_posix
            or str(PurePosixPath(rel_posix)) != rel_posix
        ):
            mismatches.append({"path": rel_posix, "reason": "Manifest entry path is not a canonical portable relative path."})
            continue

        raw_parts = rel_posix.split("/")
        if any(p in ("", ".", "..") for p in raw_parts):
            mismatches.append({"path": rel_posix, "reason": "Manifest entry attempts path traversal."})
            continue

        pure_parts = PurePosixPath(rel_posix).parts
        if not pure_parts or pure_parts[0] == ".." or any(p in ("..", ".") for p in pure_parts):
            mismatches.append({"path": rel_posix, "reason": "Manifest entry attempts path traversal."})
            continue

        # Allowlist containment check
        top = pure_parts[0]
        if len(pure_parts) == 1:
            if top not in ALLOWED_ROOT_FILES:
                mismatches.append({"path": rel_posix, "reason": f"Root file '{top}' is not in release allowlist."})
                continue
        elif top in ALLOWED_TOP_DIRECTORIES:
            pass
        else:
            mismatches.append({"path": rel_posix, "reason": f"Directory '{top}' is not in release allowlist."})
            continue

        forbidden, reason = is_forbidden_file(pure_parts)
        if forbidden:
            mismatches.append({
                "path": rel_posix,
                "reason": f"Manifest contains forbidden file: {reason}",
            })
            continue

        if not isinstance(meta, dict) or set(meta) != {"sha256", "size"}:
            mismatches.append({"path": rel_posix, "reason": "Malformed file metadata fields."})
            continue

        if type(meta["size"]) is not int or meta["size"] < 0:
            mismatches.append({"path": rel_posix, "reason": "File size must be a non-negative integer."})
            continue

        if type(meta["sha256"]) is not str or len(meta["sha256"]) != 64 or not all(c in "0123456789abcdef" for c in meta["sha256"].lower()):
            mismatches.append({"path": rel_posix, "reason": "File sha256 must be a 64-character lowercase hex string."})
            continue

        local_path = root / rel_posix
        try:
            resolved_local = local_path.resolve()
            if not resolved_local.is_relative_to(root):
                mismatches.append({"path": rel_posix, "reason": "Entry resolves outside workspace root."})
                continue
        except (ValueError, OSError):
            mismatches.append({"path": rel_posix, "reason": "Path resolution error."})
            continue

        if not local_path.exists():
            missing.append(rel_posix)
            continue

        if not local_path.is_file():
            mismatches.append({"path": rel_posix, "reason": "Entry is not a regular file."})
            continue

        # Check entry and all ancestors up to workspace root for symlinks/junctions
        has_junction_ancestor = False
        curr = local_path
        while curr != root and curr != curr.parent:
            if is_link_or_junction(curr):
                has_junction_ancestor = True
                break
            curr = curr.parent

        if has_junction_ancestor:
            mismatches.append({"path": rel_posix, "reason": "Entry or ancestor is a symlink or junction."})
            continue

        if local_path.stat().st_nlink > 1:
            mismatches.append({"path": rel_posix, "reason": "Entry is a hard-linked file."})
            continue

        actual_sha = file_sha256(local_path)
        actual_size = local_path.stat().st_size
        if actual_sha != meta["sha256"] or actual_size != meta["size"]:
            mismatches.append({
                "path": rel_posix,
                "expected_sha": meta["sha256"],
                "actual_sha": actual_sha,
                "expected_size": meta["size"],
                "actual_size": actual_size,
            })
        else:
            verified_inventory[rel_posix] = meta

    recomputed_fp = digest_json(verified_inventory)
    recomputed_count = len(files)
    recomputed_bytes = sum(meta["size"] for meta in files.values() if isinstance(meta, dict) and type(meta.get("size")) is int and type(meta.get("size")) is not bool)

    if decl_fp != recomputed_fp:
        mismatches.append({
            "path": "<manifest_code_fingerprint>",
            "expected_fingerprint": decl_fp,
            "actual_recomputed_fingerprint": recomputed_fp,
            "reason": "Declared code_fingerprint does not match recomputed inventory fingerprint.",
        })

    if decl_count != recomputed_count:
        mismatches.append({
            "path": "<manifest_file_count>",
            "expected_count": decl_count,
            "actual_recomputed_count": recomputed_count,
            "reason": "Declared file_count does not match manifest files count.",
        })

    if decl_bytes != recomputed_bytes:
        mismatches.append({
            "path": "<manifest_total_bytes>",
            "expected_bytes": decl_bytes,
            "actual_recomputed_bytes": recomputed_bytes,
            "reason": "Declared total_bytes does not match sum of file sizes.",
        })

    current_files = scan_release_files(root)
    added = [p for p in current_files if p not in files]

    passed = not (missing or mismatches or added)
    return {
        "passed": passed,
        "code_fingerprint": manifest.get("code_fingerprint"),
        "recomputed_fingerprint": recomputed_fp,
        "manifest_file_count": manifest.get("file_count"),
        "verified_file_count": len(files),
        "missing": missing,
        "mismatches": mismatches,
        "added": added,
    }


def stage_clean_source(destination_dir, repo_root=None):
    """Genuine source-only staging and verification outside workspace (Findings S03, T03)."""
    dest_path = Path(destination_dir).absolute()
    dest = direct(dest_path)
    repo = direct(Path(repo_root) if repo_root else Path(__file__).resolve().parents[2])
    print(f"Source workspace: {repo}")
    print(f"Target clean destination: {dest}")

    # T03: Reject existing directory, recursive cleanup is completely removed
    if dest.exists():
        raise ValueError(f"Clean release destination '{dest}' already exists. A new, non-existing disjoint directory is required.")

    # T03: Target must not be repo, nor inside repo, nor an ancestor containing repo
    if dest == repo:
        raise ValueError(f"Clean release destination '{dest}' cannot be the workspace root '{repo}'.")
    if dest.is_relative_to(repo):
        raise ValueError(f"Clean release destination '{dest}' cannot be inside workspace '{repo}'.")
    if repo.is_relative_to(dest):
        raise ValueError(f"Clean release destination '{dest}' cannot be an ancestor containing workspace '{repo}'.")

    # Destination cannot be filesystem root
    if dest == dest.parent:
        raise ValueError(f"Clean release destination cannot be filesystem root: '{dest}'.")

    # Parent must exist and be a directory
    if not dest.parent.is_dir():
        raise ValueError(f"Clean release destination parent must exist and be a directory: '{dest.parent}'.")

    # Destination or ancestors cannot be symlinks or junctions
    from .safe_io import is_link_or_junction
    for ancestor in [dest_path] + list(dest_path.parents):
        if is_link_or_junction(ancestor):
            raise ValueError(f"Clean release destination or ancestor cannot be a symlink or junction: {ancestor}")

    if not repo.is_dir():
        raise ValueError('Clean release source must be an existing direct directory.')
    release_inventory = scan_release_files(repo)
    if not release_inventory:
        raise ValueError('Clean release source has no canonical release files; no destination was created.')

    # Exclusive atomic creation: fails if created concurrently
    os.makedirs(dest, exist_ok=False)

    print(f"Canonical release membership: {len(release_inventory)} files")

    copied_count = 0
    copied_manifest = {}

    for rel_str, meta in release_inventory.items():
        src_file = direct(repo / rel_str)
        dst_file = dest / rel_str
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        direct(dst_file.parent)
        expected_source = src_file.lstat()
        copied_digest = hashlib.sha256()
        with src_file.open('rb') as source:
            source_state = os.fstat(source.fileno())
            if (not stat.S_ISREG(source_state.st_mode) or source_state.st_nlink != 1
                    or source_state.st_size != meta['size']
                    or (source_state.st_dev, source_state.st_ino) != (expected_source.st_dev, expected_source.st_ino)):
                raise ValueError(f'Source identity changed before copying {rel_str}.')
            with dst_file.open('xb') as target:
                while chunk := source.read(65536):
                    copied_digest.update(chunk)
                    target.write(chunk)
                target.flush()
                os.fsync(target.fileno())
                target_state = os.fstat(target.fileno())
                named_state = direct(dst_file).lstat()
                if (target_state.st_nlink != 1 or target_state.st_size != meta['size']
                        or (target_state.st_dev, target_state.st_ino) != (named_state.st_dev, named_state.st_ino)):
                    raise ValueError(f'Destination identity changed while copying {rel_str}.')
        dst_sha = copied_digest.hexdigest()
        if dst_sha != meta["sha256"]:
            raise ValueError(f"Hash mismatch copying {rel_str}: expected {meta['sha256']}, got {dst_sha}")
        copied_manifest[rel_str] = {
            "size": meta["size"],
            "sha256": dst_sha,
        }
        copied_count += 1

    print(f"Successfully copied {copied_count} canonical release files.")

    # Strict absence check for excluded files and directories
    EXCLUDED_CHECK_NAMES = [
        "OWNER_SETUP_INPUTS.md",
        "images_list - Sheet5.csv",
        "images_list - Sheet1.csv",
        ".tmp",
        "inbox",
        "work",
        "exports",
        ".git",
        "__pycache__",
    ]
    for check_name in EXCLUDED_CHECK_NAMES:
        found_paths = [p for p in dest.rglob(check_name) if not (dest / ".venv").exists() or not p.is_relative_to(dest / ".venv")]
        if found_paths:
            raise AssertionError(f"Excluded private/live artifact '{check_name}' leaked into clean source: {found_paths}")
        if (dest / check_name).exists() and check_name != ".venv":
            raise AssertionError(f"Excluded root artifact '{check_name}' leaked into clean source!")

    print("All excluded file and directory absence checks PASSED.")

    # Write staging verification receipt
    receipt = {
        "schema_version": 2,
        "kind": "clean-source-staging-receipt",
        "source_workspace": str(repo),
        "destination_root": str(dest),
        "copied_file_count": copied_count,
        "excluded_checks_passed": True,
        "manifest": copied_manifest,
    }
    receipt_file = dest / "clean_source_staging_receipt.json"
    with receipt_file.open('x', encoding='utf-8') as receipt_stream:
        json.dump(receipt, receipt_stream, indent=2)
    print(f"Clean staging complete. Receipt written to {receipt_file}")
    return dest
