"""Real-file/CLI fixtures for synthetic-only Stage 7 transfer tests."""
import hashlib
import json
import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import stage6_support

REPO = Path(__file__).resolve().parents[1]
BATCH = stage6_support.BATCH
EVIDENCE = "SYNTHETIC ONLY Stage 7 QA; no real pilot, provider call, owner consent or external backup."


def file_states(root):
    return {path.relative_to(root).as_posix(): {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "size": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns}
            for path in sorted(root.rglob("*")) if path.is_file()}


def file_hashes(root):
    return {name: record["sha256"] for name, record in file_states(root).items()}


def command(root, *arguments, fault=None):
    entry = Path(__file__) if fault else REPO / "workflow.py"
    environment = os.environ.copy()
    environment["PYTHONIOENCODING"] = "utf-8"
    if fault:
        environment["FRAMZIA_STAGE7_COPY_FAULT"] = fault
    return subprocess.run([sys.executable, "-B", str(entry), "--root", str(root), "v2", *map(str, arguments)],
                          cwd=root, env=environment, capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)


def write_json(path, document):
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


@contextmanager
def named_editorial_fixture(batch):
    import stage4_support
    import stage5_support
    import test_v2_stage3

    # Preserved older fixture builders use module-level labels. Vary only
    # their synthetic data label; production code and fixture files stay intact.
    modules = (test_v2_stage3, stage4_support, stage5_support)
    previous = [module.BATCH for module in modules]
    fixture = stage5_support.EditorialFixture()
    try:
        for module in modules:
            module.BATCH = batch
        fixture.setUp()
        yield fixture
    finally:
        fixture.doCleanups()
        for module, original in zip(modules, previous):
            module.BATCH = original


def rebind_manifest(snapshot, manifest):
    from framzia.storage import digest_json

    manifest["workspace_fingerprint"] = digest_json({field: manifest[field] for field in ("files", "directories")})
    write_json(snapshot / "manifest.json", manifest)
    write_json(snapshot / "complete.json", {"schema_version": 2, "kind": "snapshot-completion", "manifest_hash": digest_json(manifest)})


def fault_entrypoint():
    sys.path.insert(0, str(REPO))
    import workflow

    if os.environ.get("FRAMZIA_STAGE7_COPY_FAULT") == "flush":
        def fail_copy_flush(descriptor):
            raise OSError("SYNTHETIC ONLY interrupted destination flush")

        os.fsync = fail_copy_flush
    elif os.environ.get("FRAMZIA_STAGE7_COPY_FAULT") == "source-change":
        original_fsync = os.fsync
        source = Path(sys.argv[sys.argv.index("--root") + 1]) / "inbox" / BATCH / "synthetic-0.png"

        def concurrent_edit_after_flush(descriptor):
            original_fsync(descriptor)
            os.fsync = original_fsync
            source.write_bytes(source.read_bytes() + b"SYNTHETIC ONLY concurrent editor")

        os.fsync = concurrent_edit_after_flush
    sys.argv[0] = str(REPO / "workflow.py")
    return workflow.main()


if __name__ == "__main__":
    raise SystemExit(fault_entrypoint())
