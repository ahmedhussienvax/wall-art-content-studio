"""Tests for Gate G1: N01, N03, N04, N08, N09, N10 safety, schema, and boundaries."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from framzia.storage import digest_json
from framzia.v2.automation_server import LocalReviewServer
from framzia.v2.blockers import ConflictError, InvalidInputError, WorkflowError
from framzia.v2.draft_leases import acquire_draft_lease
from framzia.v2.owner_setup import (
    apply_setup,
    load_setup_draft,
    preview_setup,
    save_setup_draft,
)
from framzia.v2.pilot import pilot_document
from framzia.v2.pilot_prep import prepare_pilot_evidence, record_pilot_acceptance
from framzia.v2.release import (
    build_release_manifest,
    scan_release_files,
    strict_json_loads,
    verify_release_manifest,
)
from framzia.v2.safe_io import (
    atomic_write_text,
    is_link_or_junction,
    safe_report_destination,
)
from stage6_support import ReviewHTTP


class GateG1Tests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="framzia-g1-test-")
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name) / "workspace"
        self.root.mkdir(parents=True)
        self.outside = Path(self.temp_dir.name) / "outside"
        self.outside.mkdir(parents=True)

    # -------------------------------------------------------------------------
    # N04: Output target preservation & atomic no-clobber at commit boundary
    # -------------------------------------------------------------------------
    def test_n04_atomic_no_clobber_protects_concurrent_sentinel(self):
        """Fresh report publication must not overwrite concurrently created file."""
        report_dest = self.outside / "concurrent_report.json"
        safe_path = safe_report_destination(self.root, report_dest)

        # Simulate concurrent creation of sentinel before writer runs
        safe_path.write_text("CONCURRENT SENTINEL", encoding="utf-8")

        # atomic_write_text with exclusive=True must refuse clobbering
        with self.assertRaises(FileExistsError):
            atomic_write_text(safe_path, json.dumps({"report": "data"}))

        # Sentinel content remains intact
        self.assertEqual(safe_path.read_text(encoding="utf-8"), "CONCURRENT SENTINEL")

    def test_n04_safe_destination_refuses_historical_baseline_under_tmp(self):
        """Historical baseline and reference paths under .tmp/ cannot be report destinations."""
        tmp_dir = self.root / ".tmp"
        baseline_dir = tmp_dir / "baseline"
        baseline_dir.mkdir(parents=True, exist_ok=True)
        baseline_file = baseline_dir / "baseline-record.json"
        baseline_file.write_text("HISTORICAL BASELINE", encoding="utf-8")

        # Even with allow_existing_scratch=True, safe_report_destination MUST refuse
        with self.assertRaises(ValueError) as ctx:
            safe_report_destination(self.root, baseline_file, allow_existing_scratch=True)
        self.assertIn("Historical baseline", str(ctx.exception))
        self.assertEqual(baseline_file.read_text(encoding="utf-8"), "HISTORICAL BASELINE")

    # -------------------------------------------------------------------------
    # N08: Manifest verification rejects ambiguous paths & directory junctions
    # -------------------------------------------------------------------------
    def test_n08_manifest_rejects_ambiguous_raw_paths(self):
        """Manifest paths with redundant slashes (docs//guide.md) must be rejected."""
        manifest = {
            "schema_version": 2,
            "kind": "release-manifest",
            "code_fingerprint": "a" * 64,
            "file_count": 1,
            "total_bytes": 10,
            "files": {
                "docs//guide.md": {"sha256": "b" * 64, "size": 10}
            }
        }
        manifest_file = self.outside / "bad_manifest.json"
        manifest_file.write_text(json.dumps(manifest), encoding="utf-8")

        report = verify_release_manifest(self.root, manifest_file)
        self.assertFalse(report["passed"])
        reasons = [m.get("reason", "") for m in report["mismatches"]]
        self.assertTrue(any("canonical" in r for r in reasons))

    def test_n08_manifest_rejects_boolean_size(self):
        """Manifest entries with boolean sizes must be rejected by strict typing."""
        test_file = self.root / "README.md"
        test_file.write_text("A", encoding="utf-8")
        manifest = {
            "schema_version": 2,
            "kind": "release-manifest",
            "code_fingerprint": "a" * 64,
            "file_count": 1,
            "total_bytes": 1,
            "files": {
                "README.md": {"sha256": "a" * 64, "size": True}
            }
        }
        manifest_file = self.outside / "bool_size_manifest.json"
        manifest_file.write_text(json.dumps(manifest), encoding="utf-8")

        report = verify_release_manifest(self.root, manifest_file)
        self.assertFalse(report["passed"])
        reasons = [m.get("reason", "") for m in report["mismatches"]]
        self.assertTrue(any("non-negative integer" in r for r in reasons))

    def test_n08_manifest_rejects_directory_junction_ancestor(self):
        """Manifest entry whose ancestor is a directory junction must be rejected."""
        docs_dir = self.root / "docs"
        docs_dir.mkdir(parents=True, exist_ok=True)
        real_file = docs_dir / "guide.md"
        real_file.write_text("# Guide", encoding="utf-8")

        tests_junction = self.root / "tests"
        has_junction = False
        try:
            import _winapi
            _winapi.CreateJunction(str(docs_dir), str(tests_junction))
            has_junction = True
        except Exception:
            try:
                os.symlink(str(docs_dir), str(tests_junction), target_is_directory=True)
                has_junction = True
            except Exception:
                pass

        if not has_junction:
            self.skipTest("Junction / symlink creation unavailable on host.")

        manifest = {
            "schema_version": 2,
            "kind": "release-manifest",
            "code_fingerprint": "a" * 64,
            "file_count": 1,
            "total_bytes": 7,
            "files": {
                "tests/guide.md": {"sha256": "b" * 64, "size": 7}
            }
        }
        manifest_file = self.outside / "junction_manifest.json"
        manifest_file.write_text(json.dumps(manifest), encoding="utf-8")

        report = verify_release_manifest(self.root, manifest_file)
        self.assertFalse(report["passed"])
        reasons = [m.get("reason", "") for m in report["mismatches"]]
        self.assertTrue(any("symlink or junction" in r for r in reasons))

    # -------------------------------------------------------------------------
    # N09: Error boundaries, schema validation & CLI workflow error formatting
    # -------------------------------------------------------------------------
    def test_n09_automation_server_validates_batch_type_and_envelope(self):
        """LocalReviewServer returns structured 400 for integer batch and unknown fields."""
        client = ReviewHTTP(self.root)
        try:
            # 1. Integer batch returns 400 with structured JSON, preserving server
            status, _, body = client.request("POST", "/api/action", {
                "action": "save-setup-draft",
                "batch": 42,
                "draft": {}
            })
            self.assertEqual(status, 400)
            self.assertFalse(body.get("ok"))
            self.assertEqual(body.get("code"), "invalid-request")

            # 2. Batch mismatch between draft and request returns 409
            status, _, body = client.request("POST", "/api/action", {
                "action": "save-setup-draft",
                "batch": "Batch_001",
                "draft": {"batch": "Batch_002", "notes": "mismatch"}
            })
            self.assertEqual(status, 409)
            self.assertEqual(body.get("code"), "conflict")
            self.assertEqual(body.get("diagnostic_code"), "BATCH_MISMATCH")

            # 3. Unknown action fields return 400
            status, _, body = client.request("POST", "/api/action", {
                "action": "save-setup-draft",
                "batch": "Batch_003",
                "draft": {"notes": "valid"},
                "unexpected_field": True
            })
            self.assertEqual(status, 400)
            self.assertEqual(body.get("code"), "invalid-request")
        finally:
            client.close()

    def test_n09_cli_workflow_error_formats_cleanly_without_traceback(self):
        """CLI v2 setup apply on unconfigured draft exits nonzero with no Python traceback."""
        cmd = [sys.executable, str(ROOT / "workflow.py"), "--root", str(self.root), "v2", "setup", "apply", "Batch_001"]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Workflow error:", proc.stderr)
        self.assertNotIn("Traceback (most recent call last):", proc.stderr)
        self.assertIn("MISSING_PREVIEW_AUTHORITY", proc.stderr)

    # -------------------------------------------------------------------------
    # N01: Prevent cross-batch dirty setup overwrite
    # -------------------------------------------------------------------------
    def test_n01_server_rejects_cross_batch_draft_save(self):
        """Server save_setup_draft refuses saving a draft envelope targeted to a different batch."""
        draft_b2 = {"batch": "Batch_002", "notes": "Batch 2 notes"}
        with self.assertRaises(ConflictError) as ctx:
            save_setup_draft(self.root, "Batch_001", draft_b2)
        self.assertEqual(ctx.exception.diagnostic_code, "BATCH_MISMATCH")

    # -------------------------------------------------------------------------
    # N03: Enforce ownership & exact save/apply revisions
    # -------------------------------------------------------------------------
    def test_n03_active_lease_refuses_save_even_when_token_omitted(self):
        """Saving a setup draft under an active foreign lease must refuse even if lease_token is omitted."""
        rel_path = "Batch_001/setup-draft.json"
        lease = acquire_draft_lease(self.root, rel_path, "sess-alice-123", "Owner Alice")
        self.assertEqual(lease.get("session_id"), "sess-alice-123")

        # Caller omitting lease_token must be REFUSED with ConflictError / MUTATION_LOCKED
        with self.assertRaises(ConflictError) as ctx:
            save_setup_draft(self.root, "Batch_001", {"notes": "Foreign write attempt"}, lease_token=None)
        self.assertEqual(ctx.exception.diagnostic_code, "MUTATION_LOCKED")

    def test_n03_apply_setup_requires_expected_fingerprint_from_preview(self):
        """apply_setup without expected_fingerprint must be refused."""
        with self.assertRaises(InvalidInputError) as ctx:
            apply_setup(self.root, "Batch_001", expected_fingerprint=None)
        self.assertEqual(ctx.exception.diagnostic_code, "MISSING_PREVIEW_AUTHORITY")

    def test_n03_apply_setup_rejects_stale_fingerprint_after_draft_change(self):
        """apply_setup with outdated fingerprint must be refused with STALE_PREVIEW."""
        save_setup_draft(self.root, "Batch_001", {
            "runtime": {
                "model": "provider/test-model",
                "usage_policy": "calls-only",
            }
        })
        preview = preview_setup(self.root, "Batch_001")
        preview_fp = preview["draft_fingerprint"]

        # Now mutate the draft after preview
        save_setup_draft(self.root, "Batch_001", {"notes": "Modified after preview"})

        # Attempting apply with old preview_fp must be refused
        with self.assertRaises(ConflictError) as ctx:
            apply_setup(self.root, "Batch_001", expected_fingerprint=preview_fp)
        self.assertEqual(ctx.exception.diagnostic_code, "STALE_PREVIEW")

    # -------------------------------------------------------------------------
    # N10: Pilot evidence job verification & schema compatibility
    # -------------------------------------------------------------------------
    def _seed_batch(self, batch_name):
        inbox = self.root / "inbox" / batch_name
        inbox.mkdir(parents=True, exist_ok=True)
        import io
        from PIL import Image
        img = Image.new("RGB", (64, 64), color="blue")
        buf = io.BytesIO()
        img.save(buf, format="JPEG")
        (inbox / "sample.jpg").write_bytes(buf.getvalue())
        from framzia.v2.registry import prepare
        prepare(self.root, batch_name)

    def test_n10_pilot_evidence_refuses_nonexistent_job_ids(self):
        """Pilot preparation must reject fictional or nonexistent job IDs."""
        self._seed_batch("Batch_001")
        self._seed_batch("Batch_002")
        b1_spec = {"batch": "Batch_001", "job_ids": ["FICTIONAL-JOB-SYNTHETIC-ONLY"]}
        b2_spec = {"batch": "Batch_002"}
        dest = self.outside / "pilot_evidence.json"

        with self.assertRaises(ValueError) as ctx:
            prepare_pilot_evidence(self.root, [b1_spec, b2_spec], dest, synthetic_only=True)
        self.assertIn("nonexistent, unrelated, or incomplete", str(ctx.exception))

    def test_n10_prepared_pilot_evidence_is_schema_compatible_with_pilot_document(self):
        """Prepared pilot evidence envelope must not include ready_for_acceptance inside evidence."""
        self._seed_batch("Batch_001")
        self._seed_batch("Batch_002")
        dest = self.outside / "valid_pilot_evidence.json"
        res = prepare_pilot_evidence(
            self.root,
            [{"batch": "Batch_001"}, {"batch": "Batch_002"}],
            dest,
            synthetic_only=True,
        )
        self.assertTrue(res["prepared"])
        self.assertFalse(res["ready_for_acceptance"])

        # Record acceptance with the exact expected scope hash
        accepted = record_pilot_acceptance(
            dest,
            res["scope_hash"],
            reviewer="Test Reviewer",
            evidence="SYNTHETIC ONLY acceptance test",
            reference="REF-TEST-001",
        )
        self.assertTrue(accepted["accepted"])

        # Now verify schema compatibility: reading via read_manifest should match pilot_document fields
        saved_doc = json.loads(dest.read_text(encoding="utf-8"))
        allowed_fields = {
            "schema_version", "kind", "synthetic_only", "workspace_fingerprint", "code_fingerprint",
            "operating_scope", "owner_acceptance", "batches", "snapshot", "restore", "handoffs", "content_hash"
        }
        self.assertEqual(set(saved_doc), allowed_fields)
        self.assertNotIn("ready_for_acceptance", saved_doc)


if __name__ == "__main__":
    unittest.main()
