"""Negative reproducer and regression tests for Gate P1 (F01 Backend, F02, F03, F06)."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).parent))

from framzia.storage import digest_json
from framzia.v2.automation_server import LocalReviewServer
from framzia.v2.blockers import ConflictError, InvalidInputError
from framzia.v2.draft_leases import acquire_draft_lease
from framzia.v2.owner_setup import (
    apply_setup,
    load_setup_draft,
    preview_setup,
    save_setup_draft,
)
from framzia.v2.release import (
    build_release_manifest,
    is_forbidden_file,
    scan_release_files,
    strict_json_loads,
    verify_release_manifest,
)
from framzia.v2.safe_io import (
    atomic_write_text,
    is_link_or_junction,
    safe_report_destination,
)


class GateP1SafetyAndBoundariesTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="framzia-p1-test-")
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name) / "workspace"
        self.root.mkdir(parents=True)
        self.outside = Path(self.temp_dir.name) / "outside"
        self.outside.mkdir(parents=True)

    # -------------------------------------------------------------------------
    # F03: Safe report destination, lexical inspection & collision safety
    # -------------------------------------------------------------------------
    def test_f03_lexical_path_inspection_rejects_junction_under_tmp(self):
        """A Windows junction under .tmp/ pointing outside must be rejected before resolution."""
        tmp_dir = self.root / ".tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        junction_path = tmp_dir / "external_junction"
        
        # Create a directory junction pointing to self.outside
        has_junction = False
        try:
            import _winapi
            _winapi.CreateJunction(str(self.outside), str(junction_path))
            has_junction = True
        except Exception:
            try:
                os.symlink(str(self.outside), str(junction_path), target_is_directory=True)
                has_junction = True
            except Exception:
                pass

        if not has_junction:
            self.skipTest("Junction / symlink creation unavailable on this host.")

        # Attempting to use a destination under the junction must be refused
        dest_under_junction = junction_path / "report.json"
        with self.assertRaises(ValueError) as ctx:
            safe_report_destination(self.root, dest_under_junction)
        self.assertIn("cannot be a symlink or junction", str(ctx.exception))

    def test_f03_refuses_existing_external_destination_by_default(self):
        """External report destination must not overwrite existing target by default."""
        existing_victim = self.outside / "existing_victim.json"
        existing_victim.write_text("VICTIM ORIGINAL CONTENT", encoding="utf-8")

        with self.assertRaises(ValueError) as ctx:
            safe_report_destination(self.root, existing_victim, allow_existing_external=False)
        self.assertIn("External report destination already exists", str(ctx.exception))
        self.assertEqual(existing_victim.read_text(encoding="utf-8"), "VICTIM ORIGINAL CONTENT")

        # Non-existing external destination is accepted
        fresh_external = self.outside / "fresh_report.json"
        resolved = safe_report_destination(self.root, fresh_external)
        self.assertEqual(resolved, fresh_external.resolve())

    def test_f03_refuses_existing_scratch_destination_when_disallowed(self):
        """In-workspace scratch destination refuses existing file when allow_existing_scratch=False."""
        scratch = self.root / ".tmp" / "scratch.json"
        scratch.parent.mkdir(parents=True, exist_ok=True)
        scratch.write_text("SCRATCH CONTENT", encoding="utf-8")

        with self.assertRaises(ValueError) as ctx:
            safe_report_destination(self.root, scratch, allow_existing_scratch=False)
        self.assertIn("Report destination already exists", str(ctx.exception))

        # When allow_existing_scratch=True, it succeeds
        resolved = safe_report_destination(self.root, scratch, allow_existing_scratch=True)
        self.assertEqual(resolved, scratch.resolve())

    def test_f03_atomic_write_text_exclusive_mode(self):
        """atomic_write_text with exclusive=True refuses collision with existing file."""
        target = self.root / ".tmp" / "exclusive_target.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("FIRST WRITE", encoding="utf-8")

        with self.assertRaises(FileExistsError):
            atomic_write_text(target, "COLLIDING WRITE", exclusive=True)

        self.assertEqual(target.read_text(encoding="utf-8"), "FIRST WRITE")

    # -------------------------------------------------------------------------
    # F02: Release policy & manifest verification boundary
    # -------------------------------------------------------------------------
    def test_f02_release_excludes_nested_credentials_at_every_depth(self):
        """Nested token.json, .npmrc, .netrc, .pypirc, keys must be excluded at all depths."""
        for path_parts in (
            ("docs", "token.json"),
            ("docs", ".npmrc"),
            ("framzia", ".netrc"),
            ("tests", ".pypirc"),
            ("framzia", "v2", "secret.key"),
            ("docs", "nested", "cert.pem"),
            ("tests", "fixtures", "credentials.json"),
        ):
            forbidden, reason = is_forbidden_file(path_parts)
            self.assertTrue(forbidden, f"File {path_parts} should be forbidden but was admitted! Reason: {reason}")

    def test_f02_release_admits_public_examples(self):
        """examples/products.csv and examples/owner_setup_worksheet.md must be admitted."""
        forbidden_csv, _ = is_forbidden_file(("examples", "products.csv"))
        self.assertFalse(forbidden_csv, "examples/products.csv should be admitted into release.")

        forbidden_ws, _ = is_forbidden_file(("examples", "owner_setup_worksheet.md"))
        self.assertFalse(forbidden_ws, "examples/owner_setup_worksheet.md should be admitted into release.")

        # Other CSVs must remain forbidden
        forbidden_other_csv, _ = is_forbidden_file(("docs", "catalog.csv"))
        self.assertTrue(forbidden_other_csv, "Non-example CSV must remain forbidden.")

    def test_f02_verify_release_manifest_rejects_path_traversal(self):
        """Manifest containing ../outside.txt must be rejected before reading outside bytes."""
        manifest_path = self.root / ".tmp" / "release" / "traversal_manifest.json"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)

        # Create outside synthetic file
        outside_file = self.outside / "outside.txt"
        outside_file.write_text("OUTSIDE SECRET BYTES", encoding="utf-8")

        manifest = {
            "schema_version": 2,
            "kind": "release-manifest",
            "created_at": "2026-10-24T00:00:00Z",
            "code_fingerprint": "a" * 64,
            "file_count": 1,
            "total_bytes": 10,
            "files": {
                "../outside.txt": {"sha256": "b" * 64, "size": 10},
            },
        }
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

        verify_res = verify_release_manifest(self.root, manifest_path=manifest_path)
        self.assertFalse(verify_res["passed"])
        self.assertTrue(any("../outside.txt" in str(m) for m in verify_res["mismatches"]))

    def test_f02_verify_release_manifest_rejects_zero_fingerprint_and_negative_counts(self):
        """Manifest with 64 zeroes as fingerprint or negative/boolean count must fail verification."""
        manifest_path = self.root / ".tmp" / "release" / "bad_manifest.json"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)

        # Valid dummy root file
        (self.root / "README.md").write_text("# Framzia", encoding="utf-8")

        manifest = {
            "schema_version": 2,
            "kind": "release-manifest",
            "created_at": "2026-10-24T00:00:00Z",
            "code_fingerprint": "0" * 64,  # Fictional zeroes
            "file_count": -1,              # Negative count
            "total_bytes": 100,
            "files": {
                "README.md": {"sha256": "c" * 64, "size": 9},
            },
        }
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

        verify_res = verify_release_manifest(self.root, manifest_path=manifest_path)
        self.assertFalse(verify_res["passed"])
        self.assertTrue(any("file_count" in str(m) or "fingerprint" in str(m) for m in verify_res["mismatches"]))

    def test_f02_strict_json_loads_rejects_duplicate_keys(self):
        """strict_json_loads must reject duplicate keys in JSON manifest."""
        duplicate_json = '{"a": 1, "a": 2}'
        with self.assertRaises(ValueError) as ctx:
            strict_json_loads(duplicate_json)
        self.assertIn("Duplicate key", str(ctx.exception))

    # -------------------------------------------------------------------------
    # F06: HTTP error boundary serialization
    # -------------------------------------------------------------------------
    def test_f06_http_error_boundary_returns_structured_json_on_invalid_input(self):
        """LocalReviewServer returns structured JSON 400 for InvalidInputError, preserving socket."""
        from stage6_support import ReviewHTTP
        client = ReviewHTTP(self.root)
        self.addCleanup(client.close)

        payload = {
            "action": "save-setup-draft",
            "batch": "Batch_001",
            "draft": {
                "schema_version": 2,
                "kind": "owner-setup-draft",
                "batch": "Batch_001",
                "runtime": {
                    "model": "invalid model with spaces",  # Invalid model format
                    "usage_policy": "calls-only",
                },
            },
        }

        status, _, body = client.request("POST", "/api/action", payload)
        self.assertEqual(status, 400)
        self.assertFalse(body.get("ok"))
        self.assertEqual(body.get("status"), 400)
        self.assertEqual(body.get("code"), "invalid-request")
        self.assertEqual(body.get("diagnostic_code"), "INVALID_INPUT")
        self.assertEqual(body.get("actor"), "owner")
        self.assertIn("remedy", body)

        # Confirm server is still usable after error
        status_ok, _, session = client.request("GET", "/api/session")
        self.assertEqual(status_ok, 200)
        self.assertIn("csrf_token", session)

    # -------------------------------------------------------------------------
    # F01 Backend: Non-destructive saves, draft fingerprint & lease integration
    # -------------------------------------------------------------------------
    def test_f01_backend_preserves_limits_paths_notes_on_partial_save(self):
        """Saving a partial draft patch preserves untouched limits, paths, and notes."""
        batch = "Batch_001"
        # 1. Initialize draft with non-default allowance and inputs
        initial_draft = load_setup_draft(self.root, batch)
        initial_draft["runtime"]["limits"]["max_calls"] = 3
        initial_draft["paths"]["product_photos"] = "inbox/Batch_001/photos"
        initial_draft["notes"] = "Crucial owner notes"
        save_res = save_setup_draft(self.root, batch, initial_draft)
        initial_fp = save_res["fingerprint"]

        # 2. Save partial patch updating only timeout in limits
        patch = {
            "runtime": {
                "limits": {
                    "timeout": 45,
                },
            },
        }
        update_res = save_setup_draft(self.root, batch, patch, expected_fingerprint=initial_fp)
        new_fp = update_res["fingerprint"]
        self.assertNotEqual(initial_fp, new_fp)

        # 3. Reload draft and verify untouched fields are preserved
        reloaded = load_setup_draft(self.root, batch)
        self.assertEqual(reloaded["runtime"]["limits"]["timeout"], 45)
        self.assertEqual(reloaded["runtime"]["limits"]["max_calls"], 3, "max_calls was reset!")
        self.assertEqual(reloaded["paths"]["product_photos"], "inbox/Batch_001/photos", "path was wiped!")
        self.assertEqual(reloaded["notes"], "Crucial owner notes", "notes were erased!")

    def test_f01_backend_expected_fingerprint_conflict(self):
        """Saving with stale expected_fingerprint raises ConflictError."""
        batch = "Batch_001"
        res1 = save_setup_draft(self.root, batch, {"notes": "Version 1"})
        fp1 = res1["fingerprint"]

        # Intervening edit
        res2 = save_setup_draft(self.root, batch, {"notes": "Version 2"})
        fp2 = res2["fingerprint"]

        # Stale save expecting fp1 must raise ConflictError
        with self.assertRaises(ConflictError) as ctx:
            save_setup_draft(self.root, batch, {"notes": "Stale Version 3"}, expected_fingerprint=fp1)
        self.assertEqual(ctx.exception.status, 409)

    def test_f01_backend_preview_and_apply_fingerprint_invalidation(self):
        """apply_setup requires expected_fingerprint and rejects if draft was modified after preview."""
        batch = "Batch_001"
        # Configure valid draft
        save_setup_draft(self.root, batch, {
            "runtime": {
                "model": "opencode/glm-4.7",
                "usage_policy": "calls-only",
            },
        })

        preview = preview_setup(self.root, batch)
        self.assertTrue(preview["ready_to_apply"])
        draft_fp = preview["draft_fingerprint"]

        # Intervening edit modifies draft after preview
        save_setup_draft(self.root, batch, {"notes": "Intervening modification"})

        # Apply with stale preview fingerprint must fail
        with self.assertRaises(ConflictError) as ctx:
            apply_setup(self.root, batch, expected_fingerprint=draft_fp)
        self.assertEqual(ctx.exception.diagnostic_code, "STALE_PREVIEW")

        # Fresh preview & apply succeeds, leaving execution disabled
        fresh_preview = preview_setup(self.root, batch)
        fresh_fp = fresh_preview["draft_fingerprint"]
        applied = apply_setup(self.root, batch, expected_fingerprint=fresh_fp)
        self.assertTrue(applied["ok"])
        self.assertFalse(applied["enabled"], "Execution must remain disabled by default!")


if __name__ == "__main__":
    unittest.main()
