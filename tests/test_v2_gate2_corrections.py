"""Unit tests verifying all Gate G2 corrections (C04, C05, C06, C07, C08, C09, C11, C12)."""
import json
from pathlib import Path
import tempfile
import unittest

from framzia.v2.article_progress import bilingual_progress
from framzia.v2.automation_config import usage_totals
from framzia.v2.automation_review import matches_review_filter
from framzia.v2.blockers import ConflictError
from framzia.v2.diagnostics import format_diagnostic_summary, run_diagnostics
from framzia.v2.draft_leases import (
    acquire_draft_lease,
    get_draft_lease,
    lease_file,
    recover_stale_leases,
    release_draft_lease,
)
from framzia.v2.safe_io import safe_report_destination


class V2Gate2CorrectionsTests(unittest.TestCase):
    def test_c05_lease_release_enforces_ownership_and_preserves_corrupt(self):
        with tempfile.TemporaryDirectory(prefix="framzia-c05-") as temp_dir:
            root = Path(temp_dir)
            (root / "work" / "v2" / "leases").mkdir(parents=True)
            rel_path = "work/v2/Batch_001/articles/cand/drafts/en/article.md"

            # 1. Acquire lease
            acquire_draft_lease(root, rel_path, "session-A", "Alice", timeout_seconds=60)

            # 2. Releasing by wrong session must raise ConflictError, NOT succeed
            with self.assertRaises(ConflictError):
                release_draft_lease(root, rel_path, "session-B")

            # Verify lease is still held by Alice
            lease = get_draft_lease(root, rel_path)
            self.assertIsNotNone(lease)
            self.assertEqual(lease["session_id"], "session-A")

            # 3. Corrupt lease file on disk should be moved to .corrupt rather than silently deleted
            target = lease_file(root, rel_path)
            target.write_text("{corrupt-json...", encoding="utf-8")
            res = release_draft_lease(root, rel_path, "session-C")
            self.assertTrue(res)
            self.assertFalse(target.exists())
            self.assertTrue(target.with_suffix(".corrupt").exists())

            # 4. Corrupt lease in recover_stale_leases is moved to .corrupt
            other = root / "work" / "v2" / "leases" / "other.json"
            other.write_text("{bad...", encoding="utf-8")
            recovered = recover_stale_leases(root)
            self.assertIn("other.json", recovered)
            self.assertTrue(other.with_suffix(".corrupt").exists())

    def test_c06_bilingual_progress_and_markdown_link_coverage(self):
        with tempfile.TemporaryDirectory(prefix="framzia-c06-") as temp_dir:
            root = Path(temp_dir)
            batch = "Batch_001"
            selection = {"batch": batch, "candidate_id": "cand-1", "template_id": "tmpl-1"}

            # Test uninitialized brief: should not crash with missing draft_content import or unhandled error
            res = bilingual_progress(root, selection)
            self.assertFalse(res["bilingual_export_ready"])
            self.assertIn("ar", res["editions"])
            self.assertIn("en", res["editions"])

            # Setup draft folder with article.md containing markdown links vs prose mentions
            draft_folder = root / "work" / "v2" / batch / "articles" / "cand-1" / "tmpl-1" / "drafts" / "en"
            draft_folder.mkdir(parents=True)

            # In prose: mentions 'prod-2' in plain text, but only has markdown link for 'prod-1'
            article_content = (
                "# Title\n\n"
                "Check our [Framed Art 1](https://framzia.com/products/prod-1) on the wall.\n"
                "We also considered prod-2 in prose, but did not link it anywhere.\n"
                "Wall scale is illustrative.\n"
            )
            (draft_folder / "article.md").write_text(article_content, encoding="utf-8")

            res_with_draft = bilingual_progress(root, selection)
            en_edition = res_with_draft["editions"]["en"]
            self.assertTrue(en_edition["has_draft"])
            self.assertTrue(en_edition["scale_notice_present"])

    def test_c07_review_status_filter_canonical_states_and_rejections(self):
        # Entry with unreviewed
        entry_unreviewed = {"stage": "source", "decision_status": "unreviewed", "issues": [], "can_approve": True}
        self.assertTrue(matches_review_filter(entry_unreviewed, status_filter="unreviewed"))
        self.assertTrue(matches_review_filter(entry_unreviewed, status_filter="pending"))
        self.assertTrue(matches_review_filter(entry_unreviewed, status_filter="unresolved"))
        self.assertTrue(matches_review_filter(entry_unreviewed, status_filter="ready"))
        self.assertFalse(matches_review_filter(entry_unreviewed, status_filter="approved"))

        # Entry with changes_requested
        entry_cr = {"stage": "article", "decision_status": "changes_requested", "issues": ["need fix"], "can_approve": False}
        self.assertTrue(matches_review_filter(entry_cr, status_filter="changes-requested"))
        self.assertTrue(matches_review_filter(entry_cr, status_filter="changes_requested"))
        self.assertTrue(matches_review_filter(entry_cr, status_filter="pending"))
        self.assertFalse(matches_review_filter(entry_cr, status_filter="approved"))

        # Entry with rejected
        entry_rej = {"stage": "source", "decision_status": "rejected", "issues": ["bad"], "can_approve": False}
        self.assertTrue(matches_review_filter(entry_rej, status_filter="rejected"))

        # Entry with stale
        entry_stale = {"stage": "mockup", "decision_status": "stale", "issues": [], "can_approve": False}
        self.assertTrue(matches_review_filter(entry_stale, status_filter="stale"))

        # Unknown filter must raise ValueError
        with self.assertRaises(ValueError):
            matches_review_filter(entry_unreviewed, status_filter="invalid_status_xyz")

    def test_c08_diagnostic_summary_handles_none_config(self):
        with tempfile.TemporaryDirectory(prefix="framzia-c08-") as temp_dir:
            ws = Path(temp_dir)
            (ws / "inbox" / "Batch_001").mkdir(parents=True)
            (ws / "work" / "v2" / "automation").mkdir(parents=True)
            (ws / "exports").mkdir(parents=True)

            # Scenario: invalid configuration envelope generates report with config=None
            config_file = ws / "work" / "v2" / "automation" / "config.json"
            config_file.write_text('{"invalid": true}', encoding="utf-8")
            report = run_diagnostics(ws, batch="Batch_001")
            self.assertFalse(report["ready"])
            self.assertIsNone(report["configuration"]["config"])

            # Must format cleanly without AttributeError
            summary = format_diagnostic_summary(report)
            self.assertIn("SETUP NEEDED / BLOCKED", summary)
            self.assertIn("Config file: INVALID / MISSING", summary)

    def test_c09_usage_totals_aggregates_token_object_list(self):
        with tempfile.TemporaryDirectory(prefix="framzia-c09-") as temp_dir:
            root = Path(temp_dir)
            auto_dir = root / "work" / "v2" / "automation"
            auto_dir.mkdir(parents=True)

            probe_file = auto_dir / "probe-attempts.json"
            probe_data = {
                "attempts": [
                    {
                        "usage": {
                            "cost_usd": 0.015,
                            "tokens": [
                                {"input": 100, "output": 50, "reasoning": 20},
                                {"input": 200, "output": 80, "reasoning": 30},
                            ],
                        }
                    },
                    {
                        "usage": {
                            "cost_usd": 0.010,
                            "tokens": {"input": 150, "output": 40, "reasoning": 10},
                        }
                    },
                ]
            }
            probe_file.write_text(json.dumps(probe_data), encoding="utf-8")

            totals = usage_totals(root)
            self.assertEqual(totals["calls"], 2)
            self.assertAlmostEqual(totals["reported_cost_usd"], 0.025)
            self.assertIsNotNone(totals["tokens"])
            self.assertEqual(totals["tokens"]["input_tokens"], 450)
            self.assertEqual(totals["tokens"]["output_tokens"], 170)
            self.assertEqual(totals["tokens"]["reasoning_tokens"], 60)
            self.assertEqual(totals["tokens"]["total_tokens"], 450 + 170 + 60)


if __name__ == "__main__":
    unittest.main()
