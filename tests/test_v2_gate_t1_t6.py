"""Verification tests for findings T01-T06 from five-delivery review (2026-10-26)."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from framzia.v2.article_inputs import draft_folder
from framzia.v2.article_versions import read_draft
from framzia.v2.automation_server import apply_action, get_article_draft_state
from framzia.v2.release import verify_release_manifest
from framzia.v2.safe_io import (
    atomic_write_draft_pair,
    recover_coherent_draft_state,
    validate_safe_draft_file,
)
from framzia.v2.store import output_path, read_document
from framzia.v2.wall_templates import prepare_template, provisional_render


class V2GateT1T6Tests(unittest.TestCase):
    """Regressions for T01-T06."""

    def test_t01_outside_hardlink_read_and_recovery_refused(self):
        """T01: Hardlinked article.md cannot read outside bytes or overwrite outside target."""
        with tempfile.TemporaryDirectory(prefix="framzia-t01-link-") as tmp:
            parent = Path(tmp)
            root = parent / "workspace"
            root.mkdir()
            outside = parent / "outside.txt"
            outside.write_text("SYNTHETIC ONLY OUTSIDE SENTINEL", encoding="utf-8")

            sel = {"batch": "Batch_001", "candidate_id": "candidate-a", "template_id": "template-a", "language": "en"}
            folder = output_path(root, draft_folder(sel))
            folder.mkdir(parents=True)

            # Hardlink article.md to outside target
            try:
                os.link(outside, folder / "article.md")
            except OSError:
                self.skipTest("Host cannot create file hard links.")

            (folder / "metadata.json").write_text(json.dumps({"title": "SYNTHETIC ONLY"}), encoding="utf-8")

            # 1. get-article-draft must refuse without returning outside bytes
            with self.assertRaises(ValueError):
                get_article_draft_state(root, sel)
            self.assertEqual(outside.read_text(encoding="utf-8"), "SYNTHETIC ONLY OUTSIDE SENTINEL")

            # 2. Add backups: recovery must refuse before writing to outside hardlink
            (folder / ".article.bak").write_text("SYNTHETIC ONLY REPLACEMENT", encoding="utf-8")
            (folder / ".metadata.bak").write_text(json.dumps({"title": "SYNTHETIC ONLY backup"}), encoding="utf-8")
            (folder / ".commit.json").unlink(missing_ok=True)

            with self.assertRaises(ValueError):
                get_article_draft_state(root, sel)
            self.assertEqual(outside.read_text(encoding="utf-8"), "SYNTHETIC ONLY OUTSIDE SENTINEL")

    def test_t02_failed_rollback_recovers_coherent_old_without_mixed_pair(self):
        """T02: Injected failure during publication/rollback recovers coherent old, never mixed pair."""
        with tempfile.TemporaryDirectory(prefix="framzia-t02-rollback-") as tmp:
            root = Path(tmp)
            sel = {"batch": "Batch_001", "candidate_id": "c", "template_id": "t", "language": "en"}
            old = apply_action(root, {
                "action": "save-article-draft",
                **sel,
                "article": "# OLD SYNTHETIC ONLY",
                "metadata": {"title": "OLD SYNTHETIC ONLY"},
                "expected_revision": "0" * 64,
            })

            original_replace = os.replace

            def fail_commit_and_partial_rollback(src, dst, *args, **kwargs):
                name = Path(src).name
                if name in (".commit.staging", ".metadata.bak"):
                    raise PermissionError("SYNTHETIC ONLY publication/rollback failure")
                return original_replace(src, dst, *args, **kwargs)

            try:
                with patch("os.replace", side_effect=fail_commit_and_partial_rollback):
                    apply_action(root, {
                        "action": "save-article-draft",
                        **sel,
                        "article": "# NEW SYNTHETIC ONLY",
                        "metadata": {"title": "NEW SYNTHETIC ONLY"},
                        "expected_revision": old["revision"],
                    })
            except OSError:
                pass

            art, meta, rev = get_article_draft_state(root, sel)
            self.assertEqual(art, "# OLD SYNTHETIC ONLY")
            self.assertEqual(meta.get("title"), "OLD SYNTHETIC ONLY")
            self.assertNotEqual(art, "# NEW SYNTHETIC ONLY")
            self.assertNotEqual(meta.get("title"), "NEW SYNTHETIC ONLY")

            folder = output_path(root, draft_folder(sel))
            remaining_baks = [p.name for p in folder.glob(".*bak")]
            self.assertEqual(remaining_baks, [])

    def test_t03_clean_staging_refuses_ancestor_and_existing_destinations(self):
        """T03: Clean staging refuses ancestor and existing destinations; never deletes source data."""
        from framzia.v2.release import stage_clean_source
        with tempfile.TemporaryDirectory(prefix="framzia-t03-staging-") as tmp:
            parent = Path(tmp).resolve()
            fake_repo = parent / "workspace"
            fake_repo.mkdir()
            sentinel = fake_repo / "README.md"
            sentinel.write_text("SYNTHETIC ONLY fake workspace sentinel", encoding="utf-8")

            # 1. Staging to parent (ancestor containing repo) must be rejected
            with self.assertRaises(ValueError) as ctx1:
                stage_clean_source(parent, repo_root=fake_repo)
            self.assertIn("already exists", str(ctx1.exception))
            self.assertTrue(sentinel.exists(), "Fake workspace sentinel must survive untouched")

            # 2. Staging to a non-ancestor existing directory must be rejected
            other_exist = parent / "existing_dir"
            other_exist.mkdir()
            with self.assertRaises(ValueError) as ctx2:
                stage_clean_source(other_exist, repo_root=fake_repo)
            self.assertIn("already exists", str(ctx2.exception))
            self.assertTrue(sentinel.exists(), "Fake workspace sentinel must survive untouched")

    def test_t05_candidate_provisional_render_schema_and_artwork_resolution(self):
        """T05: Candidate-bound provisional render accepts selection context and fails visibly on unavailable candidate."""
        with tempfile.TemporaryDirectory(prefix="framzia-t05-preview-") as tmp:
            root = Path(tmp)
            prep = prepare_template(root, "Batch_001", 6)
            draft = read_document(root / prep["draft_path"])

            # 1. Non-existent candidate fails visibly with clear resolution error, NOT unknown fields ['candidate_id']
            with self.assertRaises(ValueError) as ctx:
                apply_action(root, {
                    "action": "preview-provisional-template",
                    "batch": "Batch_001",
                    "candidate_id": "candidate-nonexistent",
                    "draft": draft,
                })
            err_msg = str(ctx.exception)
            self.assertNotIn("unknown fields ['candidate_id']", err_msg)
            self.assertIn("Run 'v2 prepare Batch_001'", err_msg)

            # 2. Explicit example mode succeeds and renders placeholders
            res = apply_action(root, {
                "action": "preview-provisional-template",
                "batch": "Batch_001",
                "example_mode": True,
                "draft": draft,
            })
            self.assertTrue(res.get("ok"))
            self.assertTrue(res.get("preview", {}).get("full_url", "").startswith("/provisional/"))


if __name__ == "__main__":
    unittest.main()
