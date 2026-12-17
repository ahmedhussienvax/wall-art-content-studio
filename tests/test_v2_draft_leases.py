"""Unit tests for draft ownership leases and conflict resolution (Task I09)."""
from pathlib import Path
import tempfile
import time
import unittest

from framzia.v2.automation_apply import ApplyConflict, apply_result, preserve_conflict_record
from framzia.v2.blockers import ConflictError, MutationLockedError
from framzia.v2.draft_leases import (
    acquire_draft_lease,
    get_draft_lease,
    lease_file,
    recover_stale_leases,
    release_draft_lease,
)
from framzia.v2.store import read_document


class V2DraftLeasesTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="framzia-leases-test-")
        self.root = Path(self.temp_dir.name)
        (self.root / "work" / "v2" / "leases").mkdir(parents=True)
        (self.root / "work" / "v2" / "automation" / "jobs" / "job-123").mkdir(parents=True)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_acquire_and_release_lease(self):
        rel_path = "work/v2/Batch_001/articles/cand/drafts/en/article.md"
        lease = acquire_draft_lease(self.root, rel_path, "session-1", "Owner", timeout_seconds=60)
        self.assertEqual(lease["session_id"], "session-1")
        self.assertEqual(lease["owner_name"], "Owner")

        # Second session trying to acquire should fail
        with self.assertRaises(MutationLockedError):
            acquire_draft_lease(self.root, rel_path, "session-2", "Another User", timeout_seconds=60)

        # Release from session-2 must fail with ConflictError (cannot release someone else's active lease)
        with self.assertRaises(ConflictError):
            release_draft_lease(self.root, rel_path, "session-2")

        # Release from session-1 succeeds
        released = release_draft_lease(self.root, rel_path, "session-1")
        self.assertTrue(released)

        # Now session-2 can acquire
        lease2 = acquire_draft_lease(self.root, rel_path, "session-2", "Another User", timeout_seconds=60)
        self.assertEqual(lease2["session_id"], "session-2")

        # Force release allows overriding lease
        self.assertTrue(release_draft_lease(self.root, rel_path, "session-admin", force=True))
        self.assertIsNone(get_draft_lease(self.root, rel_path))

    def test_corrupt_lease_file_handling(self):
        rel_path = "work/v2/Batch_001/articles/cand/drafts/en/article.md"
        target_file = lease_file(self.root, rel_path)
        target_file.parent.mkdir(parents=True, exist_ok=True)
        target_file.write_text("{bad json...", encoding="utf-8")

        # release_draft_lease should move corrupt file to .corrupt rather than crashing or deleting evidence
        res = release_draft_lease(self.root, rel_path, "session-1")
        self.assertTrue(res)
        self.assertFalse(target_file.exists())
        self.assertTrue(target_file.with_suffix(".corrupt").exists())

        # Test recover_stale_leases with corrupt file
        corrupt_rec = self.root / "work" / "v2" / "leases" / "another_lease.json"
        corrupt_rec.write_text("{corrupt content", encoding="utf-8")
        recovered = recover_stale_leases(self.root)
        self.assertIn("another_lease.json", recovered)
        self.assertFalse(corrupt_rec.exists())
        self.assertTrue(corrupt_rec.with_suffix(".corrupt").exists())

    def test_stale_lease_recovery(self):
        rel_path = "work/v2/Batch_001/articles/cand/drafts/en/article.md"
        # Acquire lease with 0 timeout (immediately stale)
        acquire_draft_lease(self.root, rel_path, "session-old", "Old Worker", timeout_seconds=-1)

        info = get_draft_lease(self.root, rel_path)
        self.assertTrue(info["is_stale"])

        # Another session can re-acquire stale lease
        new_lease = acquire_draft_lease(self.root, rel_path, "session-new", "New Editor", timeout_seconds=60)
        self.assertEqual(new_lease["session_id"], "session-new")

        # Release new_lease, then acquire an expired lease to test sweep
        release_draft_lease(self.root, rel_path, "session-new")
        acquire_draft_lease(self.root, rel_path, "session-old2", "Old2", timeout_seconds=-1)
        recovered = recover_stale_leases(self.root)
        self.assertIn(rel_path, recovered)
        self.assertIsNone(get_draft_lease(self.root, rel_path))

    def test_preserve_conflict_record(self):
        job = {
            "job_id": "job-123",
            "spec": {
                "task": "article",
                "batch": "Batch_001",
            },
        }
        draft = {
            "schema_version": 2,
            "kind": "automation-draft",
            "job_id": "job-123",
            "input_fingerprint": "abc",
            "task": "article",
            "payload": {"article": "# Title\nContent", "metadata": {}, "concept": "Idea", "research_sources": ["source1"]},
        }
        preserve_conflict_record(self.root, job, draft, "Concurrent editor change preserved before write: article.md")

        conflict_path = self.root / "work" / "v2" / "automation" / "jobs" / "job-123" / "apply-conflict.json"
        self.assertTrue(conflict_path.exists())

        conflict_record = read_document(conflict_path)
        self.assertEqual(conflict_record["job_id"], "job-123")
        self.assertEqual(conflict_record["kind"], "apply-conflict-summary")
        self.assertIn("Concurrent editor change", conflict_record["reason"])
        self.assertEqual(conflict_record["retained_draft"], draft)


if __name__ == "__main__":
    unittest.main()
