"""Synthetic CLI integration tests for V2 intake and unapproved source review."""

import csv
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image


REPO = Path(__file__).resolve().parents[1]
BATCH = "synthetic-v2"


class V2RegistryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="framzia-v2-registry-test-")
        self.addCleanup(temporary.cleanup)
        self.temporary_root = Path(temporary.name)
        self.root = self.temporary_root / "workspace"
        self.batch = self.root / "inbox" / BATCH
        self.batch.mkdir(parents=True)
        for index, color in enumerate(("red", "green", "blue")):
            Image.new("RGB", (120, 160), color).save(self.batch / f"photo-{index}.png")
        (self.batch / "duplicate-photo.png").write_bytes((self.batch / "photo-0.png").read_bytes())
        with (self.batch / "products.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["filename", "product_id", "name", "url", "sizes_cm"])
            for index in range(3):
                writer.writerow([f"photo-{index}.png", f"TEST-{index}", f"Synthetic product {index}",
                                 f"https://framzia.com/product/synthetic-v2-{index}", "30x40"])
        self.v2_root = self.root / "work" / "v2"
        self.registry_path = self.v2_root / BATCH / "registry.json"

    def cli(self, *arguments, expected=0, root=None):
        completed = subprocess.run(
            [sys.executable, str(REPO / "workflow.py"), "--root", str(root or self.root),
             *map(str, arguments)], capture_output=True, text=True, encoding="utf-8", timeout=30)
        output = completed.stdout + completed.stderr
        self.assertEqual(completed.returncode, expected, output)
        self.assertNotIn("Traceback", output)
        return output

    def command(self, *arguments):
        return json.loads(self.cli("v2", *arguments))

    def write_json(self, path, document):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, indent=4, ensure_ascii=False) + "\n", encoding="utf-8")

    def read_json(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def sha256(self, path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def snapshot(self, folder, exclude_v2=False):
        return {path.relative_to(folder): path.read_bytes() for path in folder.rglob("*")
                if path.is_file() and not (exclude_v2 and path.is_relative_to(self.v2_root))}

    def assert_preserved(self, folder, expected, exclude_v2=False):
        actual = self.snapshot(folder, exclude_v2)
        self.assertEqual(set(actual), set(expected), f"Unexpected file changes in {folder}")
        for relative, original in expected.items():
            self.assertTrue(actual[relative] == original, f"Saved bytes changed: {folder / relative}")

    def create_masters(self):
        masters = self.root / "masters"
        masters.mkdir()
        for index, color in enumerate(("orange", "purple", "gold")):
            Image.new("RGB", (90, 120), color).save(masters / f"photo-{index}.png")
        return masters

    def explicit_pair(self, photo="inbox/synthetic-v2/photo-0.png", master="masters/photo-0.png"):
        return {"photo": photo, "photo_sha256": self.sha256(self.root / photo),
                "master": master, "master_sha256": self.sha256(self.root / master)}

    def pair_manifest(self, pair):
        self.write_json(self.root / "synthetic-pairs.json",
                        {"schema_version": 2, "kind": "source-pairs", "pairs": [pair]})
        return "synthetic-pairs.json"

    def create_legacy_evidence(self):
        self.write_json(self.root / "workflow_config.json", self.read_json(REPO / "workflow_config.json"))
        self.cli("scan")
        pointer = self.read_json(self.root / "work" / BATCH / "current.json")
        revision = self.root / "work" / BATCH / pointer["revision"]
        artworks = self.read_json(revision / "inventory.json")["artworks"]
        selected = []
        for artwork in artworks:
            if not any(row["sha256"] == artwork["sha256"] for row in selected):
                selected.append(artwork)
        proposal = {"set_id": "set-001", "name": "Synthetic legacy fixture",
                    "visual_rationale": "Test-only history, not artwork curation", "room": "Test room",
                    "spacing_cm": 5, "pieces": [{"artwork_id": row["artwork_id"], "width_cm": 30,
                                                  "height_cm": 40} for row in selected]}
        self.write_json(revision / "proposals.draft.json", {
            "visual_notes": {row["artwork_id"]: f"Synthetic legacy note for {row['filename']}" for row in artworks},
            "sets": [proposal]})
        self.cli("submit", BATCH, revision / "proposals.draft.json")
        set_parent = revision / "sets" / "set-001"
        folder = set_parent / self.read_json(set_parent / "current.json")["proposal_hash"]
        # These intentionally model historical records, not valid current approvals.
        for language in ("ar", "en"):
            self.write_json(folder / "articles" / language / "approval-article.json", {
                "stage": "article", "language": language, "content_hash": "0" * 64,
                "reviewer": "SYNTHETIC LEGACY POLICY FIXTURE",
                "evidence": "Automatic test policy; not independently established owner consent",
                "at": "2026-09-28T00:00:00+00:00"})

    def test_repeated_prepare_preserves_originals_snapshots_and_honest_legacy_provenance(self):
        self.create_legacy_evidence()
        legacy = self.snapshot(self.root)

        first = self.command("prepare", BATCH)

        self.assertTrue(first["preparation_complete"])
        self.assertEqual((first["files"], first["distinct_contents"]), (4, 3))
        self.assertEqual((first["legacy_sets"], first["legacy_language_decisions"]), (1, 2))
        self.assertEqual(first["new_approvals"], 0)
        self.assertEqual(first["unverified_product_records"], 3)
        self.assertEqual(first["unresolved_artwork_sources"], 3)
        preparation_path = self.v2_root / BATCH / "revisions" / f"{first['revision']}.json"
        preparation = self.read_json(preparation_path)
        self.assertEqual(preparation["legacy"]["classification"], "historical_unverified")
        self.assertTrue(preparation["legacy"]["observations"])
        for observation in preparation["legacy"]["observations"]:
            self.assertEqual(observation["provenance"], "legacy_observation_unverified")
            origin = observation["origin"]
            self.assertEqual(origin["sha256"], self.sha256(self.root / origin["path"]))
            self.assertEqual((self.root / origin["snapshot"]).read_bytes(), (self.root / origin["path"]).read_bytes())
        for decision in preparation["legacy"]["language_decisions"]:
            self.assertEqual(decision["classification"], "legacy_recorded_decision")
            self.assertIn("Automatic test policy", decision["record"]["evidence"])
            self.assertEqual(decision["record"], self.read_json(self.root / decision["origin"]["path"]))
        self.assertTrue(all(row["verification"] == "unverified" for row in preparation["catalog"]["records"]))
        for source in self.read_json(self.registry_path)["sources"].values():
            self.assertEqual(source["review_status"], "unreviewed")
            self.assertEqual(source["sha256"], self.sha256(self.root / source["snapshot"]))
        prepared_files = self.snapshot(self.v2_root)

        repeated = self.command("prepare", BATCH)
        status = self.command("status", BATCH)

        self.assertEqual(repeated["revision"], first["revision"])
        self.assertTrue(status["source_inputs_current"])
        self.assert_preserved(self.v2_root, prepared_files)
        self.assert_preserved(self.root, legacy, exclude_v2=True)

    def test_moves_duplicates_and_changed_bytes_retain_content_identity_and_prior_revisions(self):
        first = self.command("prepare", BATCH)
        original = self.batch / "photo-0.png"
        identity = self.sha256(original)
        prior = self.snapshot(self.v2_root / BATCH / "revisions")
        snapshot_bytes = (self.v2_root / "blobs" / identity).read_bytes()
        moved = self.batch / "moved-photo.png"
        original.rename(moved)
        self.assertFalse(self.command("status", BATCH)["source_inputs_current"])

        renamed = self.command("prepare", BATCH)

        self.assertNotEqual(renamed["revision"], first["revision"])
        self.assertEqual((renamed["files"], renamed["distinct_contents"]), (4, 3))
        source = self.read_json(self.registry_path)["sources"][identity]
        self.assertTrue({f"inbox/{BATCH}/photo-0.png", f"inbox/{BATCH}/duplicate-photo.png",
                         f"inbox/{BATCH}/moved-photo.png"} <= set(source["aliases"]))
        for relative, content in prior.items():
            self.assertEqual((self.v2_root / BATCH / "revisions" / relative).read_bytes(), content)
        Image.new("RGB", (120, 160), "purple").save(moved)

        changed = self.command("prepare", BATCH)

        self.assertNotEqual(changed["revision"], renamed["revision"])
        self.assertEqual(changed["distinct_contents"], 4)
        self.assertIn(self.sha256(moved), self.read_json(self.registry_path)["sources"])
        self.assertEqual((self.v2_root / "blobs" / identity).read_bytes(), snapshot_bytes)
        self.assertTrue((self.v2_root / BATCH / "revisions" / f"{renamed['revision']}.json").is_file())

    def test_corrupted_snapshot_blocks_commands_without_silent_repair(self):
        self.command("prepare", BATCH)
        self.create_masters()
        source = next(iter(self.read_json(self.registry_path)["sources"].values()))
        blob = self.root / source["snapshot"]
        blob.write_bytes(b"SYNTHETIC TEST: corrupted snapshot")
        corrupted = self.snapshot(self.v2_root)
        for arguments in (("prepare", BATCH), ("status", BATCH), ("sources", BATCH, "--masters", "masters")):
            with self.subTest(command=arguments[0]):
                output = self.cli("v2", *arguments, expected=1)
                self.assertRegex(output, r"(?i)(snapshot|integrity|corrupt|hash)")
                self.assert_preserved(self.v2_root, corrupted)

    def test_interrupted_snapshot_write_leaves_no_corrupt_published_object_and_retry_succeeds(self):
        from framzia import v2

        originals = self.snapshot(self.batch)
        blob_root = self.v2_root / "blobs"
        original_open, original_fdopen = Path.open, os.fdopen
        interruption = {"injected": False}

        class InterruptedWriter:
            def __init__(self, stream):
                self.stream = stream

            def __enter__(self):
                return self

            def __exit__(self, *arguments):
                return self.stream.__exit__(*arguments)

            def __getattr__(self, name):
                return getattr(self.stream, name)

            def write(self, data):
                if data and not interruption["injected"]:
                    interruption["injected"] = True
                    self.stream.write(data[:max(1, len(data) // 2)])
                    self.stream.flush()
                    raise OSError("Synthetic interrupted snapshot write")
                return self.stream.write(data)

        def writable_binary(mode):
            return "b" in mode and any(flag in mode for flag in ("w", "x", "a"))

        def interrupted_path_open(path, mode="r", *arguments, **keywords):
            stream = original_open(path, mode, *arguments, **keywords)
            return InterruptedWriter(stream) if path.parent == blob_root and writable_binary(mode) else stream

        def interrupted_fdopen(descriptor, mode="r", *arguments, **keywords):
            stream = original_fdopen(descriptor, mode, *arguments, **keywords)
            return InterruptedWriter(stream) if writable_binary(mode) else stream

        # Inject a real partial filesystem write, not a mocked storage helper or state object.
        with patch.object(Path, "open", interrupted_path_open), patch.object(os, "fdopen", interrupted_fdopen):
            with self.assertRaisesRegex(OSError, "Synthetic interrupted snapshot write"):
                v2.prepare(self.root, BATCH)
        self.assertTrue(interruption["injected"], "The storage write interruption must actually occur")
        for path in blob_root.iterdir():
            if path.is_file() and re.fullmatch(r"[0-9a-f]{64}", path.name):
                self.assertEqual(self.sha256(path), path.name, "An incomplete snapshot was published under its final hash")

        result = self.command("prepare", BATCH)

        self.assertTrue(result["preparation_complete"])
        for source in self.read_json(self.registry_path)["sources"].values():
            self.assertEqual(self.sha256(self.root / source["snapshot"]), source["sha256"])
        self.assert_preserved(self.batch, originals)

    def test_source_suggestions_and_explicit_pairs_stay_unapproved_and_hash_bound(self):
        self.command("prepare", BATCH)
        masters = self.create_masters()
        originals = self.snapshot(self.batch)
        suggestion = self.command("sources", BATCH, "--masters", "masters")
        self.assertEqual(len(suggestion["proposals"]), 3)
        self.assertTrue(all(row["method"] == "exact_filename" and row["status"] == "proposed"
                            for row in suggestion["proposals"]))
        self.assertEqual(suggestion["approval_status"], "not_recorded")
        self.assertEqual(suggestion["new_approvals"], 0)
        pair = self.explicit_pair()
        pairs_path = self.pair_manifest(pair)

        explicit = self.command("sources", BATCH, "--masters", "masters", "--pairs", pairs_path)

        self.assertEqual(explicit["proposals"], [{**pair, "method": "explicit_manifest", "status": "proposed"}])
        archived = self.snapshot((self.root / explicit["manifest_path"]).parent)
        review_html = (self.root / explicit["review_path"]).read_text(encoding="utf-8")
        self.assertIn(pair["photo_sha256"], review_html)
        self.assertIn(pair["master_sha256"], review_html)
        current = self.command("status", BATCH)
        self.assertTrue(current["source_review"]["current"])
        self.assertEqual(current["unresolved_artwork_sources"], 3)
        prepared = self.snapshot(self.v2_root)
        repeated = self.command("sources", BATCH, "--masters", "masters", "--pairs", pairs_path)
        self.assertEqual(repeated["review_hash"], explicit["review_hash"])
        self.assert_preserved(self.v2_root, prepared)

        Image.new("RGB", (90, 120), "black").save(masters / "photo-0.png")
        self.assertFalse(self.command("status", BATCH)["source_review"]["current"])
        output = self.cli("v2", "sources", BATCH, "--masters", "masters", "--pairs", pairs_path, expected=1)
        self.assertRegex(output, r"(?i)(hash|changed|fingerprint)")
        self.pair_manifest(self.explicit_pair())
        updated = self.command("sources", BATCH, "--masters", "masters", "--pairs", pairs_path)
        self.assertNotEqual(updated["review_hash"], explicit["review_hash"])
        self.assert_preserved((self.root / explicit["manifest_path"]).parent, archived)
        self.assert_preserved(self.batch, originals)

    def test_ambiguous_stems_are_reported_instead_of_choosing_a_master(self):
        self.command("prepare", BATCH)
        masters = self.root / "masters"
        masters.mkdir()
        for extension, color in (("jpg", "orange"), ("webp", "purple")):
            Image.new("RGB", (90, 120), color).save(masters / f"photo-0.{extension}")

        review = self.command("sources", BATCH, "--masters", "masters")

        ambiguous = next(row for row in review["ambiguous"] if row["photo"] == f"inbox/{BATCH}/photo-0.png")
        self.assertEqual({row["master"] for row in ambiguous["candidates"]},
                         {"masters/photo-0.jpg", "masters/photo-0.webp"})
        self.assertFalse(any(row["photo"] == ambiguous["photo"] for row in review["proposals"]))
        self.assertEqual(review["approval_status"], "not_recorded")
        self.assertGreater(self.command("status", BATCH)["source_review"]["ambiguous"], 0)

    def test_new_batch_photo_makes_preparation_and_source_review_stale(self):
        # 2026-09-29 regression: checking only listed files missed new batch inputs.
        self.command("prepare", BATCH)
        self.create_masters()
        self.command("sources", BATCH, "--masters", "masters")
        self.assertTrue(self.command("status", BATCH)["source_review"]["current"])
        prepared = self.snapshot(self.v2_root)
        Image.new("RGB", (120, 160), "black").save(self.batch / "new-photo.png")

        status = self.command("status", BATCH)

        self.assertFalse(status["source_inputs_current"])
        self.assertFalse(status["source_review"]["current"])
        self.assert_preserved(self.v2_root, prepared)

    def test_duplicate_photo_aliases_with_conflicting_filename_matches_need_review(self):
        self.command("prepare", BATCH)
        masters = self.create_masters()
        Image.new("RGB", (90, 120), "black").save(masters / "duplicate-photo.png")
        duplicate_identity = self.sha256(self.batch / "photo-0.png")

        review = self.command("sources", BATCH, "--masters", "masters")

        self.assertFalse(any(row["photo_sha256"] == duplicate_identity for row in review["proposals"]),
                         "Different filenames must not assign conflicting masters to identical photo bytes")
        conflicted = {row["photo"] for row in review["ambiguous"]
                      if row["photo_sha256"] == duplicate_identity}
        self.assertEqual(conflicted, {f"inbox/{BATCH}/photo-0.png", f"inbox/{BATCH}/duplicate-photo.png"})
        self.assertEqual(review["new_approvals"], 0)
        self.assertTrue(any(row["photo"] == f"inbox/{BATCH}/photo-1.png" for row in review["proposals"]))

    def test_malformed_saved_registry_and_pointers_fail_without_tracebacks_or_rewrites(self):
        self.command("prepare", BATCH)
        self.create_masters()
        self.command("sources", BATCH, "--masters", "masters")
        registry = self.read_json(self.registry_path)
        identity = next(iter(registry["sources"]))
        malformed_registry = {**registry, "sources": {**registry["sources"], identity: []}}
        cases = ((self.registry_path, malformed_registry, r"(?i)(registry|source|object)"),
                 (self.registry_path.parent / "current.json", [], r"(?i)(preparation|current|pointer|object)"),
                 (self.registry_path.parent / "source-review-current.json", [], r"(?i)(review|pointer|object)"))
        for path, malformed, message in cases:
            with self.subTest(record=path.name):
                original = path.read_bytes()
                self.write_json(path, malformed)
                damaged = self.snapshot(self.v2_root)
                try:
                    output = self.cli("v2", "status", BATCH, expected=1)
                    self.assertRegex(output, message)
                    self.assert_preserved(self.v2_root, damaged)
                finally:
                    path.write_bytes(original)

    def test_identical_photo_and_master_content_is_unsuitable_for_automatic_and_explicit_mapping(self):
        self.command("prepare", BATCH)
        masters = self.root / "masters"
        masters.mkdir()
        (masters / "photo-0.png").write_bytes((self.batch / "photo-0.png").read_bytes())
        pair = self.explicit_pair()
        manifest = self.pair_manifest(pair)
        for method, arguments in (("automatic", ()), ("explicit", ("--pairs", manifest))):
            with self.subTest(method=method):
                review = self.command("sources", BATCH, "--masters", "masters", *arguments)
                self.assertFalse(review["proposals"])
                self.assertTrue(any(row["photo"] == pair["photo"] and row["reason"] == "identical_content"
                                    and row["photo_sha256"] == row["master_sha256"] for row in review["unsuitable"]))
                self.assertEqual(review["new_approvals"], 0)
                status = self.command("status", BATCH)
                self.assertGreater(status["source_review"]["unsuitable"], 0)
                self.assertEqual(status["unresolved_artwork_sources"], 3)

    def test_master_and_pair_paths_cannot_escape_the_workspace(self):
        self.command("prepare", BATCH)
        self.create_masters()
        outside = self.temporary_root / "outside"
        outside.mkdir()
        Image.new("RGB", (90, 120), "black").save(outside / "outside.png")
        outside_bytes = self.snapshot(outside)
        originals = self.snapshot(self.batch)
        pair = self.explicit_pair()
        self.pair_manifest(pair)
        for name, arguments in (
                ("parent_master_folder", ("--masters", "../outside")),
                ("absolute_master_folder", ("--masters", str(outside))),
                ("parent_pair_manifest", ("--masters", "masters", "--pairs", "../outside/pairs.json"))):
            with self.subTest(path=name):
                output = self.cli("v2", "sources", BATCH, *arguments, expected=1)
                self.assertRegex(output, r"(?i)(relative|escape|workspace|outside)")
        for field in ("photo", "master"):
            with self.subTest(pair_field=field):
                escaped = {**pair, field: "../outside/outside.png",
                           f"{field}_sha256": self.sha256(outside / "outside.png")}
                self.pair_manifest(escaped)
                output = self.cli("v2", "sources", BATCH, "--masters", "masters",
                                  "--pairs", "synthetic-pairs.json", expected=1)
                self.assertRegex(output, r"(?i)(relative|escape|workspace|outside)")
        self.assert_preserved(outside, outside_bytes)
        self.assert_preserved(self.batch, originals)

    def test_symlinked_inputs_and_output_folders_cannot_escape_the_workspace(self):
        outside = self.temporary_root / "outside"
        outside.mkdir()
        Image.new("RGB", (90, 120), "black").save(outside / "photo-0.png")
        outside_bytes = self.snapshot(outside)
        for surface in ("masters", "work/v2"):
            with self.subTest(surface=surface):
                root = self.temporary_root / surface.replace("/", "-")
                batch = root / "inbox" / BATCH
                batch.mkdir(parents=True)
                Image.new("RGB", (120, 160), "red").save(batch / "photo-0.png")
                link = root / surface
                link.parent.mkdir(parents=True, exist_ok=True)
                try:
                    link.symlink_to(outside, target_is_directory=True)
                except (NotImplementedError, OSError) as error:
                    self.skipTest(f"This host cannot create test directory symlinks: {error}")
                if surface == "masters":
                    self.cli("v2", "prepare", BATCH, root=root)
                    output = self.cli("v2", "sources", BATCH, "--masters", "masters", expected=1, root=root)
                else:
                    output = self.cli("v2", "prepare", BATCH, expected=1, root=root)
                self.assertRegex(output, r"(?i)(relative|escape|workspace|outside|symlink)")
                self.assert_preserved(outside, outside_bytes)

    def test_nested_master_directory_links_are_rejected_even_without_supported_images(self):
        self.command("prepare", BATCH)
        masters = self.create_masters()
        self.command("sources", BATCH, "--masters", "masters")
        outside = self.temporary_root / "outside"
        outside.mkdir()
        link = masters / "nested-link"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (NotImplementedError, OSError) as error:
            self.skipTest(f"This host cannot create test directory symlinks: {error}")
        preserved = self.snapshot(self.v2_root)

        for contents in ("empty", "unsupported_file"):
            if contents == "unsupported_file":
                (outside / "unrelated.txt").write_text("Synthetic external data must not be traversed", encoding="utf-8")
            outside_bytes = self.snapshot(outside)
            for arguments in (("sources", BATCH, "--masters", "masters"), ("status", BATCH)):
                with self.subTest(contents=contents, command=arguments[0]):
                    output = self.cli("v2", *arguments, expected=1)
                    self.assertRegex(output, r"(?i)(relative|escape|workspace|outside|link)")
                    self.assert_preserved(self.v2_root, preserved)
                    self.assert_preserved(outside, outside_bytes)


if __name__ == "__main__":
    unittest.main()
