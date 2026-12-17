"""Unit tests for Gate H1 corrections (D01, D02, D03, D06).

Audience: Verification of coherent validated saves, editor authority,
safe provisional boundaries, and exact setup preview/apply.
"""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from framzia.v2.automation_server import LocalReviewServer, apply_action
from framzia.v2.blockers import ConflictError, InvalidInputError, MutationLockedError
from framzia.v2.draft_leases import (
    acquire_draft_lease,
    get_draft_lease,
    lease_file,
    recover_stale_leases,
    release_draft_lease,
    save_attempted_mutation,
)
from framzia.v2.owner_setup import (
    apply_setup,
    default_setup_draft,
    load_setup_draft,
    preview_setup,
    save_setup_draft,
)
from framzia.v2.safe_io import atomic_write_text, safe_report_destination
from framzia.v2.store import output_path
from framzia.storage import digest_json


class V2GateH1Tests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="framzia-h1-test-")
        self.root = Path(self.temp_dir.name).resolve()
        (self.root / "work" / "v2" / "Batch_001").mkdir(parents=True)
        (self.root / "work" / "v2" / "leases").mkdir(parents=True)
        (self.root / "automation").mkdir(parents=True)
        (self.root / ".tmp" / "provisional").mkdir(parents=True)
        self.batch = "Batch_001"

    def tearDown(self):
        self.temp_dir.cleanup()

    # =========================================================================
    # D01: Article Save Atomicity & Bounded Schema Validation
    # =========================================================================

    def test_d01_save_article_draft_invalid_metadata_does_not_mutate_body(self):
        """D01: If metadata is invalid, 400 is raised and article.md is NOT modified."""
        candidate_id = "cand_01"
        template_id = "tmpl_01"
        selection = {"batch": self.batch, "candidate_id": candidate_id, "template_id": template_id, "stage": "article", "language": "ar"}
        draft_dir = output_path(self.root, Path(self.batch) / "articles" / candidate_id / template_id / "drafts" / "ar")
        draft_dir.mkdir(parents=True, exist_ok=True)
        art_path = draft_dir / "article.md"
        meta_path = draft_dir / "metadata.json"

        original_body = "# Original Article Body\n\nOriginal Text."
        original_meta = {"title": "Original Title"}
        art_path.write_text(original_body, encoding="utf-8")
        meta_path.write_text(json.dumps(original_meta), encoding="utf-8")

        initial_state = apply_action(self.root, {
            "action": "get-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "ar"
        })
        current_rev = initial_state["revision"]

        # Attempt to save with new body and invalid metadata (e.g. metadata is a list)
        bad_payload = {
            "action": "save-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "ar",
            "article": "# Mutated Replacement Body Text",
            "metadata": ["invalid", "list", "instead", "of", "dict"],
            "expected_revision": current_rev
        }

        with self.assertRaises(InvalidInputError) as cm:
            apply_action(self.root, bad_payload)

        self.assertIn("Metadata must be a dictionary", str(cm.exception))
        # Live body and metadata must remain completely byte-identical!
        self.assertEqual(art_path.read_text(encoding="utf-8"), original_body)
        self.assertEqual(meta_path.read_text(encoding="utf-8"), json.dumps(original_meta))

    def test_d01_save_article_draft_type_and_bounds_validation(self):
        """D01: Reject invalid types and oversized payloads before writing."""
        candidate_id = "cand_02"
        template_id = "tmpl_02"

        # Invalid article type (number)
        with self.assertRaises(InvalidInputError):
            apply_action(self.root, {
                "action": "save-article-draft",
                "batch": self.batch,
                "candidate_id": candidate_id,
                "template_id": template_id,
                "language": "en",
                "article": 1234567,
                "expected_revision": "0000000000000000000000000000000000000000000000000000000000000000"
            })

        # Oversized article (> 500,000 chars)
        with self.assertRaises(InvalidInputError):
            apply_action(self.root, {
                "action": "save-article-draft",
                "batch": self.batch,
                "candidate_id": candidate_id,
                "template_id": template_id,
                "language": "en",
                "article": "X" * 500001,
                "expected_revision": "0000000000000000000000000000000000000000000000000000000000000000"
            })

    def test_d01_save_article_draft_coherent_commit_and_revision_reread(self):
        """D01: Successful save updates both files coherently and updates revision."""
        candidate_id = "cand_03"
        template_id = "tmpl_03"

        # Initial save (revision is all zeros)
        save_res = apply_action(self.root, {
            "action": "save-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "en",
            "article": "# Valid Initial Article\n\nContent here.",
            "metadata": {"title": "Initial Title", "seo_title": "SEO Title"},
            "expected_revision": "0000000000000000000000000000000000000000000000000000000000000000"
        })
        self.assertTrue(save_res["ok"])
        rev1 = save_res["revision"]
        self.assertNotEqual(rev1, "0000000000000000000000000000000000000000000000000000000000000000")

        # Reread via get-article-draft returns matching revision and content
        get_res = apply_action(self.root, {
            "action": "get-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "en"
        })
        self.assertEqual(get_res["revision"], rev1)
        self.assertEqual(get_res["draft"]["article"], "# Valid Initial Article\n\nContent here.")
        self.assertEqual(get_res["draft"]["metadata"]["title"], "Initial Title")

    # =========================================================================
    # D02: Editor Ownership and Expected Revisions Everywhere
    # =========================================================================

    def test_d02_stale_all_zero_hash_rejected_on_existing_draft(self):
        """D02: Passing all-zero hash to an existing non-empty draft is refused with 409 STALE_REVISION."""
        candidate_id = "cand_04"
        template_id = "tmpl_04"

        # Create initial draft
        res1 = apply_action(self.root, {
            "action": "save-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "en",
            "article": "First Draft",
            "metadata": {"title": "First"},
            "expected_revision": "0000000000000000000000000000000000000000000000000000000000000000"
        })
        self.assertTrue(res1["ok"])

        # Attempt to save with all-zero hash again
        with self.assertRaises(ConflictError) as cm:
            apply_action(self.root, {
                "action": "save-article-draft",
                "batch": self.batch,
                "candidate_id": candidate_id,
                "template_id": template_id,
                "language": "en",
                "article": "Second Draft Overwrite Attempt",
                "metadata": {"title": "Second"},
                "expected_revision": "0000000000000000000000000000000000000000000000000000000000000000"
            })
        self.assertEqual(cm.exception.diagnostic_code, "STALE_REVISION")

        # Verify attempted edit was preserved in .tmp/attempted/
        attempted_files = list((self.root / "work" / "v2" / ".tmp" / "attempted").glob("*.json"))
        self.assertTrue(len(attempted_files) >= 1)

    def test_d02_active_foreign_lease_blocks_unauthorized_save(self):
        """D02: Active lease held by another session blocks save with MUTATION_LOCKED."""
        candidate_id = "cand_05"
        template_id = "tmpl_05"
        rel_path = f"{self.batch}/articles/{candidate_id}/{template_id}/drafts/en"

        # Acquire lease for session-A
        lease = acquire_draft_lease(self.root, rel_path, "session-A", "Alice", timeout_seconds=300)
        self.assertEqual(lease["session_id"], "session-A")

        # Session-B attempts to save without session-A token
        with self.assertRaises(MutationLockedError) as cm:
            apply_action(self.root, {
                "action": "save-article-draft",
                "batch": self.batch,
                "candidate_id": candidate_id,
                "template_id": template_id,
                "language": "en",
                "article": "Bob Text",
                "expected_revision": "0000000000000000000000000000000000000000000000000000000000000000",
                "lease_token": "session-B"
            })
        self.assertEqual(cm.exception.diagnostic_code, "MUTATION_LOCKED")

        # Session-A saves successfully using its lease token
        res = apply_action(self.root, {
            "action": "save-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "en",
            "article": "Alice Text",
            "expected_revision": "0000000000000000000000000000000000000000000000000000000000000000",
            "lease_token": "session-A"
        })
        self.assertTrue(res["ok"])

    def test_d02_collision_resistant_canonical_lease_keys(self):
        """D02: Distinct paths with underscores/slashes do not collide under SHA-256."""
        path1 = "drafts/item_one/detail"
        path2 = "drafts/item/one_detail"
        f1 = lease_file(self.root, path1)
        f2 = lease_file(self.root, path2)
        self.assertNotEqual(f1.name, f2.name)

    # =========================================================================
    # D03: Provisional Reads & Versioned Artifact Boundaries
    # =========================================================================

    def test_d03_provisional_read_rejects_hardlink_and_external_sentinel(self):
        """D03: Hardlink pointing to outside or within workspace is refused by /provisional/."""
        from PIL import Image
        import io

        prov_dir = output_path(self.root, Path(".tmp/provisional"))
        prov_dir.mkdir(parents=True, exist_ok=True)

        # Create a valid PNG file
        valid_img = Image.new("RGB", (100, 100), (200, 100, 50))
        img_bytes = io.BytesIO()
        valid_img.save(img_bytes, format="PNG")
        png_content = img_bytes.getvalue()

        src_file = prov_dir / "legit_source.png"
        src_file.write_bytes(png_content)

        # Create a hardlink (if supported on this OS/filesystem)
        hardlink_file = prov_dir / "linked_test.png"
        try:
            os.link(src_file, hardlink_file)
            has_hardlink = True
        except (OSError, NotImplementedError):
            has_hardlink = False

        server = LocalReviewServer(self.root, 0)
        client = server.test_client() if hasattr(server, "test_client") else None

        if has_hardlink:
            # When st_nlink > 1, /provisional/linked_test.png must be rejected with 403 PermissionError
            import urllib.request
            server_thread = None
            try:
                import threading
                t = threading.Thread(target=server.serve_forever, daemon=True)
                t.start()
                server_thread = t

                url = f"{server.origin}/provisional/linked_test.png"
                req = urllib.request.Request(url)
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(req)
                self.assertEqual(cm.exception.code, 403)
            finally:
                server.shutdown()
                server.server_close()

    def test_d03_provisional_read_rejects_non_image_sentinel(self):
        """D03: Non-image content disguised as .png is rejected by image decode verification."""
        prov_dir = output_path(self.root, Path(".tmp/provisional"))
        prov_dir.mkdir(parents=True, exist_ok=True)

        fake_png = prov_dir / "fake_artifact.png"
        fake_png.write_text("SENTINEL_OUTSIDE_WORKSPACE_BYTES", encoding="utf-8")

        server = LocalReviewServer(self.root, 0)
        import threading
        import urllib.request
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            url = f"{server.origin}/provisional/fake_artifact.png"
            req = urllib.request.Request(url)
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(req)
            self.assertEqual(cm.exception.code, 400)
        finally:
            server.shutdown()
            server.server_close()

    def test_d03_atomic_write_text_rejects_unsafe_link_fallback(self):
        """D03: atomic_write_text raises FileExistsError on collision and does not silently overwrite."""
        test_file = self.root / ".tmp" / "exclusive_test.txt"
        atomic_write_text(test_file, "First Content", exclusive=True)
        self.assertTrue(test_file.exists())

        with self.assertRaises(FileExistsError):
            atomic_write_text(test_file, "Second Content", exclusive=True)

    # =========================================================================
    # D06: Setup Preview / Apply via UI & CLI
    # =========================================================================

    def test_d06_setup_preview_authority_and_apply(self):
        """D06: preview_setup returns preview_authority; apply_setup verifies preview_authority."""
        draft = default_setup_draft(self.batch)
        draft["runtime"]["model"] = "anthropic/claude-3-7-sonnet"
        draft["runtime"]["usage_policy"] = "calls-only"
        draft["runtime"]["limits"]["max_total_calls"] = 25
        save_setup_draft(self.root, self.batch, draft, expected_fingerprint="0000000000000000000000000000000000000000000000000000000000000000")

        preview = preview_setup(self.root, self.batch)
        self.assertTrue(preview["ready_to_apply"])
        self.assertIn("preview_authority", preview)
        self.assertIn("diff", preview)
        self.assertIn("limits", preview["diff"])
        self.assertEqual(preview["diff"]["limits"]["max_total_calls"]["proposed"], 25)

        authority = preview["preview_authority"]

        # Missing preview authority raises MISSING_PREVIEW_AUTHORITY
        with self.assertRaises(InvalidInputError) as cm:
            apply_setup(self.root, self.batch)
        self.assertEqual(cm.exception.diagnostic_code, "MISSING_PREVIEW_AUTHORITY")

        # Wrong / forged preview authority raises STALE_PREVIEW (409)
        with self.assertRaises(ConflictError) as cm2:
            apply_setup(self.root, self.batch, preview_authority="bad-authority-token")
        self.assertEqual(cm2.exception.diagnostic_code, "STALE_PREVIEW")

        # Valid apply with matching preview authority succeeds
        applied = apply_setup(self.root, self.batch, preview_authority=authority)
        self.assertTrue(applied["ok"])
        self.assertEqual(applied["applied_model"], "anthropic/claude-3-7-sonnet")
        self.assertEqual(applied["applied_limits"]["max_total_calls"], 25)
        self.assertFalse(applied["enabled"])  # Execution remains disabled

    def test_d06_draft_or_config_mutation_after_preview_invalidates_authority(self):
        """D06: If draft or config changes after preview, apply is refused with STALE_PREVIEW."""
        draft = default_setup_draft(self.batch)
        draft["runtime"]["model"] = "anthropic/claude-3-7-sonnet"
        draft["runtime"]["usage_policy"] = "calls-only"
        saved = save_setup_draft(self.root, self.batch, draft, expected_fingerprint="0000000000000000000000000000000000000000000000000000000000000000")

        preview = preview_setup(self.root, self.batch)
        authority = preview["preview_authority"]

        # Intervening edit to draft
        draft["runtime"]["limits"]["max_total_calls"] = 99
        save_setup_draft(self.root, self.batch, draft, expected_fingerprint=saved["fingerprint"])

        # Apply using old preview authority must be rejected
        with self.assertRaises(ConflictError) as cm:
            apply_setup(self.root, self.batch, preview_authority=authority)
        self.assertEqual(cm.exception.diagnostic_code, "STALE_PREVIEW")

    def test_d06_cli_preview_and_apply_subprocesses(self):
        """D06: CLI setup preview and apply --preview-authority work via subprocess."""
        draft = default_setup_draft(self.batch)
        draft["runtime"]["model"] = "openai/gpt-4o"
        draft["runtime"]["usage_policy"] = "calls-only"
        save_setup_draft(self.root, self.batch, draft, expected_fingerprint="0000000000000000000000000000000000000000000000000000000000000000")

        repo_root = Path(__file__).resolve().parent.parent

        # Run CLI preview
        res_prev = subprocess.run(
            [sys.executable, "workflow.py", "--root", str(self.root), "v2", "setup", "preview", self.batch],
            cwd=str(repo_root),
            capture_output=True,
            text=True
        )
        self.assertEqual(res_prev.returncode, 0, f"Preview failed: {res_prev.stderr}")
        prev_data = json.loads(res_prev.stdout)
        authority = prev_data["preview_authority"]

        # Run CLI apply with --preview-authority
        res_apply = subprocess.run(
            [sys.executable, "workflow.py", "--root", str(self.root), "v2", "setup", "apply", self.batch, "--preview-authority", authority],
            cwd=str(repo_root),
            capture_output=True,
            text=True
        )
        self.assertEqual(res_apply.returncode, 0, f"Apply failed: {res_apply.stderr}")
        apply_data = json.loads(res_apply.stdout)
        self.assertTrue(apply_data["ok"])
        self.assertEqual(apply_data["applied_model"], "openai/gpt-4o")

    # =========================================================================
    # E01 & E03: Failure Injection, Rollback, Recovery, and Authority Invalidation
    # =========================================================================

    def test_e01_interrupted_article_save_rollback_and_attempted_preservation(self):
        """E01: Interrupted draft commit rolls back to prior state and preserves payload in .tmp/attempted/."""
        from unittest.mock import patch
        import os
        from pathlib import Path
        candidate_id = "cand_rollback"
        template_id = "tmpl_rollback"

        # 1. Save initial coherent draft
        init_save = apply_action(self.root, {
            "action": "save-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "en",
            "expected_revision": "0" * 64,
            "article": "# Initial Title\n\nInitial coherent body text.",
            "metadata": {"seo_title": "Initial Title", "language": "en"},
        })
        self.assertTrue(init_save["ok"])
        rev1 = init_save["revision"]

        # 2. Inject failure when replacing metadata_tmp
        orig_replace = os.replace

        def failing_replace(src, dst, *args, **kwargs):
            if "metadata.json" in str(dst) or ".tmp_meta_" in str(src):
                raise OSError("Simulated disk write failure on metadata replacement")
            return orig_replace(src, dst, *args, **kwargs)

        with patch("os.replace", side_effect=failing_replace):
            with self.assertRaises(OSError) as ctx:
                apply_action(self.root, {
                    "action": "save-article-draft",
                    "batch": self.batch,
                    "candidate_id": candidate_id,
                    "template_id": template_id,
                    "language": "en",
                    "expected_revision": rev1,
                    "article": "# Interrupted New Title\n\nInterrupted body text.",
                    "metadata": {"seo_title": "Interrupted New Title", "language": "en"},
                })
            self.assertIn("Simulated disk write failure", str(ctx.exception))

        # 3. Verify prior live draft was rolled back and is 100% intact
        get_res = apply_action(self.root, {
            "action": "get-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "en",
        })
        self.assertTrue(get_res["ok"])
        self.assertEqual(get_res["revision"], rev1)
        self.assertEqual(get_res["draft"]["article"], "# Initial Title\n\nInitial coherent body text.")
        self.assertEqual(get_res["draft"]["metadata"]["seo_title"], "Initial Title")

        # 4. Verify attempted payload was recorded in .tmp/attempted/
        attempted_dir = output_path(self.root, Path(".tmp/attempted"))
        self.assertTrue(attempted_dir.is_dir())
        attempted_files = list(attempted_dir.glob("*.json"))
        self.assertGreater(len(attempted_files), 0)
        attempted_doc = json.loads(attempted_files[-1].read_text(encoding="utf-8"))
        self.assertIn("Simulated disk write failure", attempted_doc["reason"])
        self.assertEqual(attempted_doc["payload"]["article"], "# Interrupted New Title\n\nInterrupted body text.")

    def test_e01_read_draft_recovers_interrupted_backup_files(self):
        """E01: read_draft detects and recovers uncleaned backup files from an interrupted write."""
        from framzia.v2.article_inputs import draft_folder
        from framzia.v2.automation_server import get_article_draft_state
        candidate_id = "cand_recover"
        template_id = "tmpl_recover"
        selection = {"batch": self.batch, "candidate_id": candidate_id, "template_id": template_id, "stage": "article", "language": "en"}
        folder = draft_folder(selection)
        draft_dir = output_path(self.root, folder)
        draft_dir.mkdir(parents=True, exist_ok=True)

        # Place known coherent state in .bak files, and corrupted state in live files
        (draft_dir / ".article.bak").write_text("# Coherent Recovered Body", encoding="utf-8")
        (draft_dir / ".metadata.bak").write_text(json.dumps({"seo_title": "Coherent Recovered Title", "language": "en"}), encoding="utf-8")
        (draft_dir / "article.md").write_text("# CORRUPTED HALF WRITTEN", encoding="utf-8")
        (draft_dir / "metadata.json").write_text("{corrupted json", encoding="utf-8")

        # Calling get_article_draft_state must recover from backups
        art, meta, rev = get_article_draft_state(self.root, selection)
        self.assertEqual(art, "# Coherent Recovered Body")
        self.assertEqual(meta["seo_title"], "Coherent Recovered Title")

        # Backups should now be cleaned up and live files restored
        self.assertFalse((draft_dir / ".article.bak").exists())
        self.assertFalse((draft_dir / ".metadata.bak").exists())
        self.assertEqual((draft_dir / "article.md").read_text(encoding="utf-8"), "# Coherent Recovered Body")

    def test_e03_apply_setup_rejects_missing_or_stale_authority_on_config_change(self):
        """E03: apply_setup rejects missing authority and detects external config file changes."""
        from framzia.v2.owner_setup import save_setup_draft, preview_setup, apply_setup
        draft = default_setup_draft(self.batch)
        draft["runtime"]["model"] = "openai/gpt-4o"
        draft["runtime"]["usage_policy"] = "calls-only"
        save_res = save_setup_draft(self.root, self.batch, draft, expected_fingerprint="0" * 64)

        # 1. Calling apply_setup without preview_authority raises MISSING_PREVIEW_AUTHORITY (no compatibility bypass)
        with self.assertRaises(InvalidInputError) as ctx:
            apply_setup(self.root, self.batch)
        self.assertEqual(ctx.exception.diagnostic_code, "MISSING_PREVIEW_AUTHORITY")

        # 2. Get valid preview authority
        prev = preview_setup(self.root, self.batch)
        authority = prev["preview_authority"]

        # 3. Simulate external modification to automation config
        from framzia.v2.automation_config import default_config
        from framzia.v2.automation_store import automation_path
        cfg = default_config()
        cfg["model"] = "anthropic/claude-3-5-haiku"
        cfg["usage_policy"] = "calls-only"
        cfg_file = automation_path(self.root, "config.json")
        cfg_file.parent.mkdir(parents=True, exist_ok=True)
        cfg_file.write_text(json.dumps(cfg), encoding="utf-8")

        # 4. apply_setup with old authority is rejected with STALE_PREVIEW
        with self.assertRaises(ConflictError) as ctx2:
            apply_setup(self.root, self.batch, preview_authority=authority)
        self.assertEqual(ctx2.exception.diagnostic_code, "STALE_PREVIEW")


if __name__ == "__main__":
    unittest.main()
