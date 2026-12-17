"""Worker article writes retain coherent exact pairs across real-file failures."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from framzia.storage import digest_json
from framzia.v2.article_inputs import draft_folder
from framzia.v2.automation_apply import ApplyConflict, output_targets, write_outputs
from framzia.v2.automation_server import get_article_draft_state
from framzia.v2.draft_leases import acquire_draft_lease, release_draft_lease
from framzia.v2.safe_io import atomic_write_draft_pair
from framzia.v2.store import json_bytes, mutation_lock, output_path, relative_path


SELECTION = {"batch": "Batch_001", "candidate_id": "candidate-a", "template_id": "template-a", "language": "en"}
OLD_BODY = "# OLD SYNTHETIC ONLY\n\nPrevious complete article."
NEW_BODY = "# NEW SYNTHETIC ONLY\n\nIncoming complete article."
OLD_METADATA = {"language": "en", "title": "OLD SYNTHETIC ONLY", "seo_title": "OLD SYNTHETIC ONLY SEO",
                "meta_description": "OLD SYNTHETIC ONLY description", "slug": "synthetic-only",
                "canonical_url": "https://framzia.com/synthetic-only", "og_image_url": "https://framzia.com/synthetic-only.jpg",
                "image_alt": "OLD SYNTHETIC ONLY image", "intent": "OLD SYNTHETIC ONLY intent",
                "author": "SYNTHETIC ONLY", "robots": "noindex, nofollow",
                "internal_links": [{"url": "https://framzia.com/synthetic-only-product", "anchor": "OLD SYNTHETIC ONLY"}]}
NEW_METADATA = {**OLD_METADATA, "title": "NEW SYNTHETIC ONLY", "seo_title": "NEW SYNTHETIC ONLY SEO",
                "meta_description": "NEW SYNTHETIC ONLY description", "intent": "NEW SYNTHETIC ONLY intent",
                "internal_links": [{"url": "https://framzia.com/synthetic-only-product", "anchor": "NEW SYNTHETIC ONLY"}]}


class WorkerTransactionTests(unittest.TestCase):
    def fixture(self, root, state):
        folder = output_path(root, draft_folder(SELECTION))
        folder.mkdir(parents=True)
        if state == "existing":
            atomic_write_draft_pair(folder, OLD_BODY, OLD_METADATA)
        elif state == "prepared":
            (folder / "metadata.json").write_bytes(json_bytes(OLD_METADATA))
        targets = {relative_path(root, folder / name):
                   (hashlib.sha256((folder / name).read_bytes()).hexdigest() if (folder / name).exists() else None)
                   for name in ("article.md", "metadata.json")}
        job = {"kind": "article", "job_id": "a" * 64,
               "spec": {"task": "article", "batch": SELECTION["batch"], "inputs": {"selection": SELECTION, "targets": targets}}}
        outputs = output_targets(job, {"article": NEW_BODY, "metadata": NEW_METADATA})
        return folder, job, outputs

    def assert_coherent(self, root, expected_article, expected_metadata):
        article, metadata, revision = get_article_draft_state(root, SELECTION)
        self.assertEqual((article, metadata), (expected_article, expected_metadata))
        self.assertEqual(revision, digest_json({"article": article, "metadata": metadata}) if metadata or article else "0" * 64)
        folder = output_path(root, draft_folder(SELECTION))
        if (folder / ".commit.json").exists():
            commit = json.loads((folder / ".commit.json").read_text(encoding="utf-8"))
            self.assertEqual(commit["revision"], revision)
            self.assertEqual(commit["article_sha256"], hashlib.sha256(article.encode("utf-8")).hexdigest())
            self.assertEqual(commit["metadata_sha256"], hashlib.sha256((folder / "metadata.json").read_bytes()).hexdigest())

    def test_failed_worker_publication_preserves_empty_prepared_and_existing_input_pairs(self):
        # T02: replacing metadata used to leave a recertified NEW body + OLD metadata.
        for state in ("empty", "prepared", "existing"):
            for boundary in (".transaction.json", "article.md", "metadata.json", ".commit.json"):
                with self.subTest(state=state, boundary=boundary), tempfile.TemporaryDirectory(prefix="framzia-worker-pair-") as temporary:
                    root = Path(temporary)
                    folder, job, outputs = self.fixture(root, state)
                    original_metadata = (folder / "metadata.json").read_bytes() if state != "empty" else None
                    native_replace = os.replace
                    faults = []

                    def interrupt_pair(source, destination):
                        prepared_commit = (Path(source).name == ".commit.staging"
                                           and json.loads(Path(source).read_bytes()).get("schema_version") == 3)
                        if Path(destination) == folder / boundary and not prepared_commit and not faults:
                            faults.append(boundary)
                            raise PermissionError("SYNTHETIC ONLY worker pair publication interruption")
                        return native_replace(source, destination)

                    with patch("os.replace", side_effect=interrupt_pair), self.assertRaises(OSError):
                        with mutation_lock(root):
                            write_outputs(root, job, outputs)
                    self.assertEqual(faults, [boundary])
                    if state == "empty":
                        self.assert_coherent(root, "", {})
                    else:
                        self.assert_coherent(root, OLD_BODY if state == "existing" else "", OLD_METADATA)
                        self.assertEqual((folder / "metadata.json").read_bytes(), original_metadata)
                        self.assertEqual((folder / "article.md").exists(), state == "existing")
                    with mutation_lock(root):
                        write_outputs(root, job, outputs)
                    self.assert_coherent(root, NEW_BODY, NEW_METADATA)

    def test_committed_worker_pair_survives_cleanup_failure_without_any_rollback(self):
        for state in ("prepared", "existing"):
            with self.subTest(state=state), tempfile.TemporaryDirectory(prefix="framzia-worker-cleanup-") as temporary:
                root = Path(temporary)
                folder, job, outputs = self.fixture(root, state)
                native_unlink = Path.unlink
                faults = []

                def interrupt_cleanup(path, *arguments, **options):
                    if path == folder / ".metadata.bak" and path.exists() and not faults:
                        faults.append(path.name)
                        raise PermissionError("SYNTHETIC ONLY worker committed cleanup interruption")
                    return native_unlink(path, *arguments, **options)

                with patch.object(Path, "unlink", interrupt_cleanup), mutation_lock(root):
                    write_outputs(root, job, outputs)
                self.assertEqual(faults, [".metadata.bak"])
                self.assert_coherent(root, NEW_BODY, NEW_METADATA)

    def test_interrupted_metadata_only_bootstrap_retains_absent_body_and_exact_metadata_for_retry(self):
        for after_replacement in (False, True):
            with self.subTest(after_replacement=after_replacement), tempfile.TemporaryDirectory(prefix="framzia-worker-bootstrap-") as temporary:
                root = Path(temporary)
                folder, job, outputs = self.fixture(root, "prepared")
                original = (folder / "metadata.json").read_bytes()
                native_replace = os.replace
                faults = []

                def interrupt_prepared_commit(source, destination):
                    prepared = (Path(source).name == ".commit.staging"
                                and json.loads(Path(source).read_bytes()).get("schema_version") == 3)
                    if prepared and not faults:
                        if after_replacement:
                            native_replace(source, destination)
                        faults.append(str(destination))
                        raise PermissionError("SYNTHETIC ONLY initial metadata commit interruption")
                    return native_replace(source, destination)

                with patch("os.replace", side_effect=interrupt_prepared_commit), self.assertRaises(OSError), mutation_lock(root):
                    write_outputs(root, job, outputs)
                self.assertEqual(len(faults), 1)
                self.assert_coherent(root, "", OLD_METADATA)
                self.assertFalse((folder / "article.md").exists())
                self.assertEqual((folder / "metadata.json").read_bytes(), original)
                with mutation_lock(root):
                    write_outputs(root, job, outputs)
                self.assert_coherent(root, NEW_BODY, NEW_METADATA)

    def test_live_article_editor_lease_and_external_byte_changes_refuse_before_publication(self):
        with tempfile.TemporaryDirectory(prefix="framzia-worker-authority-") as temporary:
            root = Path(temporary)
            folder, job, outputs = self.fixture(root, "existing")
            subject = draft_folder(SELECTION).as_posix()
            acquire_draft_lease(root, subject, "synthetic-owner", "SYNTHETIC ONLY editor")
            before = {path.name: path.read_bytes() for path in folder.iterdir()}
            with self.assertRaisesRegex(ApplyConflict, "leased"):
                with mutation_lock(root):
                    write_outputs(root, job, outputs)
            self.assertEqual({path.name: path.read_bytes() for path in folder.iterdir()}, before)
            release_draft_lease(root, subject, "synthetic-owner")
            (folder / "article.md").write_bytes(b"SYNTHETIC ONLY competing external article bytes")
            competing = {path.name: path.read_bytes() for path in folder.iterdir()}
            with self.assertRaisesRegex(ApplyConflict, "Concurrent"):
                with mutation_lock(root):
                    write_outputs(root, job, outputs)
            self.assertEqual({path.name: path.read_bytes() for path in folder.iterdir()}, competing)

    def test_non_article_single_output_keeps_idempotent_retry_and_foreign_edit_refusal(self):
        with tempfile.TemporaryDirectory(prefix="framzia-worker-single-") as temporary:
            root = Path(temporary)
            relative = "work/v2/Batch_001/candidates.automation.draft.json"
            path = root / relative
            path.parent.mkdir(parents=True)
            path.write_bytes(b'{"SYNTHETIC ONLY":"old"}')
            job = {"spec": {"task": "candidates", "inputs": {"targets": {relative: hashlib.sha256(path.read_bytes()).hexdigest()}}}}
            outputs = {relative: b'{"SYNTHETIC ONLY":"new"}'}
            with mutation_lock(root):
                write_outputs(root, job, outputs)
                write_outputs(root, job, outputs)
            self.assertEqual(path.read_bytes(), outputs[relative])
            external = b'{"SYNTHETIC ONLY":"new external edit"}'
            path.write_bytes(external)
            with self.assertRaises(ApplyConflict), mutation_lock(root):
                write_outputs(root, job, outputs)
            self.assertEqual(path.read_bytes(), external)


class RetainedWorkerArticleTests(unittest.TestCase):
    def test_interrupted_actual_worker_retries_exact_retained_article_without_another_runtime_execution(self):
        import stage5_support
        import stage6_support
        from framzia.v2 import automation_config, automation_runtime, automation_worker
        from framzia.v2.article_versions import edition_content, edition_history
        from framzia.v2.automation_store import automation_path, job_record

        for existing in (False, True):
            with self.subTest(existing=existing):
                fixture = stage5_support.EditorialFixture()
                fixture.setUp()
                try:
                    fixture.prepare_editorial(6)
                    prior = {language: {"article": fixture.draft(language).read_bytes().decode("utf-8"),
                                        "metadata": fixture.read_json(fixture.draft(language, "metadata.json"))}
                             for language in ("ar", "en")}
                    if existing:
                        fixture.submit_articles()
                        fixture.article_decide("ar", outcome="request-changes")
                    else:
                        for language in ("ar", "en"):
                            fixture.draft(language).unlink()
                    runtime = stage6_support.AutomationFixture()
                    runtime.root, runtime.batch = fixture.root, fixture.batch
                    runtime.control = fixture.root / "synthetic-worker-transaction-control"
                    runtime.control.mkdir()
                    runtime.admit(timeout_seconds=30)
                    fixture.write_json(fixture.root / "runtime-layout.json", fixture.template["layout"])
                    fixture.write_json(fixture.root / "runtime-selection.json", {
                        "layout_path": "runtime-layout.json", "candidate_ids": [fixture.candidates[0]["candidate_id"]],
                        "template_id": fixture.template["template_id"], "identities": None})
                    runtime.automation("select", stage5_support.BATCH, "runtime-selection.json")
                    runtime.automation("complete", stage5_support.BATCH)
                    planned = runtime.automation("plan", stage5_support.BATCH)
                    self.assertTrue(planned["jobs"], planned)
                    queued = min(planned["jobs"], key=lambda row: (row["created_at"], row["job_id"]))
                    job = job_record(fixture.root, queued["job_id"])
                    selection = job["spec"]["inputs"]["selection"]
                    language = selection["language"]
                    metadata = deepcopy(prior[language]["metadata"])
                    metadata.update(intent="SYNTHETIC ONLY retained worker transaction", author="SYNTHETIC ONLY QA",
                                    internal_links=[{"url": "https://framzia.com/synthetic-only", "anchor": "SYNTHETIC ONLY"}])
                    payload = {"article": prior[language]["article"] + "\n\nSYNTHETIC ONLY new worker transaction wording.\n",
                               "metadata": metadata, "concept": stage6_support.EVIDENCE,
                               "research_sources": [stage6_support.EVIDENCE]}
                    payload_path = fixture.root / "synthetic-worker-article.json"
                    fixture.write_json(payload_path, payload)
                    native_replace = os.replace
                    faults = []

                    def interrupt_metadata(source, destination):
                        if Path(source).name == ".metadata.staging" and not faults:
                            faults.append(str(destination))
                            raise PermissionError("SYNTHETIC ONLY actual worker metadata interruption")
                        return native_replace(source, destination)

                    command = [sys.executable, "-B", str(stage6_support.REPO / "tests/stage6_runtime_fixture.py")]
                    with patch.object(automation_config, "native_executable", return_value=sys.executable), \
                            patch.object(automation_runtime, "native_command", return_value=command), \
                            patch.dict(os.environ, runtime.environment(payload=payload_path)), \
                            patch("os.replace", side_effect=interrupt_metadata):
                        failed = automation_worker.run_once(fixture.root)
                    self.assertEqual(len(faults), 1)
                    self.assertEqual(failed["jobs"][0]["state"], "retryable-failure", failed)
                    folder = automation_path(fixture.root, Path("jobs") / job["job_id"])
                    retained = (folder / "result.json").read_bytes()
                    self.assertEqual(json.loads(retained)["draft"]["payload"], payload)
                    self.assertFalse((folder / "applied.json").exists())
                    recovered = get_article_draft_state(fixture.root, selection)
                    self.assertEqual(recovered[:2], (prior[language]["article"] if existing else "", prior[language]["metadata"]))
                    before_invocations = sorted(path.name for path in runtime.control.glob("started-*.json"))
                    self.assertEqual(len(before_invocations), 1, "The actual native subprocess must have generated the retained result.")
                    failed_job = job_record(fixture.root, job["job_id"])
                    runtime.automation("job", job["job_id"], "retry")
                    with patch.object(automation_config, "native_executable", return_value=sys.executable), \
                            patch.object(automation_runtime, "native_command", return_value=command):
                        completed = automation_worker.run_once(fixture.root)
                    self.assertEqual(completed["jobs"][0]["state"], "needs-review", completed)
                    self.assertEqual(sorted(path.name for path in runtime.control.glob("started-*.json")), before_invocations)
                    resumed_attempts = job_record(fixture.root, job["job_id"])["attempts"]
                    self.assertEqual(len(resumed_attempts), len(failed_job["attempts"]))
                    for field in ("number", "started_at", "usage"):
                        self.assertEqual(resumed_attempts[0][field], failed_job["attempts"][0][field])
                    self.assertEqual((folder / "result.json").read_bytes(), retained)
                    self.assertEqual(get_article_draft_state(fixture.root, selection)[:2], (payload["article"], payload["metadata"]))
                    history = edition_history(fixture.root, selection)
                    self.assertEqual(edition_content(fixture.root, history[-1]), {"article": payload["article"], "metadata": payload["metadata"]})
                    self.assertEqual(history[-1]["payload"]["draft_fingerprint"], digest_json({"article": payload["article"], "metadata": payload["metadata"]}))
                    self.assertEqual(json.loads((folder / "applied.json").read_bytes())["new_approvals"], 0)
                finally:
                    fixture.doCleanups()


if __name__ == "__main__":
    unittest.main()
