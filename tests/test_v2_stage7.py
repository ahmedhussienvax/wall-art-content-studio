"""Independent transfer, migration and handoff checks; all inputs are synthetic."""
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

import stage6_support
import stage7_support as support
from PIL import Image


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.f = stage6_support.AutomationFixture()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.cli("prepare", support.BATCH)
        self.root = self.f.root
        self.outside = self.root.parent

    def cli(self, *arguments, expected=0, root=None, fault=None):
        completed = support.command(root or self.root, *arguments, fault=fault)
        self.assertEqual(completed.returncode, expected, completed.stdout + completed.stderr)
        self.assertNotIn("Traceback", completed.stdout + completed.stderr)
        return json.loads(completed.stdout) if expected == 0 else completed.stdout + completed.stderr

    def snapshot(self, label="snapshot"):
        destination = self.outside / label
        report = self.cli("snapshot", "create", destination)
        self.assertTrue(report["passed"])
        return destination

    def test_migration_is_repeatable_read_only_and_keeps_missing_or_changed_inputs_explicit(self):
        second = "synthetic-stage7-second"
        folder = self.root / "inbox" / second
        folder.mkdir()
        Image.new("RGB", (48, 64), "orange").save(folder / "second.png")
        before = support.file_states(self.root)
        first = self.cli("migration", support.BATCH)
        self.assertEqual(first, self.cli("migration", support.BATCH))
        self.assertTrue(first["read_only"])
        self.assertTrue(first["migration_ready"])
        self.assertFalse(first["historical_decisions_are_new_authority"])
        self.assertEqual(len(first["aliases"]), 6)
        missing = self.cli("migration", second)
        self.assertFalse(missing["migration_ready"])
        self.assertTrue(missing["blockers"])
        self.assertEqual(support.file_states(self.root), before)
        Image.new("RGB", (50, 65), "blue").save(self.f.batch / "synthetic-0.png")
        changed = support.file_states(self.root)
        stale = self.cli("migration", support.BATCH)
        self.assertFalse(stale["migration_ready"])
        self.assertTrue(stale["blockers"])
        self.assertEqual(support.file_states(self.root), changed)

    def test_snapshot_restore_preserves_exact_files_and_excludes_only_documented_transients(self):
        for name in (".env", ".env.test", "auth.json", ".tmp/cache.txt", "__pycache__/test.pyc"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(support.EVIDENCE + " excluded " + name, encoding="utf-8")
        (self.root / "README.md").write_text(support.EVIDENCE, encoding="utf-8")
        before = support.file_states(self.root)
        snapshot = self.snapshot()
        manifest = support.read_json(snapshot / "manifest.json")
        self.assertNotIn(".env", manifest["files"])
        self.assertNotIn(".env.test", manifest["files"])
        self.assertNotIn("auth.json", manifest["files"])
        self.assertFalse(any(name.startswith((".tmp/", "__pycache__/")) for name in manifest["files"]))
        self.assertIn("README.md", manifest["files"])
        restored = self.outside / "restored"
        report = self.cli("snapshot", "restore", snapshot, restored)
        self.assertTrue(report["historical_authority_preserved"])
        self.assertTrue(report["fresh_runtime_probe_required"])
        self.assertFalse(report["external_backup_verified"])
        self.assertFalse(report["production_ready"])
        self.assertEqual(report["new_approvals"], 0)
        for name, record in manifest["files"].items():
            self.assertEqual((restored / name).read_bytes(), (self.root / name).read_bytes())
            self.assertEqual(hashlib.sha256((restored / name).read_bytes()).hexdigest(), record["sha256"])
        self.assertEqual(support.file_states(self.root), before)
        self.assertEqual(self.cli("migration", support.BATCH, root=restored)["prepared_revision"],
                         self.cli("migration", support.BATCH)["prepared_revision"])

    def test_corrupt_saved_preparation_causes_read_only_migration_failure_without_repairs(self):
        revision = self.cli("migration", support.BATCH)["prepared_revision"]
        path = self.root / "work/v2" / support.BATCH / "revisions" / (revision + ".json")
        path.write_text('{"SYNTHETIC ONLY":"corrupt retained preparation"}', encoding="utf-8")
        before = support.file_states(self.root)
        self.cli("migration", support.BATCH, expected=1)
        self.assertEqual(support.file_states(self.root), before)

    def test_tampered_missing_extra_and_incomplete_snapshot_bytes_never_restore(self):
        snapshot = self.snapshot()
        target = snapshot / "workspace/inbox" / support.BATCH / "synthetic-0.png"
        original = target.read_bytes()
        extra = snapshot / "workspace/unregistered.txt"
        completion = snapshot / "complete.json"
        completion_bytes = completion.read_bytes()
        for scenario in ("changed", "missing", "extra", "incomplete"):
            with self.subTest(scenario=scenario):
                try:
                    if scenario == "changed":
                        target.write_bytes(b"SYNTHETIC ONLY changed payload")
                    elif scenario == "missing":
                        target.unlink()
                    elif scenario == "extra":
                        extra.write_text(support.EVIDENCE, encoding="utf-8")
                    else:
                        completion.unlink()
                    self.cli("snapshot", "verify", snapshot, expected=1)
                    destination = self.outside / ("refused-" + scenario)
                    self.cli("snapshot", "restore", snapshot, destination, expected=1)
                    self.assertFalse(destination.exists())
                finally:
                    target.write_bytes(original)
                    completion.write_bytes(completion_bytes)
                    if extra.exists():
                        extra.unlink()
        self.assertTrue(self.cli("snapshot", "verify", snapshot)["passed"])

    def test_rehashed_manifest_cannot_restore_unsafe_paths_shapes_or_false_backup_claims(self):
        snapshot = self.snapshot()
        original = support.read_json(snapshot / "manifest.json")
        filename = next(iter(original["files"]))
        variants = []
        for path in ("../escaped.txt", "C:/escaped.txt", "/escaped.txt", "dir\\escaped.txt", "aux.txt", ".env"):
            altered = deepcopy(original)
            altered["files"][path] = altered["files"].pop(filename)
            variants.append((path, altered))
        for label, field, replacement in (("nontext-dir", "directories", [7]), ("nonobject-excluded", "excluded", [{}]),
                                           ("bool-count", "file_count", True), ("external-claim", "external_backup_verified", True)):
            variants.append((label, {**deepcopy(original), field: replacement}))
        duplicate = deepcopy(original)
        duplicate["directories"].append(duplicate["directories"][0].upper())
        variants.append(("case-collision", duplicate))
        for index, (label, altered) in enumerate(variants):
            with self.subTest(scenario=label):
                support.rebind_manifest(snapshot, altered)
                self.cli("snapshot", "verify", snapshot, expected=1)
                destination = self.outside / ("invalid-manifest-" + str(index))
                self.cli("snapshot", "restore", snapshot, destination, expected=1)
                self.assertFalse(destination.exists())
        support.rebind_manifest(snapshot, original)
        self.assertTrue(self.cli("snapshot", "verify", snapshot)["passed"])

    def test_duplicate_deep_nonfinite_or_invalid_utf8_transfer_metadata_fails_without_traceback(self):
        snapshot = self.snapshot()
        path = snapshot / "manifest.json"
        original = path.read_bytes()
        for content in (b'{"x":1,"x":2}', b"[" * 2000 + b"0" + b"]" * 2000, b'{"x":NaN}', b"\xff"):
            with self.subTest(content_size=len(content)):
                path.write_bytes(content)
                self.cli("snapshot", "verify", snapshot, expected=1)
        path.write_bytes(original)

    def test_overlap_occupied_destinations_and_finite_limits_preserve_originals(self):
        occupied = self.outside / "occupied"
        occupied.mkdir()
        sentinel = occupied / "owner.txt"
        sentinel.write_text(support.EVIDENCE + " must remain", encoding="utf-8")
        for destination in (self.root, self.root / "nested-snapshot", self.outside, occupied):
            self.cli("snapshot", "create", destination, expected=1)
        before = support.file_states(self.root)
        for flag, amount in (("--max-files", 1), ("--max-bytes", 1)):
            self.cli("snapshot", "create", self.outside / flag.removeprefix("--"), flag, amount, expected=1)
        snapshot = self.snapshot()
        for destination in (occupied, snapshot / "nested-restore", self.root):
            self.cli("snapshot", "restore", snapshot, destination, expected=1)
        self.assertEqual(sentinel.read_text(encoding="utf-8"), support.EVIDENCE + " must remain")
        self.assertEqual(support.file_states(self.root), before)

    def test_links_in_source_or_payload_are_refused_without_reading_outside_bytes(self):
        outside = self.outside / "outside.txt"
        outside.write_text(support.EVIDENCE, encoding="utf-8")
        linked = self.root / "linked.txt"
        for kind in ("symlink", "hardlink"):
            with self.subTest(kind=kind):
                created = True
                try:
                    linked.symlink_to(outside) if kind == "symlink" else os.link(outside, linked)
                except (NotImplementedError, OSError):
                    created = False
                try:
                    if not created:
                        self.skipTest(f"{kind} unsupported on unprivileged host.")
                    self.cli("snapshot", "create", self.outside / kind, expected=1)
                finally:
                    linked.unlink(missing_ok=True)
        if os.name == "nt":
            directory = self.outside / "junction-target"
            directory.mkdir()
            (directory / "original.txt").write_text(support.EVIDENCE, encoding="utf-8")
            junction = self.root / "junction"
            created = subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(junction), str(directory)],
                                     capture_output=True, text=True, timeout=10, check=False)
            self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
            try:
                self.cli("snapshot", "create", self.outside / "junction-copy", expected=1)
            finally:
                junction.rmdir()
            self.assertEqual((directory / "original.txt").read_text(encoding="utf-8"), support.EVIDENCE)
        snapshot = self.snapshot()
        payload_link = snapshot / "workspace/linked.txt"
        can_symlink_payload = True
        try:
            payload_link.symlink_to(outside)
        except (NotImplementedError, OSError):
            can_symlink_payload = False
        try:
            if can_symlink_payload:
                self.cli("snapshot", "verify", snapshot, expected=1)
                self.assertEqual(outside.read_text(encoding="utf-8"), support.EVIDENCE)
        finally:
            if payload_link.is_symlink():
                payload_link.unlink()

    def test_failed_destination_flush_leaves_incomplete_snapshot_and_preserves_source(self):
        before = support.file_states(self.root)
        snapshot = self.outside / "interrupted"
        self.cli("snapshot", "create", snapshot, expected=1, fault="flush")
        self.assertTrue(snapshot.is_dir())
        self.assertFalse((snapshot / "complete.json").exists())
        self.cli("snapshot", "verify", snapshot, expected=1)
        self.cli("snapshot", "create", snapshot, expected=1)
        self.assertEqual(support.file_states(self.root), before)

    def test_concurrent_source_edit_prevents_snapshot_completion_and_keeps_the_editor_change(self):
        source = self.f.batch / "synthetic-0.png"
        original = source.read_bytes()
        snapshot = self.outside / "concurrent-edit"
        self.cli("snapshot", "create", snapshot, expected=1, fault="source-change")
        self.assertEqual(source.read_bytes(), original + b"SYNTHETIC ONLY concurrent editor")
        self.assertTrue(snapshot.is_dir())
        self.assertFalse((snapshot / "complete.json").exists())
        self.cli("snapshot", "verify", snapshot, expected=1)

    def test_active_worker_and_unresolved_running_job_prevent_snapshot_without_recovery(self):
        self.f.admit(timeout_seconds=20)
        self.f.planned()
        worker = self.f.start_worker()
        self.f.started()
        self.cli("snapshot", "create", self.outside / "active", expected=1)
        self.assertIsNone(worker.poll())
        worker.kill()
        worker.communicate(timeout=10)
        before = support.file_states(self.root)
        self.cli("snapshot", "create", self.outside / "unresolved", expected=1)
        self.assertEqual(support.file_states(self.root), before)

    def test_handoff_verification_is_read_only_and_rejects_stale_or_rehashed_content(self):
        artifact = self.outside / "handoff.json"
        before = support.file_states(self.root)
        self.cli("handoff", "create", support.BATCH, artifact)
        verified = self.cli("handoff", "verify", artifact)
        self.assertTrue(verified["passed"])
        self.assertFalse(verified["production_ready"])
        self.assertEqual(verified, self.cli("handoff", "verify", artifact))
        self.assertEqual(support.file_states(self.root), before)
        saved = support.read_json(artifact)
        from framzia.storage import digest_json

        tampered = {**saved, "next_commands": [["synthetic-only", "must-not-run"]]}
        tampered["content_hash"] = digest_json({key: entry for key, entry in tampered.items() if key != "content_hash"})
        support.write_json(artifact, tampered)
        self.cli("handoff", "verify", artifact, expected=1)
        support.write_json(artifact, saved)
        (self.root / "new-editor-note.txt").write_text(support.EVIDENCE, encoding="utf-8")
        changed = support.file_states(self.root)
        self.cli("handoff", "verify", artifact, expected=1)
        self.assertEqual(support.file_states(self.root), changed)

    def test_restored_probe_remains_historical_until_new_local_probe(self):
        self.f.admit(timeout_seconds=10)
        probe = self.root / "work/v2/automation/probe.json"
        original_probe = probe.read_bytes()
        snapshot = self.snapshot()
        restored = self.outside / "restored"
        self.cli("snapshot", "restore", snapshot, restored)
        self.assertEqual((restored / "work/v2/automation/probe.json").read_bytes(), original_probe)
        original_root = self.f.root
        try:
            self.f.root = restored
            status = self.f.automation("status", support.BATCH, synthetic=True)
            self.assertFalse(status["runtime"]["ready"])
            self.assertTrue(any("restore" in issue.lower() or "fresh" in issue.lower() for issue in status["runtime"]["issues"]))
            self.assertTrue(self.f.automation("probe", synthetic=True)["passed"])
            self.assertTrue(self.f.automation("status", support.BATCH, synthetic=True)["runtime"]["ready"])
        finally:
            self.f.root = original_root
        self.assertEqual(probe.read_bytes(), original_probe)

    def test_pilot_report_and_explicit_synthetic_evidence_never_grant_production_readiness(self):
        from framzia.storage import digest_json

        before = support.file_states(self.root)
        report = self.cli("pilot", support.BATCH)
        self.assertFalse(report["production_ready"])
        self.assertFalse(report["accepted_scope_ready"])
        self.assertFalse(report["synthetic_evidence_establishes_real_pilot"])
        self.assertEqual(report["new_approvals"], 0)
        evidence = self.outside / "synthetic-pilot.json"
        scope = {"description": support.EVIDENCE, "batch_ids": sorted([support.BATCH, "synthetic-second"]),
                 "model": "synthetic/fixture", "usage_policy": "calls-only"}
        document = {"schema_version": 2, "kind": "pilot-evidence", "synthetic_only": True,
                    "workspace_fingerprint": report["workspace_fingerprint"], "code_fingerprint": report["code_fingerprint"],
                    "operating_scope": scope,
                    "owner_acceptance": {"reviewer": support.EVIDENCE, "evidence": support.EVIDENCE,
                                         "reference": support.EVIDENCE, "scope_hash": digest_json(scope)},
                    "batches": [{"batch": name} for name in scope["batch_ids"]], "snapshot": {}, "restore": {}, "handoffs": []}
        for declared_synthetic in (True, False):
            document["synthetic_only"] = declared_synthetic
            document["owner_acceptance"]["scope_hash"] = digest_json({key: entry for key, entry in document.items()
                                                                       if key not in ("owner_acceptance", "content_hash")})
            document["content_hash"] = digest_json({key: entry for key, entry in document.items() if key != "content_hash"})
            support.write_json(evidence, document)
            refusal = self.cli("pilot", support.BATCH, "--evidence", evidence, expected=1)
            self.assertIn("Synthetic evidence" if declared_synthetic else "runtime/image capability", refusal)
        for malformed in (0, {}, []):
            with self.subTest(batch_reference=malformed):
                document["batches"] = [malformed, {"batch": support.BATCH}]
                document["owner_acceptance"]["scope_hash"] = digest_json({key: entry for key, entry in document.items()
                                                                           if key not in ("owner_acceptance", "content_hash")})
                document["content_hash"] = digest_json({key: entry for key, entry in document.items() if key != "content_hash"})
                support.write_json(evidence, document)
                self.cli("pilot", support.BATCH, "--evidence", evidence, expected=1)
        self.assertEqual(support.file_states(self.root), before)

    def test_invalid_restore_metadata_blocks_status_admission_and_probe_without_touching_history(self):
        from framzia.v2.automation_store import exclusive_lock

        self.f.admit(timeout_seconds=10)
        snapshot = self.snapshot()
        restored = self.outside / "restored"
        self.cli("snapshot", "restore", snapshot, restored)
        original_root = self.f.root
        self.f.root = restored
        # Probe refusal still acquires the documented advisory worker lock;
        # establish that scratch file before comparing retained history bytes.
        with exclusive_lock(restored, "worker"):
            pass
        canonical = support.file_hashes(restored / "work/v2")
        try:
            for name in ("framzia-restore.json", "framzia-restore-complete.json"):
                marker = restored / ".tmp" / name
                original = marker.read_bytes()
                alias = self.outside / ("linked-" + name)
                for mutation in (b"[]", b"not JSON", b'{"schema_version":2,"schema_version":2}', "hardlink", "missing"):
                    with self.subTest(marker=name, mutation=mutation):
                        try:
                            if mutation == "hardlink":
                                os.link(marker, alias)
                            elif mutation == "missing":
                                marker.unlink()
                            else:
                                marker.write_bytes(mutation)
                            status = self.f.automation("status", support.BATCH, synthetic=True)
                            self.assertFalse(status["runtime"]["ready"])
                            self.f.automation("probe", expected=1, synthetic=True)
                            self.assertEqual(support.file_hashes(restored / "work/v2"), canonical)
                            self.assertFalse(any(self.f.control.glob("started-*.json")))
                        finally:
                            alias.unlink(missing_ok=True)
                            marker.write_bytes(original)
            completion = restored / ".tmp/framzia-restore-complete.json"
            document = support.read_json(completion)
            document["restore_id"] = "0" * 32 if document["restore_id"] != "0" * 32 else "1" * 32
            support.write_json(completion, document)
            self.assertFalse(self.f.automation("status", support.BATCH, synthetic=True)["runtime"]["ready"])
            self.f.automation("probe", expected=1, synthetic=True)
            self.assertEqual(support.file_hashes(restored / "work/v2"), canonical)
        finally:
            self.f.root = original_root


