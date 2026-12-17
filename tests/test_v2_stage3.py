"""Synthetic public-CLI regressions for inspections and exact artistic decisions."""

from copy import deepcopy
import csv
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from test_v2_validation import synthetic_layout


REPO = Path(__file__).resolve().parents[1]
BATCH = "synthetic-stage3"
REVIEWER = "SYNTHETIC ONLY QA operator"
EVIDENCE = "SYNTHETIC ONLY fixture evidence; no real inspection or owner approval."


class ReportElements(HTMLParser):
    def __init__(self):
        super().__init__()
        self.elements = []
        self.text = []

    def handle_starttag(self, tag, attributes):
        self.elements.append((tag, dict(attributes)))

    def handle_data(self, text):
        self.text.append(text)


class V2Stage3Tests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="framzia-v2-stage3-test-")
        self.addCleanup(temporary.cleanup)
        self.temporary_root = Path(temporary.name)
        self.root = self.temporary_root / "workspace"
        self.batch = self.root / "inbox" / BATCH
        self.batch.mkdir(parents=True)
        self.photo_names, self.identities = [], []
        for index in range(12):
            self.add_photo(index)
        self.write_catalog()
        self.command("prepare", BATCH)
        self.v2_root = self.root / "work" / "v2"
        prepared = self.command("observations", "prepare", BATCH)
        self.observation_path = self.root / prepared["draft_path"]
        self.observation_draft = self.read_json(self.observation_path)
        self.observations = {row["source_sha256"]: row for row in self.observation_draft["observations"]}
        self.candidates = [self.make_candidate("candidate-a", [0, 1, 2]),
                           self.make_candidate("candidate-b", [3, 4, 5])]
        self.candidate_path = self.root / "synthetic-candidates.json"
        self.proposal_path = self.root / "synthetic-proposal.json"
        self.shortlist_path = self.root / "synthetic-shortlist.json"

    def cli(self, *arguments, expected=0):
        completed = subprocess.run(
            [sys.executable, "-B", str(REPO / "workflow.py"), "--root", str(self.root),
             "v2", *map(str, arguments)], capture_output=True, text=True, encoding="utf-8", timeout=45)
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
        path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def files(folder):
        return {path.relative_to(folder): path.read_bytes() for path in folder.rglob("*") if path.is_file()}

    def add_photo(self, index):
        name = f"synthetic-photo-{index}.png"
        image = Image.new("RGB", (120, 160), ((index * 37) % 255, (index * 53) % 255, (index * 19) % 255))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, 11, 159), fill="magenta")
        draw.rectangle((108, 0, 119, 159), fill="lime")
        draw.ellipse((20, 20 + index, 75, 100 + index), fill="white")
        image.save(self.batch / name)
        self.photo_names.append(name)
        self.identities.append(hashlib.sha256((self.batch / name).read_bytes()).hexdigest())

    def write_catalog(self):
        with (self.batch / "products.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["filename", "product_id", "name", "url", "sizes_cm"])
            for index, name in enumerate(self.photo_names):
                writer.writerow([name, f"SYN-{index}", f"SYNTHETIC ONLY product {index}",
                                 f"https://framzia.com/product/synthetic-stage3-{index}", "30x40"])

    def make_candidate(self, candidate_id, indices):
        selected = [self.identities[index] for index in indices]
        proposal = {"schema_version": 2, "kind": "proposal", "proposal_id": candidate_id,
                    "name": f"SYNTHETIC ONLY {candidate_id}", "rationale": EVIDENCE, "room": "Synthetic room",
                    "layout": synthetic_layout(len(indices)),
                    "sources": {identity: {"sha256": identity, "source_kind": "product_photo", "review_status": "unreviewed"}
                                for identity in self.identities},
                    "products": {f"SYN-{index}": {"product_id": f"SYN-{index}", "verification": "unverified",
                                                  "supported_print_sizes_cm": [{"width_cm": 30, "height_cm": 40}],
                                                  "facts": {"name": f"SYNTHETIC ONLY product {index}"}}
                                 for index in range(len(self.identities))},
                    "observations": {identity: "SYNTHETIC inline declaration is not a saved inspection."
                                     for identity in self.identities},
                    "assignments": [{"slot_id": f"slot-{slot}", "source_sha256": identity,
                                     "product_id": f"SYN-{indices[slot]}", "presentation": {"fit": "contain", "crop": None}}
                                    for slot, identity in enumerate(selected)],
                    "editorial": {"ar": {"title": "اختبار فقط", "body": "نص تجريبي"},
                                  "en": {"title": "SYNTHETIC ONLY", "body": EVIDENCE}}}
        curation = {field: f"SYNTHETIC ONLY {candidate_id}: {field} interpretation for the fixture."
                    for field in ("idea", "room_relationship", "hierarchy", "coherence", "tension", "distinctiveness")}
        curation["roles"] = {identity: {"role": f"SYNTHETIC ONLY exact artwork {slot} supports the fixture sequence.",
                                        "replacement_challenge": f"SYNTHETIC ONLY replacing artwork {slot} loses its asymmetric marker."}
                              for slot, identity in enumerate(selected)}
        return {"candidate_id": candidate_id, "proposal": proposal, "curation": curation}

    def fill_inspections(self, indices):
        for index in indices:
            identity = self.identities[index]
            self.observations[identity].update({
                "inspector": REVIEWER, "method": "direct_image_view", "inspected_at": "2026-09-29",
                "evidence": EVIDENCE, "visual_description": f"SYNTHETIC ONLY image {index}: asymmetric left and right markers.",
                "interpretation": f"SYNTHETIC ONLY interpretation for fixture {index}.", "disposition": "include",
                "uncertainties": [], "exclusion_reason": None})

    def inspect(self, indices=None):
        indices = list(range(12)) if indices is None else list(indices)
        self.fill_inspections(indices)
        return self.submit_observations(indices)

    def submit_observations(self, indices):
        draft = {**self.observation_draft, "observations": [self.observations[self.identities[index]] for index in indices]}
        self.write_json(self.observation_path, draft)
        return self.command("observations", "submit", BATCH, self.observation_path.relative_to(self.root))

    def submit_candidates(self, candidates=None):
        self.write_json(self.candidate_path, {"schema_version": 2, "kind": "creative-candidates-draft",
                                             "batch": BATCH, "candidates": candidates or self.candidates})
        return self.command("candidates", "submit", BATCH, self.candidate_path.name)

    def review(self, index=0):
        return self.command("creative", "review", BATCH, self.candidates[index]["candidate_id"])

    def decide(self, view, index=0, decision="approve", evidence=EVIDENCE, expected=0):
        arguments = ("creative", "decide", BATCH, self.candidates[index]["candidate_id"], decision,
                     "--expected-hash", view["review_hash"], "--reviewer", REVIEWER, "--evidence", evidence)
        return self.command(*arguments) if expected == 0 else self.cli(*arguments, expected=expected)

    def readiness(self, index=0, proposal=None):
        self.write_json(self.proposal_path, proposal or self.candidates[index]["proposal"])
        return self.command("readiness", BATCH, self.proposal_path.name)

    def compare(self):
        self.write_json(self.shortlist_path, {"schema_version": 2, "kind": "creative-shortlist", "batch": BATCH,
                                             "title": "SYNTHETIC ONLY alternatives", "reason": EVIDENCE,
                                             "candidates": [candidate["candidate_id"] for candidate in self.candidates]})
        return self.command("candidates", "compare", BATCH, self.shortlist_path.name)

    def head(self, stream, identity):
        folder = self.v2_root / BATCH
        folder = folder / "observations" if stream == "observations" else folder / "creative" / stream
        return folder / identity / "current.json"

    def approve_candidate(self, index=0):
        view = self.review(index)
        self.assertTrue(view["can_approve"], view)
        return self.decide(view, index)

    def interrupt_record_write(self, arguments):
        from workflow import execute, parser

        original_fdopen = os.fdopen

        class PartialWriter:
            def __init__(self, stream):
                self.stream = stream

            def __enter__(self):
                return self

            def __exit__(self, *arguments):
                return self.stream.__exit__(*arguments)

            def __getattr__(self, name):
                return getattr(self.stream, name)

            def write(self, content):
                self.stream.write(content[:max(1, len(content) // 2)])
                self.stream.flush()
                raise OSError("SYNTHETIC ONLY interrupted file write")

        def partial_fdopen(descriptor, mode="r", *arguments, **keywords):
            stream = original_fdopen(descriptor, mode, *arguments, **keywords)
            return PartialWriter(stream) if "w" in mode and "b" in mode else stream

        request = parser().parse_args(["--root", str(self.root), "v2", *map(str, arguments)])
        with patch.object(os, "fdopen", partial_fdopen):
            with self.assertRaisesRegex(OSError, "interrupted file write"):
                execute(self.root, request)

    def interrupt_head_write(self, arguments, head):
        from workflow import execute, parser

        original_replace = os.replace

        def failed_replace(source, destination):
            if Path(destination) == head:
                raise OSError("SYNTHETIC ONLY interrupted head publication")
            return original_replace(source, destination)

        request = parser().parse_args(["--root", str(self.root), "v2", *map(str, arguments)])
        with patch.object(os, "replace", failed_replace):
            with self.assertRaisesRegex(OSError, "interrupted head publication"):
                execute(self.root, request)

    def assert_pending_reads_are_blocked(self, stream):
        before = self.files(self.v2_root)
        checks = [("status", BATCH)]
        if stream == "observations":
            checks.append(("observations", "context", BATCH, "--identities", self.identities[0]))
        else:
            self.write_json(self.proposal_path, self.candidates[0]["proposal"])
            checks.extend((("creative", "review", BATCH, "candidate-a"),
                           ("readiness", BATCH, self.proposal_path.name)))
        for arguments in checks:
            self.cli(*arguments, expected=1)
            self.assertEqual(self.files(self.v2_root), before)

    def test_compact_context_is_bounded_read_only_and_does_not_claim_inspection(self):
        for index in range(12, 32):
            self.add_photo(index)
        self.write_catalog()
        self.command("prepare", BATCH)
        before = self.files(self.v2_root)
        first = self.command("observations", "context", BATCH)
        self.assertEqual((first["total"], first["limit"], len(first["items"])), (32, 25, 25))
        second = self.command("observations", "context", BATCH, "--offset", first["next_offset"])
        self.assertEqual(len(second["items"]), 7)
        self.assertIsNone(second["next_offset"])
        first_ids = {item["identity"] for item in first["items"]}
        second_ids = {item["identity"] for item in second["items"]}
        self.assertFalse(first_ids & second_ids)
        self.assertEqual(first_ids | second_ids, set(self.identities))
        self.assertTrue(all(item["observation_status"] == "uninspected" for item in first["items"]))
        compact = json.dumps(first)
        self.assertNotIn("data:image", compact)
        self.assertNotIn("base64", compact)
        selected = self.command("observations", "context", BATCH, "--identities", self.identities[0], self.identities[6],
                                "--limit", 2)
        self.assertEqual(len(selected["items"]), 2)
        self.assertEqual({item["identity"] for item in selected["items"]}, {self.identities[0], self.identities[6]})
        for arguments in (("--limit", 0), ("--limit", 51), ("--offset", -1), ("--identities", "0" * 64)):
            with self.subTest(arguments=arguments):
                self.cli("observations", "context", BATCH, *arguments, expected=1)
        self.assertEqual(self.files(self.v2_root), before)
        self.inspect([0])
        uncertainties = [f"SYNTHETIC ONLY uncertainty {index}: " + "x" * 2000 for index in range(100)]
        self.observations[self.identities[0]]["uncertainties"] = uncertainties
        submission = self.submit_observations([0])
        bounded = self.command("observations", "context", BATCH, "--identities", self.identities[0], "--limit", 1)
        self.assertLess(len(json.dumps(bounded)), 64_000, "One context item must not expand the full long uncertainty list")
        stored = self.root / submission["observations"][0]["record_path"]
        self.assertEqual(self.read_json(stored)["payload"]["observation"]["uncertainties"], uncertainties)
        saved_draft = self.read_json(self.observation_path)
        edited = saved_draft["observations"][0]
        edited["interpretation"] = "SYNTHETIC ONLY unsaved draft work must survive another context page."
        self.write_json(self.observation_path, saved_draft)
        self.command("observations", "prepare", BATCH, "--offset", 25)
        expanded = self.read_json(self.observation_path)
        retained = next(row for row in expanded["observations"] if row["source_sha256"] == edited["source_sha256"])
        self.assertEqual(retained, edited)
        self.submit_candidates()
        view = self.review()
        self.assertFalse(view["can_approve"], view)
        self.assertTrue(view["issues"])
        self.decide(view, expected=1)
        self.assertFalse(self.readiness()["creative_ready"])

    def test_inspection_alternatives_decisions_and_reversed_replay_preserve_stage_boundaries(self):
        original_images = self.files(self.batch)
        self.inspect()
        self.submit_candidates()
        self.compare()
        view = self.review()
        self.assertTrue(view["can_approve"], view)
        self.decide({**view, "review_hash": "0" * 64}, expected=1)
        self.decide(view, evidence="   ", expected=1)
        first = self.decide(view)
        self.assertEqual(self.decide(view)["decision_id"], first["decision_id"])
        approved = self.readiness()
        self.assertTrue(approved["creative_ready"], approved)
        self.assertFalse(approved["source_product_ready"])
        self.assertFalse(approved["production_ready"])
        before = self.files(self.v2_root)
        self.command("status", BATCH)
        self.command("observations", "context", BATCH)
        self.command("readiness", BATCH, self.proposal_path.name)
        self.command("validate", self.proposal_path.name)
        self.assertEqual(self.files(self.v2_root), before)
        for outcome in ("request-changes", "reject"):
            with self.subTest(outcome=outcome):
                reversed_result = self.decide(self.review(), decision=outcome, evidence=EVIDENCE + " Synthetic reversal.")
                current = self.review()
                replay = self.decide(view)
                self.assertFalse(replay["active"])
                self.assertEqual(self.review()["current_decision"]["version"], reversed_result["decision_id"])
                self.assertEqual(self.review()["current_decision"]["payload"]["decision"], outcome)
                self.assertEqual(self.review()["history"], current["history"])
                self.assertFalse(self.readiness()["creative_ready"])
                self.decide(view, evidence=EVIDENCE + " A different stale request.", expected=1)
        self.assertEqual(self.files(self.batch), original_images)
        self.assertFalse((self.v2_root / BATCH / "decisions").exists(), "Creative decisions must not write Stage 2 authority")
        self.assertFalse((self.root / "exports").exists())

    def test_unrelated_edits_alias_moves_and_one_language_leave_artistic_approval_current(self):
        self.inspect()
        self.submit_candidates()
        self.approve_candidate()
        approved = self.readiness()
        original_view = self.review()
        original_head = self.head("candidates", "candidate-a").read_bytes()
        self.observations[self.identities[9]]["interpretation"] += " Unselected new interpretation."
        self.submit_observations([9])
        self.candidates[1]["curation"]["idea"] += " Alternative-only revision."
        self.candidates[0]["proposal"]["observations"][self.identities[9]] = "Unselected inline revision"
        self.candidates[0]["proposal"]["products"]["SYN-9"]["facts"]["name"] = "Unselected catalog declaration"
        self.submit_candidates()
        unchanged = self.readiness()
        self.assertTrue(unchanged["creative_ready"], unchanged)
        self.assertEqual(self.review()["candidate_version"], original_view["candidate_version"])
        self.assertEqual(unchanged["creative_fingerprints"], approved["creative_fingerprints"])
        old_name = self.photo_names[0]
        self.photo_names[0] = "renamed-synthetic-photo.png"
        (self.batch / old_name).rename(self.batch / self.photo_names[0])
        self.write_catalog()
        self.command("prepare", BATCH)
        self.submit_candidates()
        self.assertTrue(self.readiness()["creative_ready"])
        self.assertEqual(self.head("candidates", "candidate-a").read_bytes(), original_head)
        translated = deepcopy(self.candidates[0]["proposal"])
        translated["editorial"]["ar"]["body"] = "تعديل عربي تجريبي فقط"
        changed = self.readiness(proposal=translated)
        self.assertTrue(changed["creative_ready"], changed)
        changed_languages = {key for key in approved["creative_fingerprints"]
                             if approved["creative_fingerprints"][key] != changed["creative_fingerprints"][key]}
        self.assertEqual(changed_languages, {"ar"})
        self.candidates[0]["proposal"] = translated
        self.submit_candidates()
        self.assertEqual(self.head("candidates", "candidate-a").read_bytes(), original_head)
        self.assertTrue(self.readiness()["creative_ready"])

    def test_selected_observation_and_candidate_revisions_require_fresh_review_without_old_approval_reactivation(self):
        self.inspect()
        self.submit_candidates()
        approved_view = self.review()
        self.decide(approved_view)
        unaffected = self.review(1)
        self.observations[self.identities[0]]["interpretation"] += " Selected changed interpretation."
        self.submit_observations([0])
        self.assertFalse(self.readiness()["creative_ready"])
        self.decide(approved_view, evidence=EVIDENCE + " Stale selected-inspection request.", expected=1)
        self.submit_candidates()
        selected_view = self.review()
        self.assertNotEqual(selected_view["candidate_version"], approved_view["candidate_version"])
        self.assertEqual(self.review(1)["review_hash"], unaffected["review_hash"])
        self.decide(selected_view)
        unchanged = self.files(self.head("candidates", "candidate-a").parent)
        self.submit_candidates()
        self.assertEqual(self.files(self.head("candidates", "candidate-a").parent), unchanged)
        original_candidate = deepcopy(self.candidates[0])
        self.candidates[0]["curation"]["tension"] += " A changed selected curatorial reading."
        self.submit_candidates()
        changed_view = self.review()
        self.assertNotEqual(changed_view["candidate_version"], selected_view["candidate_version"])
        self.assertFalse(self.readiness()["creative_ready"])
        self.candidates[0] = original_candidate
        self.submit_candidates()
        returned = self.review()
        self.assertNotEqual(returned["candidate_version"], selected_view["candidate_version"])
        self.assertFalse(self.readiness()["creative_ready"])
        self.decide(returned)
        self.assertTrue(self.readiness()["creative_ready"])

    def test_altered_membership_or_layout_cannot_borrow_approval_from_the_same_candidate_id(self):
        self.inspect()
        self.submit_candidates()
        self.approve_candidate()
        for scenario in ("membership", "ordering", "layout", "selected_inline_note"):
            with self.subTest(scenario=scenario):
                proposal = deepcopy(self.candidates[0]["proposal"])
                if scenario == "membership":
                    proposal["assignments"][2]["source_sha256"] = self.identities[9]
                    proposal["assignments"][2]["product_id"] = "SYN-9"
                elif scenario == "ordering":
                    proposal["assignments"][0]["slot_id"], proposal["assignments"][1]["slot_id"] = "slot-1", "slot-0"
                elif scenario == "layout":
                    proposal["layout"]["slots"][0]["y_cm"] += 5
                else:
                    proposal["observations"][self.identities[0]] += " Changed selected interpretation."
                self.assertFalse(self.readiness(proposal=proposal)["creative_ready"])
                self.assertTrue(self.readiness()["creative_ready"])

    def test_incomplete_inspections_and_forged_flags_cannot_replace_saved_visual_evidence(self):
        self.inspect([0, 1])
        self.submit_candidates()
        view = self.review()
        self.assertFalse(view["can_approve"], view)
        self.decide(view, expected=1)
        self.inspect([2])
        self.submit_candidates()
        self.assertTrue(self.review()["can_approve"])
        original = deepcopy(self.observations[self.identities[0]])
        for scenario in ("no_inspector", "catalog_method", "no_evidence", "excluded", "forged_flag"):
            with self.subTest(scenario=scenario):
                row = self.observations[self.identities[0]]
                row.clear()
                row.update(deepcopy(original))
                if scenario == "no_inspector":
                    row["inspector"] = None
                elif scenario == "catalog_method":
                    row["method"] = "catalog_metadata"
                elif scenario == "no_evidence":
                    row["evidence"] = None
                elif scenario == "excluded":
                    row["disposition"] = "exclude"
                    row["exclusion_reason"] = EVIDENCE + " Fixture deliberately excluded."
                else:
                    row["inspected"] = True
                draft = {**self.observation_draft, "observations": [row]}
                self.write_json(self.observation_path, draft)
                if scenario in ("catalog_method", "forged_flag"):
                    self.cli("observations", "submit", BATCH, self.observation_path.relative_to(self.root), expected=1)
                else:
                    self.submit_observations([0])
                    self.submit_candidates()
                    blocked = self.review()
                    self.assertFalse(blocked["can_approve"], blocked)
                    self.decide(blocked, expected=1)
        self.observations[self.identities[0]] = original
        self.submit_observations([0])
        self.candidates[0]["curation"]["roles"][self.identities[0]]["replacement_challenge"] = None
        self.submit_candidates()
        self.assertFalse(self.review()["can_approve"])
        forged_candidate = deepcopy(self.candidates[0])
        forged_candidate["approved"] = True
        self.write_json(self.candidate_path, {"schema_version": 2, "kind": "creative-candidates-draft",
                                             "batch": BATCH, "candidates": [forged_candidate]})
        self.cli("candidates", "submit", BATCH, self.candidate_path.name, expected=1)

    def test_six_and_twelve_piece_alternatives_use_declared_geometry_and_preserve_sources(self):
        self.inspect()
        self.candidates = [self.make_candidate("candidate-a", list(range(6))),
                           self.make_candidate("candidate-b", list(range(12)))]
        self.candidates[0]["proposal"]["layout"] = synthetic_layout(6, mixed=True)
        for product in self.candidates[0]["proposal"]["products"].values():
            product["supported_print_sizes_cm"].append({"width_cm": 20, "height_cm": 30})
        self.submit_candidates()
        for index in range(2):
            self.assertTrue(self.review(index)["can_approve"], self.review(index))
        self.compare()
        for scenario in ("duplicate_artwork", "overlap", "crop", "mirror", "unsupported_size"):
            with self.subTest(scenario=scenario):
                candidate = deepcopy(self.candidates[0])
                proposal = candidate["proposal"]
                if scenario == "duplicate_artwork":
                    proposal["assignments"][1]["source_sha256"] = self.identities[0]
                elif scenario == "overlap":
                    proposal["layout"]["slots"][1]["x_cm"] = proposal["layout"]["slots"][0]["x_cm"]
                elif scenario == "crop":
                    proposal["assignments"][0]["presentation"]["crop"] = {
                        "units": "normalized", "x": 0, "y": 0, "width": 0.5, "height": 1}
                elif scenario == "mirror":
                    proposal["assignments"][0]["presentation"]["mirror"] = True
                else:
                    proposal["products"]["SYN-1"]["supported_print_sizes_cm"] = [{"width_cm": 30, "height_cm": 40}]
                self.write_json(self.candidate_path, {"schema_version": 2, "kind": "creative-candidates-draft",
                                                     "batch": BATCH, "candidates": [candidate]})
                self.cli("candidates", "submit", BATCH, self.candidate_path.name, expected=1)
        self.candidates[1]["curation"]["idea"] = self.candidates[0]["curation"]["idea"]
        self.submit_candidates()
        self.write_json(self.shortlist_path, {"schema_version": 2, "kind": "creative-shortlist", "batch": BATCH,
                                             "title": "SYNTHETIC duplicate idea", "reason": EVIDENCE,
                                             "candidates": ["candidate-a", "candidate-b"]})
        self.cli("candidates", "compare", BATCH, self.shortlist_path.name, expected=1)

    def test_inspections_bind_current_batch_images_and_explicit_masters_without_substitution(self):
        other_batch = self.root / "inbox" / "other-synthetic-batch"
        other_batch.mkdir()
        other_photo = other_batch / "other.png"
        Image.new("RGB", (80, 100), "orange").save(other_photo)
        other_identity = hashlib.sha256(other_photo.read_bytes()).hexdigest()
        self.command("prepare", other_batch.name)
        self.cli("observations", "context", BATCH, "--identities", other_identity, expected=1)
        masters = self.root / "masters"
        masters.mkdir()
        master = masters / self.photo_names[0]
        Image.new("RGB", (90, 120), "purple").save(master)
        master_identity = hashlib.sha256(master.read_bytes()).hexdigest()
        self.command("sources", BATCH, "--masters", masters.name)
        explicit = self.command("observations", "prepare", BATCH, "--identities", master_identity)
        draft = self.read_json(self.root / explicit["draft_path"])
        master_row = next(row for row in draft["observations"] if row["source_sha256"] == master_identity)
        self.inspect()
        self.submit_candidates()
        original_view = self.review()
        self.assertIn(self.identities[0], json.dumps(original_view))
        self.approve_candidate()
        candidate = self.candidates[0]
        candidate["proposal"]["sources"][master_identity] = {
            "sha256": master_identity, "source_kind": "artwork_master", "review_status": "unreviewed"}
        candidate["proposal"]["observations"][master_identity] = "Inline master description cannot substitute for inspection."
        candidate["proposal"]["assignments"][0]["source_sha256"] = master_identity
        candidate["curation"]["roles"][master_identity] = candidate["curation"]["roles"].pop(self.identities[0])
        self.submit_candidates()
        self.assertFalse(self.review()["can_approve"])
        master_row.update({**deepcopy(self.observations[self.identities[0]]), "source_sha256": master_identity})
        self.write_json(self.observation_path, {**self.observation_draft, "observations": [master_row]})
        self.command("observations", "submit", BATCH, self.observation_path.relative_to(self.root))
        self.submit_candidates()
        self.approve_candidate()
        self.assertTrue(self.readiness()["creative_ready"])

        saved = master.read_bytes()
        try:
            Image.new("RGB", (90, 120), "yellow").save(master)
            self.cli("observations", "context", BATCH, "--identities", master_identity, expected=1)
            self.assertFalse(self.readiness()["creative_ready"])
        finally:
            master.write_bytes(saved)
        another_masters = self.root / "different-masters"
        another_masters.mkdir()
        Image.new("RGB", (90, 120), "cyan").save(another_masters / self.photo_names[0])
        self.command("sources", BATCH, "--masters", another_masters.name)
        self.cli("observations", "context", BATCH, "--identities", master_identity, expected=1)
        self.cli("observations", "submit", BATCH, self.observation_path.relative_to(self.root), expected=1)

    def test_missing_modified_and_rolled_back_histories_fail_closed_without_read_repairs(self):
        self.inspect()
        self.submit_candidates()
        self.approve_candidate()
        heads = {"observations": self.head("observations", self.identities[0]),
                 "candidates": self.head("candidates", "candidate-a"),
                 "decisions": self.head("decisions", "candidate-a")}
        earlier = {stream: head.read_bytes() for stream, head in heads.items()}
        self.observations[self.identities[0]]["interpretation"] += " New selected inspection."
        self.submit_observations([0])
        self.submit_candidates()
        self.approve_candidate()
        earlier["decisions"] = heads["decisions"].read_bytes()
        self.decide(self.review(), decision="reject", evidence=EVIDENCE + " Latest rejection must never disappear.")
        self.readiness()
        for stream, head in heads.items():
            newest = sorted((head.parent / "versions").glob("*.json"))[-1]
            corruptions = ((newest, None), (newest, b'{"schema_version":'), (head, None), (head, earlier[stream]))
            for target, replacement in corruptions:
                with self.subTest(stream=stream, target=target.name, replacement=replacement):
                    original = target.read_bytes()
                    try:
                        if replacement is None:
                            target.unlink()
                        else:
                            target.write_bytes(replacement)
                        before = self.files(self.v2_root)
                        checks = [("status", BATCH), ("creative", "review", BATCH, "candidate-a"),
                                  ("readiness", BATCH, self.proposal_path.name)]
                        if stream == "observations":
                            checks.append(("observations", "context", BATCH, "--identities", self.identities[0]))
                        for arguments in checks:
                            self.cli(*arguments, expected=1)
                            self.assertEqual(self.files(self.v2_root), before)
                    finally:
                        target.write_bytes(original)
        blob = self.v2_root / "blobs" / self.identities[0]
        original = blob.read_bytes()
        for corruption in (None, b"SYNTHETIC ONLY damaged image snapshot"):
            with self.subTest(snapshot=corruption):
                try:
                    if corruption is None:
                        blob.unlink()
                    else:
                        blob.write_bytes(corruption)
                    before = self.files(self.v2_root)
                    for arguments in (("observations", "context", BATCH, "--identities", self.identities[0]),
                                      ("creative", "review", BATCH, "candidate-a"),
                                      ("readiness", BATCH, self.proposal_path.name)):
                        self.cli(*arguments, expected=1)
                        self.assertEqual(self.files(self.v2_root), before)
                finally:
                    blob.write_bytes(original)

        decision = self.read_json(heads["decisions"])
        record = self.read_json(heads["decisions"].parent / "versions" / f'{decision["sequence"]:08d}-{decision["version"]}.json')
        reviewed = self.v2_root / BATCH / "creative" / "reviews" / "candidate-a" / record["payload"]["review_hash"]
        for artifact in (reviewed / "review.html", reviewed / "review.json"):
            original = artifact.read_bytes()
            for corruption in (None, b"SYNTHETIC ONLY altered exact review"):
                with self.subTest(artifact=artifact.name, corruption=corruption):
                    try:
                        if corruption is None:
                            artifact.unlink()
                        else:
                            artifact.write_bytes(corruption)
                        before = self.files(self.v2_root)
                        for arguments in (("status", BATCH), ("creative", "review", BATCH, "candidate-a"),
                                          ("readiness", BATCH, self.proposal_path.name)):
                            self.cli(*arguments, expected=1)
                            self.assertEqual(self.files(self.v2_root), before)
                    finally:
                        artifact.write_bytes(original)

    def test_review_and_comparison_escape_text_and_contain_all_input_output_paths(self):
        self.inspect()
        unsafe = '<script>alert("SYNTHETIC ONLY")</script><img src=x onerror="bad()"> اختبار'
        self.observations[self.identities[0]]["interpretation"] = unsafe
        self.submit_observations([0])
        self.candidates[0]["curation"]["idea"] = unsafe
        self.submit_candidates()
        self.compare()
        self.review()
        reports = list((self.v2_root / BATCH / "creative").rglob("*.html"))
        self.assertGreaterEqual(len(reports), 2)
        found_escaped_text = False
        for path in reports:
            markup = path.read_text(encoding="utf-8")
            parsed = ReportElements()
            parsed.feed(markup)
            self.assertFalse(any(tag == "script" for tag, _ in parsed.elements))
            self.assertFalse(any(key.lower().startswith("on") for _, attributes in parsed.elements for key in attributes))
            self.assertNotIn("<script>alert", markup)
            self.assertTrue(any(tag == "img" for tag, _ in parsed.elements))
            found_escaped_text |= unsafe in "".join(parsed.text)
            for tag, attributes in parsed.elements:
                if tag == "a" and "download" in attributes:
                    snapshot = (path.parent / attributes["href"]).resolve()
                    self.assertTrue(snapshot.is_relative_to(self.v2_root.resolve()))
                    self.assertEqual(hashlib.sha256(snapshot.read_bytes()).hexdigest(), snapshot.name)
        self.assertTrue(found_escaped_text)
        outside = self.temporary_root / "outside"
        outside.mkdir()
        paths = {"observations": self.observation_path, "candidates": self.candidate_path, "compare": self.shortlist_path}
        for operation, source in paths.items():
            external = outside / source.name
            external.write_bytes(source.read_bytes())
            arguments = ("candidates", "compare") if operation == "compare" else (operation, "submit")
            for escaped in (str(external), f"../outside/{external.name}"):
                self.cli(*arguments, BATCH, escaped, expected=1)
            linked = self.root / (operation + "-linked.json")
            can_symlink_file = True
            try:
                linked.symlink_to(external)
            except (NotImplementedError, OSError):
                can_symlink_file = False
            try:
                if can_symlink_file:
                    self.cli(*arguments, BATCH, linked.name, expected=1)
            finally:
                if linked.is_symlink():
                    linked.unlink()
        head = self.head("candidates", "candidate-a")
        retained = head.parent.with_name("candidate-a-retained")
        head.parent.rename(retained)
        before = self.files(outside)
        can_symlink_dir = True
        try:
            head.parent.symlink_to(outside, target_is_directory=True)
        except (NotImplementedError, OSError):
            can_symlink_dir = False
        try:
            if can_symlink_dir:
                self.cli("creative", "review", BATCH, "candidate-a", expected=1)
                self.assertEqual(self.files(outside), before)
        finally:
            if head.parent.is_symlink():
                head.parent.unlink()
            retained.rename(head.parent)

        if not can_symlink_file and not can_symlink_dir:
            self.skipTest("Symlink creation unsupported on unprivileged host.")
            retained.rename(head.parent)

    def test_partial_records_and_initial_later_heads_require_exact_current_retries(self):
        self.fill_inspections(range(12))
        for phase in ("initial", "later"):
            with self.subTest(stream="observations", phase=phase):
                if phase == "later":
                    self.observations[self.identities[0]]["interpretation"] += " Later inspected interpretation."
                draft = {**self.observation_draft,
                         "observations": [self.observations[identity] for identity in self.identities]}
                self.write_json(self.observation_path, draft)
                original = self.observation_path.read_bytes()
                arguments = ("observations", "submit", BATCH, self.observation_path.relative_to(self.root))
                head = self.head("observations", self.identities[0])
                before = self.files(head.parent)
                self.interrupt_record_write(arguments)
                self.assertEqual(self.files(head.parent), before)
                self.interrupt_head_write(arguments, head)
                self.assert_pending_reads_are_blocked("observations")
                wrong = deepcopy(draft)
                wrong["observations"][0]["evidence"] += " Different interrupted request."
                self.write_json(self.observation_path, wrong)
                self.cli(*arguments, expected=1)
                self.observation_path.write_bytes(original)
                self.command(*arguments)
                committed = self.files(head.parent)
                self.command(*arguments)
                self.assertEqual(self.files(head.parent), committed)

        for phase in ("initial", "later"):
            with self.subTest(stream="candidates", phase=phase):
                if phase == "later":
                    self.candidates[0]["curation"]["hierarchy"] += " Later hierarchy interpretation."
                draft = {"schema_version": 2, "kind": "creative-candidates-draft", "batch": BATCH,
                         "candidates": self.candidates}
                self.write_json(self.candidate_path, draft)
                original = self.candidate_path.read_bytes()
                arguments = ("candidates", "submit", BATCH, self.candidate_path.name)
                head = self.head("candidates", "candidate-a")
                before = self.files(head.parent)
                self.interrupt_record_write(arguments)
                self.assertEqual(self.files(head.parent), before)
                self.interrupt_head_write(arguments, head)
                self.assert_pending_reads_are_blocked("candidates")
                wrong = deepcopy(draft)
                wrong["candidates"][0]["curation"]["idea"] += " Different interrupted request."
                self.write_json(self.candidate_path, wrong)
                self.cli(*arguments, expected=1)
                self.candidate_path.write_bytes(original)
                self.command(*arguments)
                committed = self.files(head.parent)
                self.command(*arguments)
                self.assertEqual(self.files(head.parent), committed)

        for phase, outcome in (("initial", "approve"), ("later", "reject")):
            with self.subTest(stream="decisions", phase=phase):
                view = self.review()
                arguments = ("creative", "decide", BATCH, "candidate-a", outcome,
                             "--expected-hash", view["review_hash"], "--reviewer", REVIEWER,
                             "--evidence", EVIDENCE + " Interrupted decision.")
                head = self.head("decisions", "candidate-a")
                before = self.files(head.parent)
                self.interrupt_record_write(arguments)
                self.assertEqual(self.files(head.parent), before)
                self.interrupt_head_write(arguments, head)
                self.assert_pending_reads_are_blocked("decisions")
                self.cli(*arguments[:-1], EVIDENCE + " Different pending decision.", expected=1)
                if phase == "initial":
                    photo = self.batch / self.photo_names[0]
                    original = photo.read_bytes()
                    try:
                        Image.new("RGB", (120, 160), "yellow").save(photo)
                        self.cli(*arguments, expected=1)
                    finally:
                        photo.write_bytes(original)
                self.command(*arguments)
                self.assertEqual(len(self.review()["history"]), 1 if phase == "initial" else 2)
                committed = self.files(head.parent)
                self.command(*arguments)
                self.assertEqual(self.files(head.parent), committed)
                self.assertEqual(self.readiness()["creative_ready"], outcome == "approve")


if __name__ == "__main__":
    unittest.main()
