"""Unit tests for structured diagnostic codes, typed error models, and stage matrix."""
import unittest

from framzia.v2.blockers import (
    ConflictError,
    InvalidInputError,
    MutationLockedError,
    NotFoundError,
    RuntimeLimitError,
    StaleReviewError,
    WorkflowError,
    classify_issue,
)


class V2BlockersTests(unittest.TestCase):
    def test_classify_issue_mappings(self):
        cases = [
            ("Finish copying, then explicitly mark this batch complete.", "MISSING_COMPLETION_MARKER", "intake", "owner"),
            ("217 artwork sources lack verified clean master mappings.", "MISSING_CLEAN_MASTER", "source", "owner"),
            ("Slot 0: source identity has no unique current photo/master/product mapping.", "AMBIGUOUS_SOURCE_MAPPING", "source", "agent"),
            ("219 product facts are unverified.", "UNVERIFIED_PRODUCT_FACTS", "product", "owner"),
            ("Slot 1: print dimensions are unsupported by the reviewed product facts.", "INCOMPATIBLE_DIMENSIONS", "product", "owner"),
            ("Source abc needs a current exact-version approval; current status is unreviewed.", "SOURCE_REVIEW_PENDING", "source", "owner"),
            ("Product xyz needs a current exact-version approval; current status is unreviewed.", "PRODUCT_REVIEW_PENDING", "product", "owner"),
            ("Arabic edition needs a current exact-version approval; current status is pending.", "LANGUAGE_REVIEW_PENDING", "article", "owner"),
            ("The reviewed version has changed. Refresh this review.", "STALE_REVIEW", "review", "owner"),
            ("Workflow is busy. If a prior process crashed, remove .workflow.lock.", "MUTATION_LOCKED", "system", "system"),
            ("Real runtime admission is disabled; explicitly configure an allowed model.", "RUNTIME_DISABLED", "runtime", "owner"),
            ("Total runtime call allowance exhausted.", "USAGE_LIMIT_EXHAUSTED", "runtime", "owner"),
            ("Image capability probe failed; runtime admission blocked.", "PROBE_REQUIRED", "runtime", "owner"),
            ("Restored workspace is incomplete; no capability probe admitted.", "RESTORE_INCOMPLETE", "migration", "owner"),
            ("Some prior calls did not report cost; runtime admission blocked.", "USAGE_LIMIT_EXHAUSTED", "runtime", "owner"),
            ("Actual repeated-batch pilot evidence and owner operating-scope acceptance remain required.", "PILOT_ACCEPTANCE_REQUIRED", "pilot", "owner"),
        ]
        for message, expected_code, expected_stage, expected_actor in cases:
            with self.subTest(code=expected_code):
                classified = classify_issue(message)
                self.assertEqual(classified["code"], expected_code)
                self.assertEqual(classified["stage"], expected_stage)
                self.assertEqual(classified["actor"], expected_actor)
                self.assertEqual(classified["message"], message)
                self.assertIsNotNone(classified["next_action"])

    def test_typed_exceptions_to_dict(self):
        stale = StaleReviewError(identity="rev-123")
        self.assertEqual(stale.status, 409)
        self.assertEqual(stale.code, "conflict")
        self.assertEqual(stale.diagnostic_code, "STALE_REVIEW")
        doc = stale.to_dict()
        self.assertFalse(doc["ok"])
        self.assertEqual(doc["status"], 409)
        self.assertEqual(doc["code"], "conflict")
        self.assertEqual(doc["diagnostic_code"], "STALE_REVIEW")
        self.assertEqual(doc["identity"], "rev-123")

        locked = MutationLockedError()
        self.assertEqual(locked.status, 409)
        self.assertEqual(locked.diagnostic_code, "MUTATION_LOCKED")

        invalid = InvalidInputError("Malformed JSON input.")
        self.assertEqual(invalid.status, 400)
        self.assertEqual(invalid.code, "invalid-request")
        self.assertEqual(invalid.diagnostic_code, "INVALID_INPUT")

        not_found = NotFoundError("Batch not found.")
        self.assertEqual(not_found.status, 404)
        self.assertEqual(not_found.code, "not-found")

        limit = RuntimeLimitError()
        self.assertEqual(limit.status, 409)
        self.assertEqual(limit.code, "limit-exhausted")


if __name__ == "__main__":
    unittest.main()
