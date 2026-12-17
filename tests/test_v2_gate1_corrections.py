"""Negative reproducer and regression tests for Gate G1 (C01, C02, C03)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import stage6_support
import stage7_support as support
from framzia.storage import digest_json
from framzia.v2.baseline import record_baseline
from framzia.v2.benchmark import run_status_benchmark
from framzia.v2.pilot_prep import prepare_pilot_evidence, record_pilot_acceptance
from framzia.v2.release import (
    build_release_manifest,
    scan_release_files,
    verify_release_manifest,
)
from framzia.v2.safe_io import safe_report_destination


class Gate1CorrectionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="framzia-g1-test-")
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name) / "workspace"
        self.root.mkdir(parents=True)
        self.outside = Path(self.temp_dir.name) / "outside"
        self.outside.mkdir(parents=True)

    # -------------------------------------------------------------------------
    # C01: Release exclusions & strict allowlist
    # -------------------------------------------------------------------------
    def test_c01_release_strictly_excludes_credentials_and_private_files(self):
        # Create standard allowed files
        (self.root / "workflow.py").write_text("# main entry", encoding="utf-8")
        (self.root / "README.md").write_text("# Framzia", encoding="utf-8")
        framzia_pkg = self.root / "framzia" / "v2"
        framzia_pkg.mkdir(parents=True)
        (framzia_pkg / "__init__.py").write_text("", encoding="utf-8")
        (framzia_pkg / "core.py").write_text("# core", encoding="utf-8")
        tests_dir = self.root / "tests"
        tests_dir.mkdir(parents=True)
        (tests_dir / "test_sample.py").write_text("# test", encoding="utf-8")

        # Seed realistic private and forbidden files
        private_seeds = [
            self.root / ".aws" / "credentials",
            self.root / ".ssh" / "id_ed25519",
            self.root / ".ssh" / "id_rsa",
            self.root / "service-account-demo.json",
            self.root / "private.pem",
            self.root / "cert.key",
            self.root / "auth.json",
            self.root / "credentials.json",
            self.root / "OWNER_SETUP_INPUTS.md",
            self.root / "catalog.csv",
            self.root / ".env",
            self.root / ".env.local",
            self.root / "framzia" / ".env.production",
            self.root / "inbox" / "Batch_001" / "photo.png",
            self.root / "work" / "v2" / "state.json",
            self.root / "exports" / "final.html",
            self.root / ".tmp" / "scratch.txt",
            self.root / "artwork.png",
        ]

        for p in private_seeds:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("CONFIDENTIAL SECRET PAYLOAD", encoding="utf-8")

        # Scan release files
        scanned = scan_release_files(self.root)

        # None of the private files must be in scanned
        for p in private_seeds:
            rel = p.relative_to(self.root).as_posix()
            self.assertNotIn(
                rel,
                scanned,
                f"C01 failure: private/credential file '{rel}' was admitted into release inventory!",
            )

        # Build manifest and verify it does not contain private files
        manifest_path = self.root / ".tmp/release/manifest.json"
        manifest = build_release_manifest(self.root, output_file=manifest_path)
        for p in private_seeds:
            rel = p.relative_to(self.root).as_posix()
            self.assertNotIn(rel, manifest["files"])

        # Verification must pass
        verify_result = verify_release_manifest(self.root, manifest_path=manifest_path)
        self.assertTrue(verify_result["passed"])

        # If a manifest is tampered to inject a credential file, verify must fail
        manifest["files"][".ssh/id_ed25519"] = {"sha256": "0" * 64, "size": 100}
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        tampered_verify = verify_release_manifest(self.root, manifest_path=manifest_path)
        self.assertFalse(tampered_verify["passed"])
        self.assertTrue(any(m.get("path") == ".ssh/id_ed25519" for m in tampered_verify["mismatches"]))

    # -------------------------------------------------------------------------
    # C02: Safe report destinations
    # -------------------------------------------------------------------------
    def test_c02_refuses_destinations_targeting_protected_and_source_paths(self):
        # Create protected and source files
        protected_file = self.root / "work" / "canonical.txt"
        protected_file.parent.mkdir(parents=True, exist_ok=True)
        protected_content = "ORIGINAL CANONICAL PROTECTED BYTES"
        protected_file.write_text(protected_content, encoding="utf-8")

        source_file = self.root / "framzia" / "v2" / "baseline.py"
        source_file.parent.mkdir(parents=True, exist_ok=True)
        source_content = "# ORIGINAL SOURCE CODE BYTES"
        source_file.write_text(source_content, encoding="utf-8")

        # 1. safe_report_destination directly rejects in-workspace non-scratch paths
        with self.assertRaises(ValueError) as ctx:
            safe_report_destination(self.root, protected_file)
        self.assertIn("must be inside '.tmp/'", str(ctx.exception))
        self.assertEqual(protected_file.read_text(encoding="utf-8"), protected_content)

        with self.assertRaises(ValueError) as ctx:
            safe_report_destination(self.root, source_file)
        self.assertIn("must be inside '.tmp/'", str(ctx.exception))
        self.assertEqual(source_file.read_text(encoding="utf-8"), source_content)

        # 2. record_baseline refuses to overwrite protected file
        with self.assertRaises(ValueError):
            record_baseline(self.root, output_path=protected_file)
        self.assertEqual(protected_file.read_text(encoding="utf-8"), protected_content)

        # 3. build_release_manifest refuses to overwrite source file
        with self.assertRaises(ValueError):
            build_release_manifest(self.root, output_file=source_file)
        self.assertEqual(source_file.read_text(encoding="utf-8"), source_content)

        # 4. run_status_benchmark refuses protected destination
        with self.assertRaises(ValueError):
            run_status_benchmark(self.root, batch="synthetic", output_file=protected_file)
        self.assertEqual(protected_file.read_text(encoding="utf-8"), protected_content)

        # 5. prepare_pilot_evidence refuses in-workspace destination
        with self.assertRaises(ValueError):
            prepare_pilot_evidence(self.root, ["batch1", "batch2"], destination_path=protected_file)
        self.assertEqual(protected_file.read_text(encoding="utf-8"), protected_content)

    def test_c02_allows_scratch_and_external_safe_destinations(self):
        scratch_dest = self.root / ".tmp" / "reports" / "run-01.json"
        dest = safe_report_destination(self.root, scratch_dest)
        self.assertEqual(dest, scratch_dest.resolve())

        external_dest = self.outside / "reports" / "external-run.json"
        dest = safe_report_destination(self.root, external_dest)
        self.assertEqual(dest, external_dest.resolve())

    # -------------------------------------------------------------------------
    # C03: Scope hash binding in pilot acceptance
    # -------------------------------------------------------------------------
    def test_c03_pilot_acceptance_requires_and_enforces_expected_scope_hash(self):
        draft_path = self.outside / "pilot-scope-draft.json"
        from PIL import Image
        for b in ("batch-alpha", "batch-beta"):
            folder = self.root / "inbox" / b
            folder.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (32, 32), "blue").save(folder / "img.png")

        batch_specs = [
            {
                "batch": "batch-alpha",
                "candidate_id": "cand-01",
                "template_id": "templ-01",
                "readiness_fingerprint": "1" * 64,
                "job_ids": [],
            },
            {
                "batch": "batch-beta",
                "candidate_id": "cand-02",
                "template_id": "templ-01",
                "readiness_fingerprint": "2" * 64,
                "job_ids": [],
            },
        ]

        # Prepare initial draft under scope A
        prep_a = prepare_pilot_evidence(
            self.root,
            batch_specs,
            draft_path,
            description="Operating Scope A - Original Review",
            synthetic_only=True,
        )
        scope_hash_a = prep_a["scope_hash"]
        self.assertEqual(len(scope_hash_a), 64)

        # Regenerate draft under scope B (simulating modification/re-planning)
        prep_b = prepare_pilot_evidence(
            self.root,
            batch_specs,
            draft_path,
            description="Operating Scope B - Regenerated Modification",
            synthetic_only=True,
            allow_overwrite=True,
        )
        scope_hash_b = prep_b["scope_hash"]
        self.assertNotEqual(scope_hash_a, scope_hash_b)

        # Attempt to accept scope B passing old expected hash A -> MUST be rejected!
        with self.assertRaises(ValueError) as ctx:
            record_pilot_acceptance(
                draft_path,
                expected_scope_hash=scope_hash_a,
                reviewer="Lead Reviewer",
                evidence="Approved for Scope A",
                reference="REF-01",
            )
        self.assertIn("Operating scope hash mismatch", str(ctx.exception))

        # Attempt to accept with empty/invalid hash -> MUST be rejected!
        with self.assertRaises(ValueError):
            record_pilot_acceptance(
                draft_path,
                expected_scope_hash="",
                reviewer="Lead Reviewer",
                evidence="Approved",
                reference="REF-01",
            )

        # Accepting with exact matching expected hash B succeeds
        accepted = record_pilot_acceptance(
            draft_path,
            expected_scope_hash=scope_hash_b,
            reviewer="Lead Reviewer",
            evidence="Approved for Scope B",
            reference="REF-02",
        )
        self.assertTrue(accepted["accepted"])
        self.assertEqual(accepted["scope_hash"], scope_hash_b)


if __name__ == "__main__":
    unittest.main()
