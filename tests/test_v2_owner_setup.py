"""Unit tests for safe guided owner setup (Task I04)."""
import json
from pathlib import Path
import tempfile
import unittest

from framzia.v2.blockers import InvalidInputError
from framzia.v2.owner_setup import (
    apply_setup,
    default_setup_draft,
    load_setup_draft,
    preview_setup,
    save_setup_draft,
    validate_setup_draft,
)
from framzia.v2.automation_config import configuration


class V2OwnerSetupTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="framzia-setup-test-")
        self.root = Path(self.temp_dir.name)
        (self.root / "work" / "v2" / "Batch_001").mkdir(parents=True)
        (self.root / "automation").mkdir(parents=True)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_default_draft_and_save_load(self):
        draft = default_setup_draft("Batch_001")
        self.assertEqual(draft["schema_version"], 2)
        self.assertEqual(draft["kind"], "owner-setup-draft")
        self.assertIsNone(draft["runtime"]["model"])
        self.assertIsNone(draft["runtime"]["usage_policy"])

        val = validate_setup_draft(self.root, draft)
        self.assertTrue(val["valid"])

        saved = save_setup_draft(self.root, "Batch_001", draft)
        self.assertTrue(saved["valid"])

        loaded = load_setup_draft(self.root, "Batch_001")
        self.assertEqual(loaded["batch"], "Batch_001")
        self.assertEqual(loaded["schema_version"], 2)

    def test_credentials_rejection(self):
        draft = default_setup_draft("Batch_001")
        draft["runtime"]["api_key"] = "secret-token-123"
        with self.assertRaises(InvalidInputError) as cm:
            validate_setup_draft(self.root, draft)
        self.assertEqual(cm.exception.diagnostic_code, "CREDENTIALS_REJECTED")

        draft2 = default_setup_draft("Batch_001")
        draft2["notes"] = "My key is sk-123456789012345678901234567890"
        with self.assertRaises(InvalidInputError) as cm2:
            validate_setup_draft(self.root, draft2)
        self.assertEqual(cm2.exception.diagnostic_code, "CREDENTIALS_REJECTED")

    def test_validation_errors(self):
        draft = default_setup_draft("Batch_001")
        draft["runtime"]["model"] = "invalid model without slash"
        val = validate_setup_draft(self.root, draft)
        self.assertFalse(val["valid"])
        self.assertIn("INVALID_INPUT", val["diagnostic_codes"])

        draft["runtime"]["model"] = "provider/model-name"
        draft["runtime"]["usage_policy"] = "reported-cost"
        draft["runtime"]["max_reported_cost_usd"] = None
        val2 = validate_setup_draft(self.root, draft)
        self.assertFalse(val2["valid"])

        draft["runtime"]["usage_policy"] = "calls-only"
        draft["paths"]["product_photos"] = "work/v2/escaped"
        val3 = validate_setup_draft(self.root, draft)
        self.assertFalse(val3["valid"])

    def test_preview_and_safe_application(self):
        preview = preview_setup(self.root, "Batch_001")
        self.assertFalse(preview["ready_to_apply"])
        self.assertIn("UNCONFIGURED_RUNTIME", preview["diagnostic_codes"])

        draft = default_setup_draft("Batch_001")
        draft["runtime"]["model"] = "anthropic/claude-3-7-sonnet"
        draft["runtime"]["usage_policy"] = "calls-only"
        save_setup_draft(self.root, "Batch_001", draft)

        preview2 = preview_setup(self.root, "Batch_001")
        self.assertTrue(preview2["ready_to_apply"])

        applied = apply_setup(self.root, "Batch_001", expected_fingerprint=preview2["draft_fingerprint"])
        self.assertTrue(applied["ok"])
        self.assertEqual(applied["applied_model"], "anthropic/claude-3-7-sonnet")
        self.assertEqual(applied["applied_policy"], "calls-only")
        self.assertFalse(applied["enabled"])  # Execution remains disabled

        cfg = configuration(self.root)
        self.assertEqual(cfg["model"], "anthropic/claude-3-7-sonnet")
        self.assertFalse(cfg["enabled"])


if __name__ == "__main__":
    unittest.main()
