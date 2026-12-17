"""Unit tests for repeatable baseline, protected data preservation, and tampering detection."""
import json
from pathlib import Path
import tempfile
import unittest

from framzia.v2.baseline import (
    code_inventory,
    compare_protected_data,
    environment_info,
    protected_data_inventory,
    record_baseline,
)
from framzia.v2.transfer_store import direct


class V2BaselineTests(unittest.TestCase):
    def setUp(self):
        self.repo = Path(__file__).resolve().parents[1]

    def test_environment_info(self):
        info = environment_info()
        self.assertIn("python_version", info)
        self.assertIn("platform", info)
        self.assertIn("pillow_version", info)
        self.assertIsNotNone(info["pillow_version"])

    def test_code_and_protected_inventories_scan(self):
        code = code_inventory(self.repo)
        self.assertGreater(code["file_count"], 10)
        self.assertIn("workflow.py", code["files"])
        self.assertIn("framzia/v2/baseline.py", code["files"])

        with tempfile.TemporaryDirectory(prefix="framzia-baseline-inv-") as temp_dir:
            ws = Path(temp_dir)
            (ws / "inbox" / "batch1").mkdir(parents=True)
            (ws / "inbox" / "batch1" / "art.png").write_bytes(b"data")
            (ws / "work" / "batch1").mkdir(parents=True)
            (ws / "work" / "batch1" / "doc.json").write_bytes(b"{}")
            (ws / "exports" / "batch1").mkdir(parents=True)
            (ws / "exports" / "batch1" / "index.html").write_bytes(b"")
            (ws / "docs" / "v2").mkdir(parents=True)
            (ws / "docs" / "v2" / "INSTALLATION-test.json").write_bytes(b"{}")

            protected = protected_data_inventory(ws)
            self.assertEqual(protected["file_count"], 4)
            self.assertIn("inbox/batch1/art.png", protected["files"])
            self.assertIn("work/batch1/doc.json", protected["files"])
            self.assertIn("exports/batch1/index.html", protected["files"])
            self.assertIn("docs/v2/INSTALLATION-test.json", protected["files"])

    def test_record_and_verify_no_change_reports_passed(self):
        with tempfile.TemporaryDirectory(prefix="framzia-baseline-test-") as temp_dir:
            temp_root = Path(temp_dir)
            ws = temp_root / "workspace"
            ws.mkdir()
            (ws / "inbox" / "b1").mkdir(parents=True)
            (ws / "inbox" / "b1" / "art.png").write_bytes(b"art")
            (ws / "work" / "b1").mkdir(parents=True)
            (ws / "work" / "b1" / "doc.json").write_bytes(b"{}")
            (ws / "docs" / "v2").mkdir(parents=True)
            (ws / "docs" / "v2" / "INSTALLATION-test.json").write_bytes(b"{}")

            baseline_file = temp_root / "baseline-record.json"
            record, path = record_baseline(ws, output_path=baseline_file)
            self.assertTrue(Path(path).is_file())
            self.assertEqual(record["schema_version"], 2)
            self.assertEqual(record["kind"], "implementation-baseline")

            comparison = compare_protected_data(ws, baseline_file)
            self.assertTrue(comparison["passed"])
            self.assertEqual(comparison["modified"], [])
            self.assertEqual(comparison["deleted"], [])
            self.assertEqual(comparison["added"], [])
            self.assertEqual(comparison["baseline_fingerprint"], comparison["current_fingerprint"])

    def test_synthetic_tampering_is_detected(self):
        # Create an isolated synthetic workspace to verify tampering detection
        with tempfile.TemporaryDirectory(prefix="framzia-synthetic-ws-") as temp_dir:
            ws = Path(temp_dir)
            (ws / "inbox" / "batch-test").mkdir(parents=True)
            (ws / "inbox" / "batch-test" / "art-1.png").write_bytes(b"SYNTHETIC ORIGINAL 1")
            (ws / "inbox" / "batch-test" / "art-2.png").write_bytes(b"SYNTHETIC ORIGINAL 2")

            (ws / "work" / "batch-test").mkdir(parents=True)
            (ws / "work" / "batch-test" / "record.json").write_bytes(b'{"status": "SYNTHETIC TEST"}')

            (ws / "exports" / "batch-test").mkdir(parents=True)
            (ws / "exports" / "batch-test" / "index.html").write_bytes(b"<html>SYNTHETIC EXPORT</html>")

            (ws / "docs" / "v2").mkdir(parents=True)
            (ws / "docs" / "v2" / "INSTALLATION-2026-09-29.json").write_bytes(b'{"receipt": "SYNTHETIC"}')

            (ws / ".tmp").mkdir(parents=True)
            baseline_file = ws / ".tmp" / "baseline.json"
            record, _ = record_baseline(ws, output_path=baseline_file)

            # 1. Clean check passes
            cmp_clean = compare_protected_data(ws, baseline_file)
            self.assertTrue(cmp_clean["passed"])

            # 2. Tampering test: modify an original inbox file
            target = ws / "inbox" / "batch-test" / "art-1.png"
            target.write_bytes(b"TAMPERED BYTES")
            cmp_modified = compare_protected_data(ws, baseline_file)
            self.assertFalse(cmp_modified["passed"])
            self.assertEqual(len(cmp_modified["modified"]), 1)
            self.assertEqual(cmp_modified["modified"][0]["path"], "inbox/batch-test/art-1.png")

            # Restore original bytes
            target.write_bytes(b"SYNTHETIC ORIGINAL 1")
            self.assertTrue(compare_protected_data(ws, baseline_file)["passed"])

            # 3. Tampering test: delete a canonical record
            work_file = ws / "work" / "batch-test" / "record.json"
            work_file.unlink()
            cmp_deleted = compare_protected_data(ws, baseline_file)
            self.assertFalse(cmp_deleted["passed"])
            self.assertIn("work/batch-test/record.json", cmp_deleted["deleted"])

            # Restore
            work_file.write_bytes(b'{"status": "SYNTHETIC TEST"}')

            # 4. Tampering test: add unexpected file to protected exports
            extra = ws / "exports" / "batch-test" / "unauthorized.txt"
            extra.write_bytes(b"UNEXPECTED")
            cmp_added = compare_protected_data(ws, baseline_file)
            self.assertFalse(cmp_added["passed"])
            self.assertIn("exports/batch-test/unauthorized.txt", cmp_added["added"])


if __name__ == "__main__":
    unittest.main()
