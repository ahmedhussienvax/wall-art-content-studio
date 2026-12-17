"""Tests for performance measurement and lightweight overview (Task I12)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import stage6_support
from framzia.v2.automation_plan import automation_overview, automation_status
from framzia.v2.benchmark import run_status_benchmark, time_operation


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.f = stage6_support.AutomationFixture()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.cli("prepare", stage6_support.BATCH)
        self.root = self.f.root

    def test_benchmark_runs_and_measures_status_work(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out_file = Path(tmpdir) / "bench.json"
            report = run_status_benchmark(self.root, batch=stage6_support.BATCH, output_file=out_file)

            self.assertEqual(report["schema_version"], 2)
            self.assertEqual(report["kind"], "status-benchmark-report")
            self.assertEqual(report["batch"], stage6_support.BATCH)
            self.assertIn("automation_status", report["measurements"])
            self.assertIn("automation_overview", report["measurements"])
            self.assertIn("list_reviews", report["measurements"])
            self.assertIn("runtime_status", report["measurements"])
            self.assertIn("diagnostics_light", report["measurements"])

            for key, val in report["measurements"].items():
                self.assertIn("duration_ms", val)
                self.assertIn("peak_memory_bytes", val)
                self.assertGreaterEqual(val["duration_ms"], 0.0)

            self.assertIn("comparison", report)
            self.assertIn("speedup_ratio", report["comparison"])

            self.assertTrue(out_file.exists())
            loaded = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(loaded["kind"], "status-benchmark-report")

    def test_automation_overview_is_lightweight_and_accurate(self):
        full_status = automation_status(self.root, stage6_support.BATCH)
        overview = automation_overview(self.root, stage6_support.BATCH)

        self.assertEqual(overview["schema_version"], 2)
        self.assertEqual(overview["kind"], "automation-overview")
        self.assertEqual(overview["batch"], stage6_support.BATCH)
        self.assertEqual(overview["paused"], full_status["paused"])
        self.assertEqual(overview["production_ready"], False)
        self.assertIn("job_counts", overview)
        self.assertIn("batches", overview)
        self.assertEqual(overview["total_jobs"], len(full_status["jobs"]))

        # Check batch marker presence
        self.assertTrue(any(b["batch"] == stage6_support.BATCH for b in overview["batches"]))


if __name__ == "__main__":
    unittest.main()
