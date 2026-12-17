"""Negative reproducer and regression tests for Gate P2 (F04, F07, F08, F09)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).parent))

from framzia.v2.article_progress import _url_matches
from framzia.v2.diagnostics import check_allowances, run_diagnostics
from framzia.v2.operations_cli import operations_command
from framzia.v2.pilot_prep import prepare_pilot_evidence


class GateP2IntegrationDefectsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="framzia-p2-test-")
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name) / "workspace"
        self.root.mkdir(parents=True)
        self.outside = Path(self.temp_dir.name) / "outside"
        self.outside.mkdir(parents=True)

    # -------------------------------------------------------------------------
    # F04: Per-batch Pilot CLI & rejection of fictional readiness
    # -------------------------------------------------------------------------
    def test_f04_operations_cli_selections_file_imports_json_cleanly(self):
        """operations_command with selections_file loads JSON without NameError."""
        (self.root / "inbox" / "Batch_001").mkdir(parents=True, exist_ok=True)
        (self.root / "inbox" / "Batch_002").mkdir(parents=True, exist_ok=True)

        selections_path = self.outside / "selections.json"
        selections_path.write_text(json.dumps([
            {"batch": "Batch_001", "proposal_path": "work/v2/Batch_001/candidates/proposals.json"},
            {"batch": "Batch_002", "proposal_path": "work/v2/Batch_002/candidates/proposals.json"},
        ]), encoding="utf-8")

        req = MagicMock()
        req.root = self.root
        req.v2_command = "pilot"
        req.prepare = self.outside / "pilot_draft.json"
        req.selections_file = selections_path
        req.snapshot = None
        req.restore = None
        req.handoffs = None
        req.synthetic_only = False

        # Missing proposal files must raise FileNotFoundError, NOT NameError: name 'json' is not defined
        with self.assertRaises(FileNotFoundError):
            operations_command(self.root, req)

    def test_f04_pilot_prep_rejects_missing_proposal_in_non_synthetic_mode(self):
        """In non-synthetic mode, missing proposal must raise FileNotFoundError, not fabricate hashes."""
        (self.root / "inbox" / "Batch_001").mkdir(parents=True, exist_ok=True)
        (self.root / "inbox" / "Batch_002").mkdir(parents=True, exist_ok=True)

        batch_specs = [
            {
                "batch": "Batch_001",
                "candidate_id": "asserted-cand",
                "readiness_fingerprint": "f" * 64,
            },
            {
                "batch": "Batch_002",
                "candidate_id": "asserted-cand-2",
                "readiness_fingerprint": "e" * 64,
            },
        ]
        dest_draft = self.outside / "pilot_draft.json"

        # Calling with synthetic_only=False and missing proposals MUST raise FileNotFoundError
        with self.assertRaises(FileNotFoundError) as ctx:
            prepare_pilot_evidence(
                self.root,
                batch_specs,
                destination_path=dest_draft,
                synthetic_only=False,
            )
        self.assertIn("Proposal file for batch 'Batch_001' is missing", str(ctx.exception))

    def test_f04_pilot_prep_synthetic_draft_marked_not_ready_for_acceptance(self):
        """Synthetic pilot draft must have ready_for_acceptance=False."""
        (self.root / "inbox" / "batch-1").mkdir(parents=True, exist_ok=True)
        (self.root / "inbox" / "batch-2").mkdir(parents=True, exist_ok=True)

        batch_specs = [
            {"batch": "batch-1", "candidate_id": "c1", "readiness_fingerprint": "1" * 64},
            {"batch": "batch-2", "candidate_id": "c2", "readiness_fingerprint": "2" * 64},
        ]
        dest_draft = self.outside / "synthetic_pilot_draft.json"

        res = prepare_pilot_evidence(
            self.root,
            batch_specs,
            destination_path=dest_draft,
            synthetic_only=True,
        )
        self.assertTrue(res["prepared"])
        self.assertFalse(res["ready_for_acceptance"], "Synthetic pilot must NOT be marked ready_for_acceptance!")
        draft = json.loads(dest_draft.read_text(encoding="utf-8"))
        self.assertNotIn("ready_for_acceptance", draft)

    # -------------------------------------------------------------------------
    # F07: Diagnostics schema & admission semantics
    # -------------------------------------------------------------------------
    def test_f07_reported_cost_missing_cost_blocks_allowance_readiness(self):
        """Under reported-cost policy, unavailable prior cost marks allowance ready: false."""
        # Config under reported-cost
        config = {
            "model": "opencode/glm-4.7",
            "usage_policy": "reported-cost",
            "max_reported_cost_usd": 10.0,
            "limits": {"max_total_calls": 20},
        }

        # Mock usage with cost_unavailable_calls > 0
        from unittest.mock import patch
        with patch("framzia.v2.diagnostics.usage_totals") as mock_usage:
            mock_usage.return_value = {
                "calls": 2,
                "reported_cost_usd": 0.50,
                "cost_unavailable_calls": 1,  # Missing cost on 1 call
                "prompt_tokens": 100,
                "completion_tokens": 50,
            }
            res = check_allowances(self.root, config)
            self.assertFalse(res["ready"], "Allowance must be ready: false when prior call cost is unknown under reported-cost!")
            self.assertTrue(res["exhausted"]["cost_blocked"])
            self.assertTrue(any("reconciliation" in issue.lower() for issue in res["issues"]))

    def test_f07_calls_only_ignores_missing_cost(self):
        """Under calls-only policy, unavailable prior cost does NOT block allowance readiness."""
        config = {
            "model": "opencode/glm-4.7",
            "usage_policy": "calls-only",
            "limits": {"max_total_calls": 20},
        }

        from unittest.mock import patch
        with patch("framzia.v2.diagnostics.usage_totals") as mock_usage:
            mock_usage.return_value = {
                "calls": 2,
                "reported_cost_usd": None,
                "cost_unavailable_calls": 2,
                "prompt_tokens": 100,
                "completion_tokens": 50,
            }
            res = check_allowances(self.root, config)
            self.assertTrue(res["ready"], "Calls-only policy should not be blocked by missing cost!")

    # -------------------------------------------------------------------------
    # F08: Product destination host check
    # -------------------------------------------------------------------------
    def test_f08_url_matches_strictly_checks_scheme_and_host(self):
        """_url_matches requires exact https scheme and exact host match."""
        target = "https://framzia.com/products/art-print-1"

        # Matching URLs
        self.assertTrue(_url_matches(target, "https://framzia.com/products/art-print-1"))
        self.assertTrue(_url_matches(target, "https://framzia.com/products/art-print-1/"))
        self.assertTrue(_url_matches(target, "https://FRAMZIA.COM/products/art-print-1"))

        # Wrong host must fail (F08 review reproducer!)
        self.assertFalse(_url_matches(target, "https://unrelated.invalid/products/art-print-1"))
        self.assertFalse(_url_matches(target, "https://evil.framzia.com/products/art-print-1"))

        # Insecure scheme must fail
        self.assertFalse(_url_matches(target, "http://framzia.com/products/art-print-1"))

        # Credentials in URL must fail
        self.assertFalse(_url_matches(target, "https://user:pass@framzia.com/products/art-print-1"))

        # Different path must fail
        self.assertFalse(_url_matches(target, "https://framzia.com/products/art-print-2"))

    # -------------------------------------------------------------------------
    # F09: Overview endpoint is lightweight
    # -------------------------------------------------------------------------
    def test_f09_overview_endpoint_provides_batch_summary(self):
        """automation_overview provides lightweight batch metrics without loading all-batch status."""
        from framzia.v2.automation_plan import automation_overview
        (self.root / "inbox" / "Batch_001").mkdir(parents=True, exist_ok=True)
        overview = automation_overview(self.root, "Batch_001")
        self.assertEqual(overview["schema_version"], 2)
        self.assertEqual(overview["kind"], "automation-overview")
        self.assertEqual(overview["batch"], "Batch_001")
        self.assertIn("job_counts", overview)
        self.assertIn("runtime", overview)
        self.assertFalse(overview["production_ready"])


if __name__ == "__main__":
    unittest.main()