class CompleteHistoryTransferTests(unittest.TestCase):
    def command(self, root, *arguments):
        completed = support.command(root, *arguments)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        return json.loads(completed.stdout)

    def test_six_and_twelve_piece_restores_preserve_two_batches_legacy_and_bilingual_v2_exports(self):
        from test_editorial import prepare_editorial_fixture, record_fixture_approval

        from framzia import pipeline

        for count in (6, 12):
            with self.subTest(count=count):
                batch_name = "synthetic-stage7-" + str(count)
                with support.named_editorial_fixture(batch_name) as fixture:
                    prepare_editorial_fixture(fixture.root)
                    for language in ("ar", "en"):
                        record_fixture_approval(fixture.root, "article", language)
                    pipeline.export(fixture.root, "synthetic", "set-001")
                    fixture.command("prepare", "synthetic")
                    fixture.prepare_editorial(count)
                    fixture.approve_articles()
                    fixture.article_command("export")
                    before = support.file_states(fixture.root)
                    snapshot = fixture.root.parent / ("snapshot-" + str(count))
                    self.command(fixture.root, "snapshot", "create", snapshot)
                    manifest = support.read_json(snapshot / "manifest.json")
                    self.assertTrue(any(name.startswith("exports/synthetic/") for name in manifest["files"]))
                    self.assertTrue(any("/articles/" in name and "/exports/" in name for name in manifest["files"]))
                    handoffs = []
                    for batch in ("synthetic", batch_name):
                        artifact = fixture.root.parent / ("handoff-" + batch + ".json")
                        self.command(fixture.root, "handoff", "create", batch, artifact)
                        handoffs.append((batch, artifact))
                    restored = fixture.root.parent / ("restored-" + str(count))
                    self.command(fixture.root, "snapshot", "restore", snapshot, restored)
                    for name in manifest["files"]:
                        self.assertEqual((restored / name).read_bytes(), (fixture.root / name).read_bytes(), name)
                    for batch, artifact in handoffs:
                        self.assertTrue(self.command(restored, "handoff", "verify", artifact)["passed"])
                        assessment = self.command(restored, "migration", batch)
                        self.assertEqual(assessment["new_approvals"], 0)
                        self.assertFalse(assessment["production_ready"])
                    self.assertEqual(support.file_states(fixture.root), before)


