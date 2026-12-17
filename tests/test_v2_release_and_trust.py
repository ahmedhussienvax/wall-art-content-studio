"""Tests for release packaging, reproducible manifest, and trust boundaries (Tasks I14 & I15)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from framzia.v2.release import (
    EXCLUDED_DIRECTORIES,
    EXCLUDED_FILES,
    build_release_manifest,
    scan_release_files,
    verify_release_manifest,
)
from framzia.v2.store import decoded_document, output_path, rooted_path


class ReleaseAndTrustTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[1]

    def test_release_manifest_build_and_verify(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            manifest_file = Path(tmpdir) / "release-manifest.json"
            manifest = build_release_manifest(self.root, output_file=manifest_file)

            self.assertEqual(manifest["schema_version"], 2)
            self.assertEqual(manifest["kind"], "release-manifest")
            self.assertGreater(manifest["file_count"], 50)
            self.assertIn("procedure", manifest)
            self.assertIn("clean_install", manifest["procedure"])
            self.assertIn("packaging", manifest["procedure"])
            self.assertIn("rollback", manifest["procedure"])

            # Verify manifest matches workspace
            verification = verify_release_manifest(self.root, manifest_path=manifest_file)
            self.assertTrue(verification["passed"], f"Verification failed: {verification}")
            self.assertEqual(verification["missing"], [])
            self.assertEqual(verification["mismatches"], [])

    def test_release_excludes_private_and_transient_data(self):
        files = scan_release_files(self.root)
        for filepath in files:
            parts = Path(filepath).parts
            for excluded_dir in EXCLUDED_DIRECTORIES:
                self.assertNotIn(excluded_dir, parts[:-1], f"Excluded directory found in release: {filepath}")
            self.assertNotIn(parts[-1], EXCLUDED_FILES, f"Excluded file found in release: {filepath}")
            self.assertFalse(parts[-1].startswith((".env", ".v2-")), f"Sensitive file in release: {filepath}")
            self.assertFalse(parts[-1].endswith(".pyc"), f"Compiled bytecode in release: {filepath}")

    def test_trust_boundary_duplicate_json_keys_rejected(self):
        duplicate_json = b'{"key": 1, "key": 2}'
        with self.assertRaises(ValueError) as ctx:
            decoded_document(duplicate_json, "test_duplicate")
        self.assertIn("Duplicate JSON key", str(ctx.exception))

    def test_trust_boundary_non_finite_numbers_rejected(self):
        for bad_val in (b'{"val": NaN}', b'{"val": Infinity}', b'{"val": -Infinity}'):
            with self.subTest(bad_val=bad_val):
                with self.assertRaises(ValueError):
                    decoded_document(bad_val, "test_non_finite")

    def test_trust_boundary_path_traversal_escapes_rejected(self):
        for invalid_path in ("../outside.json", "C:/escaped.json", "\\\\network\\share.json", "dir/../../escape.json"):
            with self.subTest(invalid_path=invalid_path):
                with self.assertRaises(ValueError):
                    rooted_path(self.root, invalid_path)
                with self.assertRaises(ValueError):
                    output_path(self.root, invalid_path)


if __name__ == "__main__":
    unittest.main()
