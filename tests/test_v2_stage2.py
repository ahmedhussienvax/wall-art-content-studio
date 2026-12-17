"""Synthetic public-workflow regressions for authoritative V2 source/fact decisions."""

from argparse import Namespace
from copy import deepcopy
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from test_v2_validation import synthetic_layout


REPO = Path(__file__).resolve().parents[1]
BATCH = "synthetic-stage2"
REVIEWER = "SYNTHETIC ONLY test operator"
EVIDENCE = "SYNTHETIC ONLY: fixture review; no real artwork or commercial approval."


class V2Stage2Tests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="framzia-v2-stage2-test-")
        self.addCleanup(temporary.cleanup)
        self.temporary_root = Path(temporary.name)
        self.root = self.temporary_root / "workspace"
        self.batch = self.root / "inbox" / BATCH
        self.masters = self.root / "masters"
        self.batch.mkdir(parents=True)
        self.masters.mkdir()
        self.photo_names = [f"photo-{index}.png" for index in range(3)]
        for index, (photo_color, master_color) in enumerate(
                (("red", "orange"), ("green", "purple"), ("blue", "gold"))):
            Image.new("RGB", (120, 160), photo_color).save(self.batch / self.photo_names[index])
            Image.new("RGB", (90, 120), master_color).save(self.masters / self.photo_names[index])
        self.identities = [self.sha256(self.batch / name) for name in self.photo_names]
        self.master_identities = [self.sha256(self.masters / name) for name in self.photo_names]
        self.catalog_names = [f"SYNTHETIC ONLY product {index}" for index in range(3)]
        self.write_catalog()
        self.v2_root = self.root / "work" / "v2"
        self.command("prepare", BATCH)
        self.command("sources", BATCH, "--masters", "masters")
        prepared = self.command("facts", "prepare", BATCH)
        self.draft_path = self.root / prepared["draft_path"]
        self.draft = self.read_json(self.draft_path)
        self.assertEqual({row["source_sha256"] for row in self.draft["products"]}, set(self.identities))
        for row in self.draft["products"]:
            row["physical_variants"] = [{key: deepcopy(synthetic_layout(1)["slots"][0][key])
                                         for key in ("print", "outer_frame", "mat_cm", "frame_cm")}]
            row["evidence"] = {group: {"text": EVIDENCE, "observed_at": "2026-09-29"}
                               for group in ("identity", "destination", "print_sizes", "physical")}
        self.submit_facts()
        self.proposal = self.make_proposal()
        self.proposal_path = self.root / "synthetic-proposal.json"
        self.write_json(self.proposal_path, self.proposal)

    def cli(self, *arguments, expected=0):
        completed = subprocess.run(
            [sys.executable, "-B", str(REPO / "workflow.py"), "--root", str(self.root),
             "v2", *map(str, arguments)], capture_output=True, text=True, encoding="utf-8", timeout=30)
        output = completed.stdout + completed.stderr
        self.assertEqual(completed.returncode, expected, output)
        self.assertNotIn("Traceback", output)
        return completed.stdout if expected == 0 else output

    def command(self, *arguments):
        return json.loads(self.cli(*arguments))

    @staticmethod
    def read_json(path):
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def write_json(path, document):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    @staticmethod
    def sha256(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    @staticmethod
    def files(folder):
        return {path.relative_to(folder): path.read_bytes() for path in folder.rglob("*") if path.is_file()}

    def write_catalog(self):
        with (self.batch / "products.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["filename", "product_id", "name", "url", "sizes_cm"])
            for index, filename in enumerate(self.photo_names):
                writer.writerow([filename, f"TEST-{index}", self.catalog_names[index],
                                 f"https://framzia.com/product/synthetic-only-{index}", "30x40"])

    def make_proposal(self):
        return {"schema_version": 2, "kind": "proposal", "proposal_id": "synthetic-stage2",
                "name": "SYNTHETIC ONLY selected pair", "rationale": EVIDENCE, "room": "Synthetic room",
                "layout": synthetic_layout(2),
                "sources": {identity: {"sha256": identity, "source_kind": "product_photo",
                                        "review_status": "unreviewed"} for identity in self.identities},
                "products": {f"TEST-{index}": {"product_id": f"TEST-{index}", "verification": "unverified",
                                               "supported_print_sizes_cm": [{"width_cm": 30, "height_cm": 40}],
                                               "facts": {"name": self.catalog_names[index]}}
                             for index in range(3)},
                "observations": {identity: EVIDENCE for identity in self.identities},
                "assignments": [{"slot_id": f"slot-{index}", "source_sha256": self.identities[index],
                                  "product_id": f"TEST-{index}", "presentation": {"fit": "contain", "crop": None}}
                                 for index in range(2)],
                "editorial": {"ar": {"title": "اختبار فقط", "body": "نص تجريبي فقط"},
                              "en": {"title": "SYNTHETIC ONLY", "body": EVIDENCE}}}

    def facts_row(self, index=0):
        return next(row for row in self.draft["products"] if row["source_sha256"] == self.identities[index])

    def submit_facts(self):
        self.write_json(self.draft_path, self.draft)
        return self.command("facts", "submit", BATCH, self.draft_path.relative_to(self.root))

    def review(self, stage, index=0):
        return self.command("review", BATCH, stage, self.identities[index])

    def decide(self, stage, view, index=0, decision="approve", evidence=EVIDENCE, expected=0):
        arguments = ("decide", BATCH, stage, self.identities[index], decision,
                     "--expected-hash", view["review_hash"], "--reviewer", REVIEWER, "--evidence", evidence)
        return self.command(*arguments) if expected == 0 else self.cli(*arguments, expected=expected)

    def readiness(self, proposal=None):
        self.write_json(self.proposal_path, proposal or self.proposal)
        return self.command("readiness", BATCH, self.proposal_path.name)

    def approve_selected(self):
        self.approvals = {}
        for index in range(2):
            for stage in ("source", "product"):
                self.approvals[(stage, index)] = self.decide(stage, self.review(stage, index), index)
        ready = self.readiness()
        self.assertTrue(ready["source_product_ready"], ready)
        self.assertFalse(ready["production_ready"])
        return ready

    def assert_corruption_is_read_only(self, stage):
        corrupted = self.files(self.v2_root)
        for arguments in (("status", BATCH), ("readiness", BATCH, self.proposal_path.name),
                          ("review", BATCH, stage, self.identities[0])):
            with self.subTest(corrupted_command=arguments[0]):
                self.cli(*arguments, expected=1)
                self.assertEqual(self.files(self.v2_root), corrupted)

    def assert_head_publication_interrupted(self, operation, stage):
        original_replace = os.replace

        def interrupted_replace(source, destination):
            if Path(destination).name == "current.json":
                raise OSError("SYNTHETIC ONLY interrupted head publication")
            return original_replace(source, destination)

        with patch.object(os, "replace", interrupted_replace):
            with self.assertRaisesRegex(OSError, "interrupted head publication"):
                operation()
        self.assert_corruption_is_read_only(stage)

    def test_review_decision_readiness_and_replay_cannot_restore_reversed_approval(self):
        originals = self.files(self.batch)
        baseline = self.files(self.v2_root)
        initial = self.readiness()
        self.assertFalse(initial["source_product_ready"])
        self.assertFalse(initial["production_ready"])
        requests = {}
        for index in range(2):
            for stage in ("source", "product"):
                with self.subTest(stage=stage, identity=index):
                    view = self.review(stage, index)
                    self.assertTrue(view["can_approve"], view)
                    self.assertIsNone(view["current_decision"])
                    self.assertIn(self.identities[index], (self.root / view["review_path"]).read_text(encoding="utf-8"))
                    self.assertRegex(self.decide(stage, {**view, "review_hash": "0" * 64}, index, expected=1),
                                     r"(?i)(stale|hash|review)")
                    self.assertRegex(self.decide(stage, view, index, evidence="   ", expected=1), r"(?i)evidence")
                    decision = self.decide(stage, view, index)
                    requests[(stage, index)] = view
                    repeated = self.decide(stage, view, index)
                    self.assertEqual(repeated["decision_id"], decision["decision_id"])
                    self.assertTrue(repeated["idempotent"])
                    current = self.review(stage, index)
                    self.assertEqual(len(current["history"]), 1)
                    self.assertEqual(current["content_fingerprint"], view["content_fingerprint"])
                    self.assertNotEqual(current["review_hash"], view["review_hash"])
        ready = self.readiness()
        self.assertTrue(ready["source_product_ready"], ready)
        self.assertFalse(ready["production_ready"])
        readonly_state = self.files(self.v2_root)
        self.command("status", BATCH)
        self.command("readiness", BATCH, self.proposal_path.name)
        self.command("validate", self.proposal_path.name)
        self.assertEqual(self.files(self.v2_root), readonly_state)

        for stage, decision in (("source", "reject"), ("product", "request-changes")):
            with self.subTest(reversal=stage):
                reversed_result = self.decide(stage, self.review(stage), decision=decision,
                                              evidence=EVIDENCE + " Synthetic reversal.")
                reversed_view = self.review(stage)
                self.assertEqual(len(reversed_view["history"]), 2)
                replay = self.decide(stage, requests[(stage, 0)])
                self.assertFalse(replay["active"])
                after_replay = self.review(stage)
                self.assertEqual(after_replay["current_decision"]["decision_id"], reversed_result["decision_id"])
                self.assertEqual(after_replay["history"], reversed_view["history"])
                self.assertFalse(self.readiness()["source_product_ready"])
                self.assertRegex(self.decide(stage, requests[(stage, 0)], evidence=EVIDENCE + " Changed click.", expected=1),
                                 r"(?i)(stale|hash|review)")
        self.assertEqual(self.files(self.batch), originals)
        for path, content in baseline.items():
            self.assertEqual((self.v2_root / path).read_bytes(), content, f"Existing evidence changed: {path}")

    def test_unrelated_changes_and_filename_moves_preserve_selected_dependencies(self):
        ready = self.approve_selected()
        for label, proposal in (("unrelated", deepcopy(self.proposal)), ("arabic", deepcopy(self.proposal))):
            with self.subTest(edit=label):
                if label == "unrelated":
                    proposal["observations"][self.identities[2]] = EVIDENCE + " Unselected note."
                    proposal["products"]["TEST-2"]["facts"]["name"] = "Unselected synthetic claim"
                    proposal["products"]["TEST-0"]["facts"]["name"] = "Untrusted selected declaration"
                else:
                    proposal["editorial"]["ar"]["body"] = "اختبار معدل فقط"
                current = self.readiness(proposal)
                self.assertTrue(current["source_product_ready"], current)
                self.assertEqual(current["dependencies"], ready["dependencies"])
                changed = {key for key in ready["fingerprints"]
                           if ready["fingerprints"][key] != current["fingerprints"][key]}
                self.assertEqual(changed, {"ar"} if label == "arabic" else set())

        self.facts_row(2)["name"] = "SYNTHETIC ONLY unrelated changed fact"
        self.submit_facts()
        Image.new("RGB", (120, 160), "pink").save(self.batch / self.photo_names[2])
        Image.new("RGB", (90, 120), "cyan").save(self.masters / self.photo_names[2])
        self.catalog_names[2] = "SYNTHETIC ONLY unrelated catalog change"
        self.write_catalog()
        self.command("prepare", BATCH)
        self.command("sources", BATCH, "--masters", "masters")
        unchanged = self.readiness()
        self.assertTrue(unchanged["source_product_ready"], unchanged)
        self.assertEqual(unchanged["dependencies"], ready["dependencies"])
        self.assertEqual(unchanged["fingerprints"], ready["fingerprints"])

        old_name = self.photo_names[0]
        self.photo_names[0] = "moved-photo-0.png"
        (self.batch / old_name).rename(self.batch / self.photo_names[0])
        (self.masters / old_name).rename(self.masters / self.photo_names[0])
        self.write_catalog()
        self.command("prepare", BATCH)
        self.command("sources", BATCH, "--masters", "masters")
        moved = self.readiness()
        self.assertTrue(moved["source_product_ready"], moved)
        self.assertEqual(moved["dependencies"], ready["dependencies"])
        self.assertEqual(moved["fingerprints"], ready["fingerprints"])

    def test_selected_fact_version_invalidates_only_its_product_and_requires_fresh_review(self):
        ready = self.approve_selected()
        previous = self.review("product")
        unaffected = self.review("product", 1)
        self.facts_row()["name"] = "SYNTHETIC ONLY revised selected identity description"
        self.submit_facts()
        self.assertRegex(self.decide("product", previous, evidence=EVIDENCE + " Stale click.", expected=1),
                         r"(?i)(stale|hash|review)")
        self.assertFalse(self.readiness()["source_product_ready"])
        current = self.review("product")
        self.assertNotEqual(current["content_fingerprint"], previous["content_fingerprint"])
        self.assertEqual(self.review("product", 1)["review_hash"], unaffected["review_hash"])
        self.decide("product", current, evidence=EVIDENCE + " Revised selected fact reviewed.")
        updated = self.readiness()
        self.assertTrue(updated["source_product_ready"], updated)
        self.assertNotEqual(updated["dependencies"], ready["dependencies"])
        self.assertEqual({key for key in ready["fingerprints"]
                          if ready["fingerprints"][key] != updated["fingerprints"][key]}, {"shared", "ar", "en"})

    def test_product_association_and_conflicting_aliases_require_explicit_new_evidence(self):
        self.approve_selected()
        wrong_product = deepcopy(self.proposal)
        wrong_product["assignments"][0]["product_id"] = "TEST-1"
        self.assertFalse(self.readiness(wrong_product)["source_product_ready"])
        original_view = self.review("product")
        alias = self.batch / "conflicting-photo-alias.png"
        alias.write_bytes((self.batch / self.photo_names[0]).read_bytes())
        fresh = self.batch / "new-conflicting-photo.png"
        Image.new("RGB", (120, 160), "black").save(fresh)
        fresh_alias = self.batch / "new-conflicting-alias.png"
        fresh_alias.write_bytes(fresh.read_bytes())
        fresh_identity = self.sha256(fresh)
        with (self.batch / "products.csv").open("a", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow([alias.name, "CONFLICTING-TEST-ID", "SYNTHETIC ONLY conflicting alias",
                             "https://framzia.com/product/synthetic-conflict", "20x30"])
            for index, path in enumerate((fresh, fresh_alias)):
                writer.writerow([path.name, f"NEW-CONFLICT-{index}", f"SYNTHETIC ONLY conflict {index}",
                                 f"https://framzia.com/product/synthetic-new-conflict-{index}",
                                 "30x40" if index == 0 else "20x30"])
        self.command("prepare", BATCH)
        prepared = self.command("facts", "prepare", BATCH)
        self.draft = self.read_json(self.draft_path)
        seeded = next(row for row in self.draft["products"] if row["source_sha256"] == fresh_identity)
        for field in ("product_id", "name", "url"):
            self.assertIsNone(seeded[field], f"Conflicting imported {field} must not select a row")
        self.assertEqual(seeded["supported_print_sizes_cm"], [])
        summary = next(row for row in prepared["products"] if row["identity"] == self.identities[0])
        self.assertTrue(summary["catalog_issues"], "Conflicting aliases must be reported to the operator")
        self.assertFalse(self.readiness()["source_product_ready"])
        self.decide("product", original_view, evidence=EVIDENCE + " Stale pre-conflict click.", expected=1)
        self.facts_row()["evidence"]["identity"]["text"] = (
            EVIDENCE + " Explicitly selected TEST-0 despite the conflicting synthetic alias.")
        self.submit_facts()
        unknown_view = self.command("review", BATCH, "product", fresh_identity)
        self.assertFalse(unknown_view["can_approve"], unknown_view)
        view = self.review("product")
        html = (self.root / view["review_path"]).read_text(encoding="utf-8")
        self.assertIn("CONFLICTING-TEST-ID", html)
        self.decide("product", view, evidence=EVIDENCE + " Explicit conflict resolution.")
        self.assertTrue(self.readiness()["source_product_ready"])

    def test_unknown_facts_and_forged_destination_claims_cannot_be_approved(self):
        original = deepcopy(self.facts_row())
        cases = ("unknown_mat", "unknown_identity", "unobserved_destination", "optional_fact_without_evidence",
                 "bad_observation_date", "unsafe_url", "forged_flag")
        for scenario in cases:
            with self.subTest(scenario=scenario):
                row = self.facts_row()
                row.clear()
                row.update(deepcopy(original))
                if scenario == "unknown_mat":
                    row["physical_variants"][0]["mat_cm"] = None
                elif scenario == "unknown_identity":
                    row["product_id"] = None
                elif scenario == "unobserved_destination":
                    row["evidence"].pop("destination")
                elif scenario == "optional_fact_without_evidence":
                    row["optional_facts"]["material"] = "SYNTHETIC ONLY unevidenced material claim"
                elif scenario == "bad_observation_date":
                    row["evidence"]["identity"]["observed_at"] = "2026-02-30"
                elif scenario == "unsafe_url":
                    row["url"] = "https://framzia.com@outside.invalid/product/synthetic"
                else:
                    row["verification"] = "approved"
                self.write_json(self.draft_path, self.draft)
                if scenario in ("bad_observation_date", "unsafe_url", "forged_flag"):
                    self.cli("facts", "submit", BATCH, self.draft_path.relative_to(self.root), expected=1)
                else:
                    self.submit_facts()
                    view = self.review("product")
                    self.assertFalse(view["can_approve"], view)
                    self.assertTrue(view["issues"])
                    self.decide("product", view, expected=1)
                    self.assertFalse(self.readiness()["source_product_ready"])

        for destination in ("https://framzia.com/%2e%2e/product/synthetic",
                            "https://framzia.com:8443/product/synthetic"):
            with self.subTest(unsafe_destination=destination):
                row = self.facts_row()
                row.clear()
                row.update(deepcopy(original))
                row["url"] = destination
                self.write_json(self.draft_path, self.draft)
                self.cli("facts", "submit", BATCH, self.draft_path.relative_to(self.root), expected=1)

    def test_readiness_matches_verified_print_frame_and_explicit_zero_borders(self):
        self.approve_selected()
        for scenario in ("unsupported_print", "different_mat_and_outer"):
            with self.subTest(scenario=scenario):
                proposal = deepcopy(self.proposal)
                slot = proposal["layout"]["slots"][0]
                if scenario == "unsupported_print":
                    slot["print"] = {"width_cm": 45, "height_cm": 60}
                    slot["outer_frame"] = {"width_cm": 49, "height_cm": 64}
                    proposal["products"]["TEST-0"]["supported_print_sizes_cm"].append(slot["print"])
                else:
                    slot["mat_cm"] = dict.fromkeys(("left", "right", "top", "bottom"), 2)
                    slot["outer_frame"] = {"width_cm": 36, "height_cm": 46}
                self.write_json(self.proposal_path, proposal)
                self.assertTrue(self.command("validate", self.proposal_path.name)["passed"])
                blocked = self.command("readiness", BATCH, self.proposal_path.name)
                self.assertFalse(blocked["source_product_ready"], blocked)

        variant = self.facts_row()["physical_variants"][0]
        variant["mat_cm"] = dict.fromkeys(("left", "right", "top", "bottom"), 0)
        variant["frame_cm"] = dict.fromkeys(("left", "right", "top", "bottom"), 0)
        variant["outer_frame"] = deepcopy(variant["print"])
        self.submit_facts()
        self.decide("product", self.review("product"), evidence=EVIDENCE + " Explicit zero borders.")
        for field in ("print", "outer_frame", "mat_cm", "frame_cm"):
            self.proposal["layout"]["slots"][0][field] = deepcopy(variant[field])
        self.assertTrue(self.readiness()["source_product_ready"])

    def test_saved_record_tampering_and_declared_approval_flags_never_grant_readiness(self):
        for stage in ("source", "product"):
            with self.subTest(forged_declaration=stage):
                proposal = deepcopy(self.proposal)
                if stage == "source":
                    proposal["sources"][self.identities[0]]["review_status"] = "approved"
                else:
                    proposal["products"]["TEST-0"]["verification"] = "verified"
                self.write_json(self.proposal_path, proposal)
                self.cli("readiness", BATCH, self.proposal_path.name, expected=1)
        self.approve_selected()
        for stage in ("source", "product"):
            path = self.root / self.approvals[(stage, 0)]["record_path"]
            original = path.read_bytes()
            forged = self.read_json(path)
            forged["evidence"] = "FORGED: changed after the decision was committed"
            for corruption in (b'{"schema_version":', json.dumps(forged).encode("utf-8")):
                with self.subTest(stage=stage, corruption=corruption[:40]):
                    try:
                        path.write_bytes(corruption)
                        self.assert_corruption_is_read_only(stage)
                    finally:
                        path.write_bytes(original)

            head = path.parent / "current.json"
            approved_head = head.read_bytes()
            reversal = self.decide(stage, self.review(stage), decision="reject",
                                   evidence=EVIDENCE + " Synthetic missing-tail regression.")
            newest = self.root / reversal["record_path"]
            # Regression found 2026-09-29: deleting the rejection exposed the older approval.
            for target, replacement in ((newest, None), (head, None), (head, approved_head)):
                with self.subTest(stage=stage, missing_or_rolled_back=target.name, replacement=replacement):
                    committed = target.read_bytes()
                    try:
                        target.unlink() if replacement is None else target.write_bytes(replacement)
                        self.assert_corruption_is_read_only(stage)
                    finally:
                        target.write_bytes(committed)
            self.decide(stage, self.review(stage), evidence=EVIDENCE + " Synthetic restoration after corruption check.")
            self.assertTrue(self.readiness()["source_product_ready"])

        submitted = self.submit_facts()
        selected = next(row for row in submitted["products"] if row["identity"] == self.identities[0])
        previous_version = self.root / selected["record_path"]
        head = previous_version.parent.parent / "current.json"
        previous_head = head.read_bytes()
        self.facts_row()["name"] = "SYNTHETIC ONLY new fact version for corruption checks"
        revised = self.submit_facts()
        selected = next(row for row in revised["products"] if row["identity"] == self.identities[0])
        newest = self.root / selected["record_path"]
        forged = self.read_json(newest)
        forged["facts"]["name"] = "FORGED: replaced committed identity description"
        corruptions = ((newest, b'{"schema_version":'), (newest, json.dumps(forged).encode("utf-8")),
                       (newest, None), (previous_version, None), (head, None), (head, previous_head))
        for target, replacement in corruptions:
            with self.subTest(fact_record=target.name, replacement=replacement):
                committed = target.read_bytes()
                try:
                    target.unlink() if replacement is None else target.write_bytes(replacement)
                    self.assert_corruption_is_read_only("product")
                finally:
                    target.write_bytes(committed)

    def test_changed_selected_inputs_and_broken_snapshots_block_current_mapping(self):
        ready = self.approve_selected()
        for path in (self.batch / self.photo_names[0], self.masters / self.photo_names[0]):
            with self.subTest(changed_input=path.parent.name):
                view = self.review("source")
                original = path.read_bytes()
                try:
                    Image.new("RGB", (90, 120), "pink").save(path)
                    self.assertFalse(self.readiness()["source_product_ready"])
                    self.decide("source", view, evidence=EVIDENCE + " Stale changed bytes.", expected=1)
                finally:
                    path.write_bytes(original)
        self.assertTrue(self.readiness()["source_product_ready"])

        for fingerprint in (self.identities[0], self.master_identities[0]):
            blob = self.v2_root / "blobs" / fingerprint
            original = blob.read_bytes()
            for scenario in ("missing", "tampered"):
                with self.subTest(snapshot=fingerprint, scenario=scenario):
                    try:
                        if scenario == "missing":
                            blob.unlink()
                        else:
                            blob.write_bytes(b"SYNTHETIC ONLY corrupted snapshot")
                        corrupted = self.files(self.v2_root)
                        for arguments in (("readiness", BATCH, self.proposal_path.name),
                                          ("review", BATCH, "source", self.identities[0])):
                            self.cli(*arguments, expected=1)
                            self.assertEqual(self.files(self.v2_root), corrupted)
                    finally:
                        blob.write_bytes(original)

        previous = self.review("source")
        pairs = [{"photo": f"inbox/{BATCH}/{self.photo_names[index]}", "photo_sha256": self.identities[index],
                  "master": f"masters/{self.photo_names[master]}", "master_sha256": self.master_identities[master]}
                 for index, master in ((0, 2), (1, 1))]
        self.write_json(self.root / "synthetic-pairs.json", {"schema_version": 2, "kind": "source-pairs", "pairs": pairs})
        self.command("sources", BATCH, "--masters", "masters", "--pairs", "synthetic-pairs.json")
        self.assertFalse(self.readiness()["source_product_ready"])
        self.decide("source", previous, evidence=EVIDENCE + " Stale pre-remapping decision.", expected=1)
        current = self.review("source")
        self.assertNotEqual(current["content_fingerprint"], previous["content_fingerprint"])
        self.decide("source", current, evidence=EVIDENCE + " Explicitly reviewed the replacement synthetic master.")
        updated = self.readiness()
        self.assertTrue(updated["source_product_ready"], updated)
        self.assertEqual(updated["dependencies"][0]["master_sha256"], self.master_identities[2])
        self.assertNotEqual(updated["dependencies"][0]["source"], ready["dependencies"][0]["source"])
        self.assertEqual(updated["dependencies"][1], ready["dependencies"][1])

    def test_different_selected_photos_cannot_fill_distinct_slots_with_one_resolved_master(self):
        pairs = [{"photo": f"inbox/{BATCH}/{self.photo_names[index]}", "photo_sha256": self.identities[index],
                  "master": "masters/photo-0.png", "master_sha256": self.master_identities[0]} for index in range(2)]
        self.write_json(self.root / "synthetic-pairs.json", {"schema_version": 2, "kind": "source-pairs", "pairs": pairs})
        self.command("sources", BATCH, "--masters", "masters", "--pairs", "synthetic-pairs.json")
        for index in range(2):
            for stage in ("source", "product"):
                self.decide(stage, self.review(stage, index), index)
        self.assertTrue(self.command("validate", self.proposal_path.name)["passed"])
        blocked = self.readiness()
        self.assertFalse(blocked["source_product_ready"], blocked)
        self.assertRegex(json.dumps(blocked), r"(?i)(distinct|duplicate|same master)")

    def test_unavailable_source_candidates_need_new_explicit_mapping_before_approval(self):
        master = self.masters / self.photo_names[0]
        original = master.read_bytes()
        ambiguous_paths = [self.masters / "photo-0.jpg", self.masters / "photo-0.webp"]
        for scenario in ("missing", "identical", "ambiguous"):
            with self.subTest(candidate=scenario):
                try:
                    if scenario == "identical":
                        master.write_bytes((self.batch / self.photo_names[0]).read_bytes())
                    else:
                        master.unlink()
                    if scenario == "ambiguous":
                        for path, color in zip(ambiguous_paths, ("pink", "cyan")):
                            Image.new("RGB", (90, 120), color).save(path)
                    self.command("sources", BATCH, "--masters", "masters")
                    invalid_view = self.review("source")
                    self.assertFalse(invalid_view["can_approve"], invalid_view)
                    self.assertTrue(invalid_view["issues"])
                    self.decide("source", invalid_view, expected=1)
                finally:
                    master.write_bytes(original)
                    for path in ambiguous_paths:
                        if path.exists():
                            path.unlink()
        self.write_json(self.root / "synthetic-pairs.json", {"schema_version": 2, "kind": "source-pairs", "pairs": [
            {"photo": f"inbox/{BATCH}/{self.photo_names[0]}", "photo_sha256": self.identities[0],
             "master": "masters/photo-0.png", "master_sha256": self.master_identities[0]}]})
        self.command("sources", BATCH, "--masters", "masters", "--pairs", "synthetic-pairs.json")
        self.decide("source", invalid_view, expected=1)
        self.assertTrue(self.decide("source", self.review("source"))["active"])

    def test_interrupted_record_and_head_writes_fail_closed_and_exact_requests_retry(self):
        from framzia.v2.facts import submit_facts
        from framzia.v2.reviews import decide

        original_fdopen = os.fdopen
        for stage in ("source", "product"):
            with self.subTest(stage=stage):
                view = self.review(stage)
                before = self.files(self.v2_root)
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
                            raise OSError("SYNTHETIC ONLY interrupted decision write")
                        return self.stream.write(data)

                def interrupted_fdopen(descriptor, mode="r", *arguments, **keywords):
                    stream = original_fdopen(descriptor, mode, *arguments, **keywords)
                    return InterruptedWriter(stream) if "b" in mode and "w" in mode else stream

                request = Namespace(batch=BATCH, stage=stage, identity=self.identities[0], decision="approve",
                                    expected_hash=view["review_hash"], reviewer=REVIEWER, evidence=EVIDENCE)
                # A partial real filesystem write is the boundary; all domain objects remain real.
                with patch.object(os, "fdopen", interrupted_fdopen):
                    with self.assertRaisesRegex(OSError, "interrupted decision write"):
                        decide(self.root, request)
                self.assertTrue(interruption["injected"], "The interruption must reach a real write")
                self.assertEqual(self.files(self.v2_root), before)
                self.assertIsNone(self.review(stage)["current_decision"])
                self.assertFalse(self.readiness()["source_product_ready"])
                self.assert_head_publication_interrupted(lambda: decide(self.root, request), stage)
                result = self.decide(stage, view)
                self.assertTrue(result["active"])
                self.assertEqual(len(self.review(stage)["history"]), 1)

                reversal_view = self.review(stage)
                reversal_evidence = EVIDENCE + " Synthetic head-publication interruption."
                reversal = Namespace(batch=BATCH, stage=stage, identity=self.identities[0], decision="reject",
                                     expected_hash=reversal_view["review_hash"], reviewer=REVIEWER,
                                     evidence=reversal_evidence)
                self.assert_head_publication_interrupted(lambda: decide(self.root, reversal), stage)
                pending = self.files(self.v2_root)
                self.decide(stage, reversal_view, decision="reject", evidence=reversal_evidence + " Different request.",
                            expected=1)
                self.assertEqual(self.files(self.v2_root), pending)
                recovered = self.decide(stage, reversal_view, decision="reject", evidence=reversal_evidence)
                self.assertTrue(recovered["active"])
                self.assertEqual(self.review(stage)["current_decision"]["decision"], "reject")
                self.assertEqual(len(self.review(stage)["history"]), 2)
                repeated = self.decide(stage, reversal_view, decision="reject", evidence=reversal_evidence)
                self.assertEqual(repeated["decision_id"], recovered["decision_id"])
                self.assertEqual(len(self.review(stage)["history"]), 2)

        self.approve_selected()
        row = self.facts_row()
        row["name"] = "SYNTHETIC ONLY candidate interrupted before fact-head publication"
        self.write_json(self.draft_path, self.draft)
        relative = self.draft_path.relative_to(self.root)
        self.assert_head_publication_interrupted(lambda: submit_facts(self.root, BATCH, relative), "product")
        pending = self.files(self.v2_root)
        pending_name = row["name"]
        row["name"] = "SYNTHETIC ONLY different candidate cannot recover another submission"
        self.write_json(self.draft_path, self.draft)
        self.cli("facts", "submit", BATCH, relative, expected=1)
        for path, content in pending.items():
            if path != self.draft_path.relative_to(self.v2_root):
                self.assertEqual((self.v2_root / path).read_bytes(), content)
        row["name"] = pending_name
        recovered = self.submit_facts()
        self.assertEqual(recovered["new_approvals"], 0)
        self.assertEqual(self.review("product")["decision_status"], "stale")
        self.assertFalse(self.readiness()["source_product_ready"])
        committed = self.files(self.v2_root)
        self.submit_facts()
        self.assertEqual(self.files(self.v2_root), committed)
        self.decide("product", self.review("product"), evidence=EVIDENCE + " Recovered fact version reviewed.")
        self.assertTrue(self.readiness()["source_product_ready"])

    def test_stage2_paths_and_linked_decision_folders_cannot_escape_workspace(self):
        outside = self.temporary_root / "outside"
        outside.mkdir()
        self.write_json(outside / "facts.json", self.draft)
        self.write_json(outside / "proposal.json", self.proposal)
        external = self.files(outside)
        for command, filename in (("facts", "facts.json"), ("readiness", "proposal.json")):
            for path in (f"../outside/{filename}", str(outside / filename)):
                with self.subTest(command=command, path=path):
                    arguments = ("facts", "submit", BATCH, path) if command == "facts" else (command, BATCH, path)
                    self.assertRegex(self.cli(*arguments, expected=1), r"(?i)(relative|escape|workspace)")
        linked_input = self.root / "linked-proposal.json"
        can_symlink_file = True
        try:
            linked_input.symlink_to(outside / "proposal.json")
        except (NotImplementedError, OSError):
            can_symlink_file = False
        if can_symlink_file:
            try:
                self.assertRegex(self.cli("readiness", BATCH, linked_input.name, expected=1), r"(?i)(link|escape|workspace)")
            finally:
                if linked_input.is_symlink():
                    linked_input.unlink()

        result = self.decide("source", self.review("source"))
        decision_folder = (self.root / result["record_path"]).parent
        retained_folder = decision_folder.with_name(decision_folder.name + "-synthetic-retained")
        decision_folder.rename(retained_folder)
        can_symlink_dir = True
        try:
            decision_folder.symlink_to(outside, target_is_directory=True)
        except (NotImplementedError, OSError):
            can_symlink_dir = False
        try:
            if can_symlink_dir:
                self.assertRegex(self.cli("review", BATCH, "source", self.identities[0], expected=1),
                                 r"(?i)(link|escape|workspace)")
                self.assertEqual(self.files(outside), external)
        finally:
            if decision_folder.is_symlink():
                decision_folder.unlink()
            retained_folder.rename(decision_folder)

        if not can_symlink_file and not can_symlink_dir:
            self.skipTest("Symlink creation unsupported on unprivileged host.")


if __name__ == "__main__":
    unittest.main()
