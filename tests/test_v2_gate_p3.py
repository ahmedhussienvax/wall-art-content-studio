"""Unit and integration regression tests for Gate P3 (Missing Deliverables M01–M10)."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).parent))

from framzia.v2.automation_plan import job_summary, automation_overview
from framzia.v2.automation_review import review_summary
from framzia.v2.blockers import InvalidInputError, ConflictError, WorkflowError
from framzia.v2.owner_setup import (
    load_setup_draft,
    save_setup_draft,
    preview_setup,
    apply_setup,
    default_setup_draft,
)
from framzia.v2.wall_templates import provisional_render
from framzia.v2.wall_geometry import validate_template_draft


class GateP3DeliverablesTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="framzia-p3-test-")
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name) / "workspace"
        self.root.mkdir(parents=True)
        (self.root / "inbox" / "Batch_001").mkdir(parents=True, exist_ok=True)
        (self.root / "work" / "v2" / "Batch_001").mkdir(parents=True, exist_ok=True)

    # -------------------------------------------------------------------------
    # M01: Consistent stage matrix and typed error representation
    # -------------------------------------------------------------------------
    def test_m01_workflow_errors_provide_actor_diagnostic_code_and_remedy(self):
        """WorkflowError and subclasses must consistently expose actor, diagnostic_code, remedy, next_action."""
        err1 = WorkflowError("Something failed", diagnostic_code="SYS_ERR", actor="operator", remedy="Check disk space")
        self.assertEqual(err1.diagnostic_code, "SYS_ERR")
        self.assertEqual(err1.actor, "operator")
        self.assertEqual(err1.remedy, "Check disk space")
        self.assertEqual(err1.next_action, "Check disk space")

        err2 = ConflictError("Stale preview", diagnostic_code="STALE_PREVIEW", remedy="Preview again before applying")
        self.assertEqual(err2.diagnostic_code, "STALE_PREVIEW")
        self.assertEqual(err2.remedy, "Preview again before applying")
        self.assertEqual(err2.actor, "owner")

        err3 = InvalidInputError("Invalid model", diagnostic_code="INVALID_MODEL", remedy="Specify provider/model")
        self.assertEqual(err3.diagnostic_code, "INVALID_MODEL")
        self.assertEqual(err3.remedy, "Specify provider/model")
        self.assertEqual(err3.actor, "agent")

    # -------------------------------------------------------------------------
    # M02: Setup draft, diff preview and exact apply
    # -------------------------------------------------------------------------
    def test_m02_setup_preview_and_diff(self):
        """preview_setup computes runtime_changes, draft_fingerprint, warnings and ready_to_apply."""
        # 1. Initialize draft
        draft = default_setup_draft("Batch_001")
        draft["runtime"]["model"] = "test/model-v1"
        draft["runtime"]["usage_policy"] = "calls-only"
        draft["runtime"]["limits"]["max_total_calls"] = 25
        saved = save_setup_draft(self.root, "Batch_001", draft)
        self.assertTrue(saved["ok"])

        # 2. Preview setup
        preview = preview_setup(self.root, "Batch_001")
        self.assertEqual(preview["batch"], "Batch_001")
        self.assertTrue(preview["valid_draft"])
        self.assertIn("model", preview["runtime_changes"])
        self.assertEqual(preview["runtime_changes"]["model"]["proposed"], "test/model-v1")
        self.assertIn("draft_fingerprint", preview)
        self.assertTrue(len(preview["draft_fingerprint"]) > 10)

        # 3. Apply setup
        apply_res = apply_setup(self.root, "Batch_001", expected_fingerprint=preview["draft_fingerprint"])
        self.assertTrue(apply_res["ok"])
        self.assertEqual(apply_res["applied_model"], "test/model-v1")

    # -------------------------------------------------------------------------
    # M04: Candidate shortlist & curation enrichment
    # -------------------------------------------------------------------------
    def test_m04_candidate_shortlist_enrichment(self):
        """review_summary for creative stage enriches summary with curation, roles, uncertainties, and exclusions."""
        fake_sha = "a" * 64
        fake_excluded_sha = "b" * 64
        view = {
            "decision_status": "unreviewed",
            "can_approve": False,
            "issues": [],
            "candidate": {
                "candidate_id": "candidate-01",
                "proposal": {
                    "name": "Harmonious Trio",
                    "rationale": "Complementary earth tones and balanced geometry",
                    "assignments": [{"source_sha256": fake_sha}, {"source_sha256": fake_excluded_sha}],
                },
                "curation": {
                    "idea": "Tranquil living room triptych",
                    "room_relationship": "Sized for standard 2.4m wall above 3-seater sofa",
                    "hierarchy": "Center anchor flanked by calmer accents",
                    "roles": {
                        fake_sha: {
                            "role": "Visual focal point",
                            "replacement_challenge": "Loss of primary chromatic anchor",
                        },
                        fake_excluded_sha: {
                            "role": "Right balance piece",
                            "replacement_challenge": "Disrupts horizontal flow",
                        },
                    },
                },
            },
            "observations": {
                fake_sha: {
                    "observation": {
                        "disposition": "include",
                        "uncertainties": ["Minor glare on left corner"],
                        "exclusion_reason": None,
                    }
                },
                fake_excluded_sha: {
                    "observation": {
                        "disposition": "exclude",
                        "uncertainties": [],
                        "exclusion_reason": "Visible JPEG artifacts and compression banding",
                    }
                },
            },
        }

        selection = {"batch": "Batch_001", "stage": "creative", "candidate_id": "candidate-01"}
        summary = review_summary(selection, view)

        self.assertEqual(summary["title"], "Harmonious Trio")
        self.assertEqual(summary["rationale"], "Complementary earth tones and balanced geometry")
        self.assertEqual(summary["room_relationship"], "Sized for standard 2.4m wall above 3-seater sofa")
        self.assertEqual(summary["hierarchy"], "Center anchor flanked by calmer accents")
        self.assertIn(fake_sha, summary["roles"])
        self.assertEqual(summary["assignments_count"], 2)
        self.assertEqual(summary["uncertainties"], ["Minor glare on left corner"])
        self.assertEqual(len(summary["exclusions"]), 1)
        self.assertEqual(summary["exclusions"][0]["source"], fake_excluded_sha[:8])
        self.assertEqual(summary["exclusions"][0]["reason"], "Visible JPEG artifacts and compression banding")

    # -------------------------------------------------------------------------
    # M05: Template draft geometry & provisional render
    # -------------------------------------------------------------------------
    def test_m05_template_geometry_validation_and_provisional_render(self):
        """validate_template_draft rejects overlapping frames; provisional_render generates in-memory preview."""
        import copy
        from framzia.v2.store import read_document
        from framzia.v2.wall_templates import prepare_template

        # Prepare a valid 6-piece template draft
        prep = prepare_template(self.root, "Batch_001", 6)
        valid_draft = read_document(self.root / prep["draft_path"])

        valid_res = validate_template_draft(valid_draft)
        self.assertTrue(valid_res["valid"])

        # Create invalid draft with overlapping slots
        invalid_draft = copy.deepcopy(valid_draft)
        invalid_draft["layout"]["slots"][1]["x_cm"] = invalid_draft["layout"]["slots"][0]["x_cm"]
        invalid_draft["layout"]["slots"][1]["y_cm"] = invalid_draft["layout"]["slots"][0]["y_cm"]

        res = validate_template_draft(invalid_draft)
        self.assertFalse(res["valid"])
        self.assertTrue(any("overlap" in issue.lower() or "separation" in issue.lower() for issue in res["issues"]))

        # Provisional render with synthetic background
        bg_bytes = (self.root / prep["background_path"]).read_bytes()
        prov = provisional_render(self.root, valid_draft, background_bytes=bg_bytes)
        self.assertTrue(prov["ok"])
        self.assertEqual(prov["template_id"], valid_draft["template_id"])
        self.assertIn("Provisional render generated", prov["notice"])

    # -------------------------------------------------------------------------
    # M07: Real ownership & stale preview conflict
    # -------------------------------------------------------------------------
    def test_m07_stale_preview_conflict_refuses_application(self):
        """Applying setup with an outdated preview fingerprint raises ConflictError."""
        draft = default_setup_draft("Batch_001")
        draft["runtime"]["model"] = "test/model-v1"
        draft["runtime"]["usage_policy"] = "calls-only"
        save_setup_draft(self.root, "Batch_001", draft)

        preview = preview_setup(self.root, "Batch_001")
        old_fingerprint = preview["draft_fingerprint"]

        # Concurrently modify draft
        draft["runtime"]["model"] = "test/model-v2-modified"
        save_setup_draft(self.root, "Batch_001", draft)

        # Attempting apply with old_fingerprint must raise ConflictError
        with self.assertRaises(ConflictError) as ctx:
            apply_setup(self.root, "Batch_001", expected_fingerprint=old_fingerprint)
        self.assertEqual(ctx.exception.diagnostic_code, "STALE_PREVIEW")

    # -------------------------------------------------------------------------
    # M08: Terminal failed job does not advertise illegal retry
    # -------------------------------------------------------------------------
    def test_m08_terminal_failed_job_has_no_retry_action(self):
        """A terminal failed job must not advertise 'retry'; only retryable-failure allows retry."""
        failed_job = {
            "job_id": "job-f1",
            "state": "failed",
            "task": "candidates",
            "attempts": [{"status": "failed", "duration_seconds": 12.5}],
        }
        sum_failed = job_summary(failed_job)
        self.assertIsNone(sum_failed["allowed_recovery_action"])

        retryable_job = {
            "job_id": "job-r1",
            "state": "retryable-failure",
            "task": "candidates",
            "attempts": [{"status": "interrupted", "duration_seconds": 5.0}],
        }
        sum_retryable = job_summary(retryable_job)
        self.assertEqual(sum_retryable["allowed_recovery_action"], "retry")

        paused_job = {
            "job_id": "job-p1",
            "state": "paused",
            "task": "article",
            "attempts": [],
        }
        sum_paused = job_summary(paused_job)
        self.assertEqual(sum_paused["allowed_recovery_action"], "resume")

    # -------------------------------------------------------------------------
    # M09: Lightweight overview polling
    # -------------------------------------------------------------------------
    def test_m09_overview_is_lightweight_summary(self):
        """automation_overview returns high-level counts and runtime summary without heavy status computation."""
        overview = automation_overview(self.root, batch="Batch_001")
        self.assertEqual(overview["schema_version"], 2)
        self.assertEqual(overview["kind"], "automation-overview")
        self.assertEqual(overview["batch"], "Batch_001")
        self.assertIn("job_counts", overview)
        self.assertIn("runtime", overview)
        self.assertFalse(overview["runtime"].get("ready", True))


if __name__ == "__main__":
    unittest.main()
