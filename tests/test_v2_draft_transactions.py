"""T02 real-file save/recovery regressions; synthetic content is never consent."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from framzia.v2.article_inputs import draft_folder
from framzia.v2.automation_server import apply_action, get_article_draft_state
from framzia.v2.safe_io import atomic_write_draft_pair, recover_coherent_draft_state
from framzia.v2.store import output_path


OLD_BODY = "# OLD SYNTHETIC ONLY\n\nPrior body."
NEW_BODY = "# NEW SYNTHETIC ONLY\n\nAttempted body."
OLD_META = {"title": "OLD SYNTHETIC ONLY", "language": "en"}
NEW_META = {"title": "NEW SYNTHETIC ONLY", "language": "en"}
SELECTION = {"batch": "Batch_001", "candidate_id": "candidate-a", "template_id": "template-a", "language": "en"}


class DraftTransactionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="framzia-t02-transaction-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.folder = output_path(self.root, draft_folder(SELECTION))

    def save(self, body, metadata, revision):
        return apply_action(self.root, {"action": "save-article-draft", **SELECTION,
                                       "article": body, "metadata": metadata, "expected_revision": revision})

    def assert_pair(self, body, metadata):
        actual = get_article_draft_state(self.root, SELECTION)
        self.assertEqual(actual[:2], (body, metadata))
        commit = json.loads((self.folder / ".commit.json").read_text(encoding="utf-8"))
        self.assertEqual(commit["revision"], actual[2])
        for filename, key in (("article.md", "article_sha256"), ("metadata.json", "metadata_sha256")):
            self.assertEqual(hashlib.sha256((self.folder / filename).read_bytes()).hexdigest(), commit[key])

    def test_cleanup_interruption_after_committed_save_never_rolls_back_any_member(self):
        # T02, 2026-11-04: a cleanup fault used to certify NEW body + OLD metadata.
        for filename in (".article.bak", ".metadata.bak", ".commit.bak", ".transaction.json"):
            with self.subTest(filename=filename):
                old = self.save(OLD_BODY, OLD_META, get_article_draft_state(self.root, SELECTION)[2])
                native_unlink = Path.unlink
                failed = []
                def fail_once(path, *args, **kwargs):
                    if path.name == filename and path.exists() and not failed:
                        failed.append(filename)
                        raise PermissionError("SYNTHETIC ONLY committed cleanup interruption")
                    return native_unlink(path, *args, **kwargs)
                with patch.object(Path, "unlink", fail_once):
                    result = self.save(NEW_BODY, NEW_META, old["revision"])
                self.assertTrue(result["saved"])
                self.assertEqual(failed, [filename], "Fault must actually execute at the existing cleanup member")
                self.assert_pair(NEW_BODY, NEW_META)
                self.assertFalse(list(self.folder.glob("*.bak")))

    def test_each_failed_publication_restores_exact_prior_pair_or_initial_empty_state(self):
        for initial in (True, False):
            for filename in (".transaction.staging", ".article.staging", ".metadata.staging", ".commit.staging"):
                with self.subTest(initial=initial, filename=filename):
                    with tempfile.TemporaryDirectory(prefix="framzia-t02-publication-") as tmp:
                        folder = Path(tmp)
                        old_revision = "0" * 64
                        if not initial:
                            old_revision = atomic_write_draft_pair(folder, OLD_BODY, OLD_META)["revision"]
                        native_replace = os.replace
                        def refuse_publication(src, dst):
                            if Path(src).name == filename:
                                raise PermissionError("SYNTHETIC ONLY publication interruption")
                            return native_replace(src, dst)
                        with patch("os.replace", side_effect=refuse_publication):
                            with self.assertRaisesRegex(OSError, "publication interruption"):
                                atomic_write_draft_pair(folder, NEW_BODY, NEW_META, old_revision)
                        content = recover_coherent_draft_state(folder)
                        expected = ("", {}, "0" * 64) if initial else (OLD_BODY, OLD_META, old_revision)
                        self.assertEqual(content, expected)

    def test_repeated_recovery_interruptions_preserve_original_backup_bytes(self):
        old = self.save(OLD_BODY, OLD_META, "0" * 64)
        native_replace = os.replace
        def refuse_publication_and_metadata_recovery(src, dst):
            if Path(src).name in (".commit.staging", ".metadata.recovery"):
                raise PermissionError("SYNTHETIC ONLY repeated recovery interruption")
            return native_replace(src, dst)
        with patch("os.replace", side_effect=refuse_publication_and_metadata_recovery):
            with self.assertRaises(OSError):
                self.save(NEW_BODY, NEW_META, old["revision"])
            backup_bytes = {name: (self.folder / name).read_bytes()
                            for name in (".article.bak", ".metadata.bak", ".commit.bak")}
            for _ in range(2):
                with self.assertRaises(OSError):
                    get_article_draft_state(self.root, SELECTION)
                self.assertEqual({name: (self.folder / name).read_bytes() for name in backup_bytes}, backup_bytes)
        self.assert_pair(OLD_BODY, OLD_META)

    def test_partial_backup_stage_or_marker_write_never_changes_prior_committed_content(self):
        preparation_files = (".article.bak", ".metadata.bak", ".commit.bak", ".article.staging",
                             ".metadata.staging", ".commit.staging", ".transaction.staging")
        for initial in (True, False):
            for filename in preparation_files:
                if initial and filename.endswith(".bak"):
                    continue
                with self.subTest(initial=initial, filename=filename), tempfile.TemporaryDirectory(prefix="framzia-t02-preparation-") as tmp:
                    folder = Path(tmp)
                    revision = "0" * 64 if initial else atomic_write_draft_pair(folder, OLD_BODY, OLD_META)["revision"]
                    native_open = Path.open
                    faults = []
                    def partial_file_failure(path, mode="r", *args, **kwargs):
                        if path.name == filename and mode in ("r+b", "xb"):
                            with native_open(path, mode, *args, **kwargs) as partial:
                                partial.write(b"SYNTHETIC ONLY PARTIAL FILE")
                            faults.append(filename)
                            raise OSError("SYNTHETIC ONLY partial preparation write")
                        return native_open(path, mode, *args, **kwargs)
                    with patch.object(Path, "open", partial_file_failure), self.assertRaises(OSError):
                        atomic_write_draft_pair(folder, NEW_BODY, NEW_META, revision)
                    self.assertEqual(faults, [filename])
                    self.assertEqual(recover_coherent_draft_state(folder), ("", {}, "0" * 64) if initial else (OLD_BODY, OLD_META, revision))

    def test_every_recovery_publication_can_be_interrupted_and_retried_without_consuming_backups(self):
        for failed_member in (".article.recovery", ".metadata.recovery", ".commit.recovery"):
            with self.subTest(failed_member=failed_member), tempfile.TemporaryDirectory(prefix="framzia-t02-recovery-") as tmp:
                folder = Path(tmp)
                revision = atomic_write_draft_pair(folder, OLD_BODY, OLD_META)["revision"]
                native_replace = os.replace
                def fail_recovery(src, dst):
                    if Path(src).name in (".commit.staging", failed_member):
                        raise PermissionError("SYNTHETIC ONLY recovery publication failure")
                    return native_replace(src, dst)
                with patch("os.replace", side_effect=fail_recovery):
                    with self.assertRaises(OSError):
                        atomic_write_draft_pair(folder, NEW_BODY, NEW_META, revision)
                    self.assertTrue(all((folder / name).exists() for name in (".article.bak", ".metadata.bak", ".commit.bak")))
                    for _ in range(2):
                        if failed_member == ".commit.recovery":
                            # Both old members already match the unchanged old commit.
                            self.assertEqual(recover_coherent_draft_state(folder), (OLD_BODY, OLD_META, revision))
                        else:
                            with self.assertRaises(OSError):
                                recover_coherent_draft_state(folder)
                            self.assertTrue(all((folder / name).exists() for name in (".article.bak", ".metadata.bak", ".commit.bak")))
                self.assertEqual(recover_coherent_draft_state(folder), (OLD_BODY, OLD_META, revision))

    def test_process_death_after_commit_preserves_complete_new_revision(self):
        class SyntheticProcessDeath(BaseException):
            pass
        old = self.save(OLD_BODY, OLD_META, "0" * 64)
        native_unlink = Path.unlink
        def die_during_cleanup(path, *args, **kwargs):
            if path.name == ".metadata.bak" and path.exists():
                raise SyntheticProcessDeath()
            return native_unlink(path, *args, **kwargs)
        with patch.object(Path, "unlink", die_during_cleanup), self.assertRaises(SyntheticProcessDeath):
            self.save(NEW_BODY, NEW_META, old["revision"])
        self.assert_pair(NEW_BODY, NEW_META)

    def test_new_transaction_and_recovery_files_refuse_outside_hardlinks_before_io(self):
        outside = self.root / "outside-sentinel.txt"
        outside.write_bytes(b"SYNTHETIC ONLY OUTSIDE SENTINEL")
        self.folder.mkdir(parents=True)
        for filename in (".transaction.json", ".transaction.staging", ".article.recovery", ".metadata.recovery", ".commit.recovery"):
            with self.subTest(filename=filename):
                linked = self.folder / filename
                try:
                    os.link(outside, linked)
                except OSError:
                    self.skipTest("Host cannot create hard links.")
                with self.assertRaises(ValueError):
                    get_article_draft_state(self.root, SELECTION)
                self.assertEqual(outside.read_bytes(), b"SYNTHETIC ONLY OUTSIDE SENTINEL")
                linked.unlink()

    def test_file_swapped_for_hardlink_at_open_is_refused_before_outside_read(self):
        self.save(OLD_BODY, OLD_META, "0" * 64)
        outside = self.root / "outside-sentinel.txt"
        outside.write_bytes(b"SYNTHETIC ONLY OUTSIDE SENTINEL")
        native_open = Path.open
        swapped = []
        def swap_before_open(path, mode="r", *args, **kwargs):
            if path.name == "article.md" and mode == "rb" and not swapped:
                path.unlink()
                os.link(outside, path)
                swapped.append(True)
            return native_open(path, mode, *args, **kwargs)
        with patch.object(Path, "open", swap_before_open), self.assertRaisesRegex(ValueError, "without hard links"):
            get_article_draft_state(self.root, SELECTION)
        self.assertEqual(swapped, [True])
        self.assertEqual(outside.read_bytes(), b"SYNTHETIC ONLY OUTSIDE SENTINEL")

    def test_process_death_mid_publication_recovers_old_or_initial_empty_without_mixed_pair(self):
        class SyntheticProcessDeath(BaseException):
            pass
        for initial in (True, False):
            with self.subTest(initial=initial), tempfile.TemporaryDirectory(prefix="framzia-t02-death-") as tmp:
                folder = Path(tmp)
                revision = "0" * 64 if initial else atomic_write_draft_pair(folder, OLD_BODY, OLD_META)["revision"]
                native_replace = os.replace
                def die_before_metadata(src, dst):
                    if Path(src).name == ".metadata.staging":
                        raise SyntheticProcessDeath()
                    return native_replace(src, dst)
                with patch("os.replace", side_effect=die_before_metadata), self.assertRaises(SyntheticProcessDeath):
                    atomic_write_draft_pair(folder, NEW_BODY, NEW_META, revision)
                self.assertTrue((folder / ".transaction.json").is_file())
                actual = recover_coherent_draft_state(folder)
                self.assertEqual(actual, ("", {}, "0" * 64) if initial else (OLD_BODY, OLD_META, revision))

    def test_unresolvable_interruption_refuses_without_recertifying_or_deleting_evidence(self):
        self.save(OLD_BODY, OLD_META, "0" * 64)
        for live, backup in (("article.md", ".article.bak"), ("metadata.json", ".metadata.bak"), (".commit.json", ".commit.bak")):
            (self.folder / backup).write_bytes((self.folder / live).read_bytes())
        (self.folder / "article.md").write_bytes(NEW_BODY.encode("utf-8"))
        (self.folder / ".article.bak").write_text("SYNTHETIC ONLY damaged recovery bytes", encoding="utf-8")
        before = {p.name: p.read_bytes() for p in self.folder.iterdir()}
        with self.assertRaisesRegex(ValueError, "no complete coherent"):
            get_article_draft_state(self.root, SELECTION)
        self.assertEqual({p.name: p.read_bytes() for p in self.folder.iterdir()}, before)

    def test_invalid_commit_schema_hash_revision_and_metadata_are_not_certified(self):
        old = self.save(OLD_BODY, OLD_META, "0" * 64)
        path = self.folder / ".commit.json"
        original = path.read_bytes()
        changes = ({"revision": "f" * 64}, {"schema_version": True}, {"kind": "wrong"},
                   {"committed_at": "yesterday"}, {"article_sha256": "z" * 64}, {"unexpected": True})
        for changed_fields in changes:
            with self.subTest(changed_fields=changed_fields):
                commit = json.loads(original)
                commit.update(changed_fields)
                path.write_text(json.dumps(commit), encoding="utf-8")
                damaged = path.read_bytes()
                with self.assertRaises(ValueError):
                    get_article_draft_state(self.root, SELECTION)
                self.assertEqual(path.read_bytes(), damaged)
                path.write_bytes(original)
        (self.folder / "metadata.json").write_text('{"title":"a","title":"b"}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            get_article_draft_state(self.root, SELECTION)
        (self.folder / "metadata.json").write_text('{"title":42}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "must be text"):
            get_article_draft_state(self.root, SELECTION)
        self.assertEqual(json.loads(original)["revision"], old["revision"])

    def test_transient_free_external_edits_remain_editable_and_revision_checked(self):
        old = self.save(OLD_BODY, OLD_META, "0" * 64)
        (self.folder / "article.md").write_bytes(NEW_BODY.encode("utf-8"))
        (self.folder / "metadata.json").write_text(json.dumps(NEW_META), encoding="utf-8")
        self.assert_pair(NEW_BODY, NEW_META)
        current_revision = get_article_draft_state(self.root, SELECTION)[2]
        self.assertNotEqual(current_revision, old["revision"])
        with self.assertRaises(ValueError):
            atomic_write_draft_pair(self.folder, OLD_BODY, OLD_META, old["revision"])
        self.assert_pair(NEW_BODY, NEW_META)


if __name__ == "__main__":
    unittest.main()