class PilotSelectedOutputTests(unittest.TestCase):
    def test_schema_validator_rejects_reused_acceptance_after_selected_job_or_transfer_changes(self):
        from framzia.storage import digest_json
        from framzia.v2.pilot import pilot_document

        scope = {"description": support.EVIDENCE, "batch_ids": ["synthetic-a", "synthetic-b"],
                 "model": "synthetic/fixture", "usage_policy": "calls-only"}
        document = {"schema_version": 2, "kind": "pilot-evidence", "synthetic_only": False,
                    "workspace_fingerprint": "a" * 64, "code_fingerprint": "b" * 64,
                    "operating_scope": scope,
                    "batches": [{"batch": name, "candidate_id": "synthetic-candidate", "job_ids": ["c" * 64]} for name in scope["batch_ids"]],
                    "snapshot": {"path": "SYNTHETIC-SNAPSHOT", "manifest_hash": "d" * 64},
                    "restore": {"destination": "SYNTHETIC-RESTORE", "manifest_hash": "d" * 64},
                    "handoffs": [{"batch": name, "path": "SYNTHETIC-HANDOFF", "content_hash": "e" * 64} for name in scope["batch_ids"]]}
        document["owner_acceptance"] = {"reviewer": support.EVIDENCE, "evidence": support.EVIDENCE,
                                        "reference": support.EVIDENCE, "scope_hash": digest_json(document)}
        document["content_hash"] = digest_json(document)
        # This validates only the envelope. These explicit synthetic references
        # never run evaluate_pilot and cannot represent a real accepted pilot.
        with tempfile.TemporaryDirectory(prefix="stage7-synthetic-consent-") as temporary:
            path = Path(temporary) / "evidence.json"
            support.write_json(path, document)
            self.assertEqual(pilot_document(path), document)
            changes = [
                ("batches", [{**document["batches"][0], "candidate_id": "different-candidate"}, document["batches"][1]]),
                ("batches", [{**document["batches"][0], "job_ids": ["f" * 64]}, document["batches"][1]]),
                ("snapshot", {**document["snapshot"], "manifest_hash": "f" * 64}),
                ("restore", {**document["restore"], "destination": "DIFFERENT-SYNTHETIC-RESTORE"}),
                ("handoffs", [{**document["handoffs"][0], "content_hash": "f" * 64}, document["handoffs"][1]])]
            for field, replacement in changes:
                with self.subTest(field=field, replacement=replacement):
                    altered = {**document, field: replacement}
                    altered["content_hash"] = digest_json({key: entry for key, entry in altered.items() if key != "content_hash"})
                    support.write_json(path, altered)
                    with self.assertRaisesRegex(ValueError, "scope"):
                        pilot_document(path)

    def test_validator_matches_exact_selected_outputs_and_rejects_unrelated_versions(self):
        from framzia.v2.pilot import selected_job_output

        selected = {
            "creative_dependencies": {"candidate_id": "synthetic-candidate", "candidate_version": "candidate-v1",
                                      "observation_versions": {"image-a": "observation-v1"}},
            "editorial_status": {"template_id": "synthetic-template", "articles": {"ar": {"subject_version": "article-ar-v1"},
                                                                                       "en": {"subject_version": "article-en-v1"}}},
            "template_mockup_dependencies": {"render_version": "mockup-v1"}}
        jobs = [
            {"kind": "observations", "result": {"summary": {"observations": [{"identity": "image-a", "observation_version": "observation-v1"}]}},
             "spec": {"inputs": {}}},
            {"kind": "candidates", "result": {"summary": {"candidates": [{"candidate_id": "synthetic-candidate", "candidate_version": "candidate-v1"}]}},
             "spec": {"inputs": {}}},
            {"kind": "article", "result": {"summary": {"submitted": {"subject_version": "article-ar-v1"}}},
             "spec": {"inputs": {"selection": {"candidate_id": "synthetic-candidate", "template_id": "synthetic-template", "language": "ar"}}}},
            {"kind": "visual-check", "result": {"summary": {}},
             "spec": {"inputs": {"selection": {"candidate_id": "synthetic-candidate", "template_id": "synthetic-template"}, "render_version": "mockup-v1"}}}]
        expected = [({"image-a"}, set()), (set(), set()), (set(), {"ar"}), (set(), set())]
        for job, accepted in zip(jobs, expected):
            with self.subTest(kind=job["kind"]):
                self.assertEqual(selected_job_output(job, selected), accepted)
                unrelated = deepcopy(job)
                if job["kind"] == "observations":
                    unrelated["result"]["summary"]["observations"][0]["observation_version"] = "old-inspection"
                elif job["kind"] == "candidates":
                    unrelated["result"]["summary"]["candidates"][0]["candidate_id"] = "different-candidate"
                elif job["kind"] == "article":
                    unrelated["result"]["summary"]["submitted"]["subject_version"] = "old-language-version"
                else:
                    unrelated["spec"]["inputs"]["render_version"] = "old-render"
                with self.assertRaises(ValueError):
                    selected_job_output(unrelated, selected)
        for original in jobs[2:]:
            changed = deepcopy(original)
            changed["spec"]["inputs"]["selection"]["template_id"] = "another-template"
            with self.assertRaises(ValueError):
                selected_job_output(changed, selected)


if __name__ == "__main__":
    unittest.main()
