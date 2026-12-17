"""Unit tests for queue explanations and usage reporting (Task I10)."""
from pathlib import Path
import tempfile
import unittest

from framzia.v2.automation_config import usage_totals
from framzia.v2.automation_plan import job_summary
from framzia.v2.automation_store import export_queue_diagnostics, save_job
from framzia.v2.store import update_document


class V2QueueReportingTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="framzia-queue-test-")
        self.root = Path(self.temp_dir.name)
        (self.root / "work" / "v2" / "automation").mkdir(parents=True)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_usage_totals_empty(self):
        usage = usage_totals(self.root)
        self.assertEqual(usage["calls"], 0)
        self.assertIsNone(usage["reported_cost_usd"])
        self.assertEqual(usage["cost_unavailable_calls"], 0)
        self.assertIsNone(usage["tokens"])
        self.assertIn("tokens_reason", usage)

    def test_usage_totals_with_tokens_and_missing_cost_reconciliation(self):
        probe_attempts = {
            "attempts": [
                {
                    "status": "completed",
                    "usage": {
                        "cost_usd": 0.05,
                        "input_tokens": 500,
                        "output_tokens": 120,
                    },
                },
                {
                    "status": "failed",
                    "usage": None,  # Missing cost report
                },
            ]
        }
        update_document(self.root, Path("automation/probe-attempts.json"), probe_attempts)

        usage = usage_totals(self.root)
        self.assertEqual(usage["calls"], 2)
        self.assertEqual(usage["reported_cost_usd"], 0.05)
        self.assertEqual(usage["cost_unavailable_calls"], 1)
        self.assertIsNotNone(usage["tokens"])
        self.assertEqual(usage["tokens"]["input_tokens"], 500)
        self.assertEqual(usage["tokens"]["output_tokens"], 120)
        self.assertEqual(usage["tokens"]["total_tokens"], 620)
        self.assertIn("reconciliation_guidance", usage)

    def test_job_summary_enrichment(self):
        job = {
            "job_id": "job-abc-123",
            "batch": "Batch_001",
            "state": "retryable-failure",
            "spec": {
                "job_id": "job-abc-123",
                "task": "candidates",
                "batch": "Batch_001",
                "input_fingerprint": "fingerprint-xyz",
            },
            "attempts": [
                {
                    "attempt_number": 1,
                    "started_at": "2026-10-23T10:00:00",
                    "finished_at": "2026-10-23T10:00:15",
                    "status": "failed",
                }
            ],
        }
        summary = job_summary(job)
        self.assertEqual(summary["job_id"], "job-abc-123")
        self.assertEqual(summary["task"], "candidates")
        self.assertEqual(summary["input_fingerprint"], "fingerprint-xyz")
        self.assertEqual(summary["attempt_count"], 1)
        self.assertEqual(summary["duration_seconds"], 15.0)
        self.assertEqual(summary["allowed_recovery_action"], "retry")

    def test_export_queue_diagnostics(self):
        export = export_queue_diagnostics(self.root)
        self.assertEqual(export["schema_version"], 2)
        self.assertEqual(export["kind"], "queue-diagnostics-export")
        self.assertIn("total_jobs", export)
        self.assertIn("job_counts_by_state", export)
        self.assertIn("storage_bytes_used", export)
        self.assertIn("usage", export)
        self.assertIn("runtime_config", export)


if __name__ == "__main__":
    unittest.main()
