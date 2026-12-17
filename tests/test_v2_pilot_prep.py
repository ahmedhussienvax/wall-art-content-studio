"""Tests for pilot evidence preparation and owner acceptance workflow (Task I13)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import stage6_support
import stage7_support as support
from framzia.storage import digest_json
from framzia.v2.pilot_prep import (
    PILOT_COLLECTION_CHECKLIST,
    prepare_pilot_evidence,
    record_pilot_acceptance,
)


class PilotPrepTests(unittest.TestCase):
    def setUp(self):
        self.f = stage6_support.AutomationFixture()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.cli("prepare", support.BATCH)
        self.root = self.f.root
        self.outside = self.root.parent

        # Set up a second synthetic batch for multi-batch pilot requirements
        self.second_batch = "synthetic-stage7-second"
        second_folder = self.root / "inbox" / self.second_batch
        second_folder.mkdir(parents=True, exist_ok=True)
        from PIL import Image
        Image.new("RGB", (64, 64), "green").save(second_folder / "second.png")
        self.f.cli("prepare", self.second_batch)

        self.batch_specs = [
            {
                "batch": support.BATCH,
                "proposal_path": f"work/v2/{support.BATCH}/candidates/proposals.json",
                "candidate_id": "candidate-001",
                "template_id": "template-001",
                "readiness_fingerprint": "a" * 64,
                "job_ids": [],
            },
            {
                "batch": self.second_batch,
                "proposal_path": f"work/v2/{self.second_batch}/candidates/proposals.json",
                "candidate_id": "candidate-002",
                "template_id": "template-001",
                "readiness_fingerprint": "b" * 64,
                "job_ids": [],
            },
        ]

    def test_prepare_pilot_evidence_generates_reviewable_unaccepted_draft(self):
        draft_path = self.outside / "pilot-draft.json"
        res = prepare_pilot_evidence(
            self.root,
            self.batch_specs,
            draft_path,
            description="Synthetic QA test pilot execution",
            synthetic_only=True,
        )

        self.assertTrue(res["prepared"])
        self.assertTrue(draft_path.exists())
        self.assertIn("scope_hash", res)
        self.assertEqual(res["checklist"], PILOT_COLLECTION_CHECKLIST)

        draft = json.loads(draft_path.read_text(encoding="utf-8"))
        self.assertEqual(draft["schema_version"], 2)
        self.assertEqual(draft["kind"], "pilot-evidence")
        self.assertEqual(draft["operating_scope"]["batch_ids"], sorted([support.BATCH, self.second_batch]))

        # Acceptance fields must be unfilled in draft
        self.assertEqual(draft["owner_acceptance"]["reviewer"], "")
        self.assertEqual(draft["owner_acceptance"]["evidence"], "")
        self.assertEqual(draft["owner_acceptance"]["reference"], "")
        self.assertEqual(draft["owner_acceptance"]["scope_hash"], res["scope_hash"])

        # Content hash must bind the draft
        expected_hash = digest_json({k: v for k, v in draft.items() if k != "content_hash"})
        self.assertEqual(draft["content_hash"], expected_hash)

    def test_refuses_destination_inside_workspace(self):
        inside_path = self.root / "work/pilot-draft.json"
        with self.assertRaises(ValueError):
            prepare_pilot_evidence(
                self.root,
                self.batch_specs,
                inside_path,
                synthetic_only=True,
            )

    def test_refuses_single_batch_or_duplicate_batches(self):
        draft_path = self.outside / "single-draft.json"
        with self.assertRaises(ValueError):
            prepare_pilot_evidence(self.root, [support.BATCH], draft_path, synthetic_only=True)

        with self.assertRaises(ValueError):
            prepare_pilot_evidence(self.root, [support.BATCH, support.BATCH], draft_path, synthetic_only=True)

    def test_record_pilot_acceptance_and_tamper_rejection(self):
        draft_path = self.outside / "acceptance-draft.json"
        prepare_pilot_evidence(
            self.root,
            self.batch_specs,
            draft_path,
            description="Acceptance verification batch",
            synthetic_only=True,
        )

        # Empty reviewer rejected
        with self.assertRaises(ValueError):
            record_pilot_acceptance(draft_path, expected_scope_hash="0" * 64, reviewer="   ", evidence="Approved", reference="ref-01")

        # Scope tampering rejected
        draft = json.loads(draft_path.read_text(encoding="utf-8"))
        original_hash = draft["owner_acceptance"]["scope_hash"]
        draft["operating_scope"]["description"] = "Tampered scope description"
        draft_path.write_text(json.dumps(draft), encoding="utf-8")
        with self.assertRaises(ValueError):
            record_pilot_acceptance(draft_path, expected_scope_hash=original_hash, reviewer="Owner", evidence="Approved", reference="ref-01")

        # Re-prepare clean draft and accept cleanly
        prep_res = prepare_pilot_evidence(
            self.root,
            self.batch_specs,
            draft_path,
            description="Clean scope description",
            synthetic_only=True,
            allow_overwrite=True,
        )
        accepted = record_pilot_acceptance(
            draft_path,
            expected_scope_hash=prep_res["scope_hash"],
            reviewer="Framzia Lead Reviewer",
            evidence="Explicit user approval for synthetic pilot scope",
            reference="PILOT-RECORD-2026-10",
        )
        self.assertTrue(accepted["accepted"])
        final_doc = json.loads(draft_path.read_text(encoding="utf-8"))
        self.assertEqual(final_doc["owner_acceptance"]["reviewer"], "Framzia Lead Reviewer")
        self.assertEqual(final_doc["owner_acceptance"]["evidence"], "Explicit user approval for synthetic pilot scope")
        self.assertEqual(final_doc["owner_acceptance"]["reference"], "PILOT-RECORD-2026-10")
        self.assertEqual(final_doc["content_hash"], accepted["content_hash"])

    def test_corrupted_transfer_and_restore_references_rejected(self):
        draft_path = self.outside / "corrupt-transfer.json"

        # Non-existent snapshot path fails
        with self.assertRaises(ValueError):
            prepare_pilot_evidence(
                self.root,
                self.batch_specs,
                draft_path,
                snapshot_path=self.outside / "nonexistent-snapshot",
                synthetic_only=True,
            )

        # Non-existent restore destination fails
        fake_restore = self.outside / "empty-restore"
        fake_restore.mkdir(parents=True, exist_ok=True)
        with self.assertRaises(ValueError):
            prepare_pilot_evidence(
                self.root,
                self.batch_specs,
                draft_path,
                restore_destination=fake_restore,
                synthetic_only=True,
            )

    def test_cli_prepare_and_accept(self):
        draft_path = self.outside / "cli-pilot-draft.json"
        # CLI prepare
        prep_out = self.f.cli(
            "pilot",
            support.BATCH,
            "--prepare",
            draft_path,
            "--other-batches",
            self.second_batch,
            "--candidate-id",
            "candidate-001",
            "--readiness-fingerprint",
            "f" * 64,
            "--synthetic-only",
        )
        self.assertTrue(prep_out["prepared"])
        self.assertTrue(draft_path.exists())
        scope_hash = prep_out["scope_hash"]

        # CLI accept without expected scope hash must fail
        self.f.cli(
            "pilot",
            support.BATCH,
            "--accept",
            draft_path,
            "--reviewer",
            "CLI Operator",
            expected=1,
        )

        # CLI accept with expected scope hash succeeds
        accept_out = self.f.cli(
            "pilot",
            support.BATCH,
            "--accept",
            draft_path,
            "--expected-scope-hash",
            scope_hash,
            "--reviewer",
            "CLI Operator",
            "--reviewer-evidence",
            "CLI Approval Evidence",
            "--reference",
            "REF-CLI-01",
        )
        self.assertTrue(accept_out["accepted"])
        loaded = json.loads(draft_path.read_text(encoding="utf-8"))
        self.assertEqual(loaded["owner_acceptance"]["reviewer"], "CLI Operator")


if __name__ == "__main__":
    unittest.main()
