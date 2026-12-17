"""Regression: an unused observation must not invalidate approved artwork sets."""

from copy import deepcopy
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image, ImageDraw, PngImagePlugin


REPO = Path(__file__).resolve().parents[1]
BATCH = "synthetic-dependencies"


class ProposalDependencyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="framzia-dependency-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        batch = self.root / "inbox" / BATCH
        batch.mkdir(parents=True)
        self.write_json(self.root / "workflow_config.json",
                        self.read_json(REPO / "workflow_config.json"))
        with (batch / "products.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["filename", "product_id", "name", "url", "sizes_cm"])
            for index, color in enumerate(("red", "green", "blue", "orange", "purple", "navy", "gold")):
                filename = f"fixture-{index}.png"
                Image.new("RGB", (120, 160), color).save(batch / filename)
                writer.writerow([filename, f"TEST-{index}", f"Synthetic artwork {index}",
                                 f"https://framzia.com/product/synthetic-dependency-{index}",
                                 "30x40;45x60"])
        self.cli("scan")
        self.batch_pointer = self.root / "work" / BATCH / "current.json"
        revision = self.read_json(self.batch_pointer)["revision"]
        self.revision = self.batch_pointer.parent / revision
        self.inventory = self.read_json(self.revision / "inventory.json")["artworks"]
        self.draft = {
            "visual_notes": {art["artwork_id"]: f"TEST ONLY: colored fixture {art['filename']}"
                             for art in self.inventory},
            "sets": [{"set_id": f"set-{index + 1:03}", "name": f"Synthetic set {index + 1}",
                      "visual_rationale": "Fixture only; no commercial curation or owner decision",
                      "room": "Synthetic test room", "spacing_cm": 5,
                      "pieces": [{"artwork_id": art["artwork_id"], "width_cm": 30, "height_cm": 40}
                                 for art in self.inventory[index * 3:index * 3 + 3]]}
                     for index in range(2)]}
        self.draft_path = self.revision / "proposals.draft.json"
        self.unused_id = self.inventory[-1]["artwork_id"]

    def read_json(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def write_json(self, path, document):
        path.parent.mkdir(parents=True, exist_ok=True)
        # Distinctive valid formatting exposes unwanted rewrites of legacy fixtures.
        path.write_text(json.dumps(document, indent=4, ensure_ascii=False) + "\n", encoding="utf-8")

    def cli(self, *arguments, expected=0):
        completed = subprocess.run(
            [sys.executable, str(REPO / "workflow.py"), "--root", str(self.root), *map(str, arguments)],
            capture_output=True, text=True, encoding="utf-8", timeout=30)
        output = completed.stdout + completed.stderr
        self.assertEqual(completed.returncode, expected, output)
        return output

    def submit(self, expected=0):
        self.write_json(self.draft_path, self.draft)
        return self.cli("submit", BATCH, self.draft_path, expected=expected)

    def set_folder(self, set_id):
        parent = self.revision / "sets" / set_id
        return parent / self.read_json(parent / "current.json")["proposal_hash"]

    def review(self, set_id, stage="set", language=None):
        arguments = ("--language", language) if language else ()
        return json.loads(self.cli("review", BATCH, set_id, stage, *arguments))

    def approve_fixture(self, set_id, stage="set", language=None):
        review = self.review(set_id, stage, language)
        arguments = ("--language", language) if language else ()
        self.cli("approve", BATCH, set_id, stage, *arguments,
                 "--expected-hash", review["content_hash"], "--reviewer", "TEST FIXTURE",
                 "--evidence", "SYNTHETIC TEST ONLY; not artwork review or commercial owner consent")

    def prepare_legacy_sets(self):
        """Build the pre-fix persisted format only inside this temporary test workspace."""
        for proposal in self.draft["sets"]:
            record = {**deepcopy(proposal), "batch_revision": self.revision.name,
                      "visual_notes": deepcopy(self.draft["visual_notes"])}
            # This is the historical file-format digest, independent of submit's implementation.
            encoded = json.dumps(record, sort_keys=True, ensure_ascii=False).encode("utf-8")
            proposal_hash = hashlib.sha256(encoded).hexdigest()
            parent = self.revision / "sets" / proposal["set_id"]
            folder = parent / proposal_hash
            self.write_json(folder / "proposal.json", record)
            board = Image.new("RGB", (360, 80), "white")
            ImageDraw.Draw(board).text((10, 20), "SYNTHETIC LEGACY REVIEW FIXTURE", fill="black")
            metadata = PngImagePlugin.PngInfo()
            metadata.add_text("fixture", "Historical test bytes; never a real artwork review")
            board.save(folder / "review-board.png", pnginfo=metadata)
            self.write_json(parent / "current.json", {"proposal_hash": proposal_hash})
        self.write_json(self.revision / "active_sets.json", [row["set_id"] for row in self.draft["sets"]])
        for proposal in self.draft["sets"]:
            self.approve_fixture(proposal["set_id"])

    def finish_bilingual_fixture(self, set_id):
        self.cli("render", BATCH, set_id)
        self.approve_fixture(set_id, "mockup")
        self.cli("brief", BATCH, set_id)
        folder = self.set_folder(set_id)
        proposal = self.read_json(folder / "proposal.json")
        selected = {piece["artwork_id"] for piece in proposal["pieces"]}
        links = "\n".join(f"- [{art['product']['name']}]({art['product']['url']})"
                          for art in self.inventory if art["artwork_id"] in selected)
        for language in ("ar", "en"):
            title = f"مجموعة تجريبية {set_id}" if language == "ar" else f"Synthetic dependency set {set_id}"
            slug = f"synthetic-dependency-{set_id}-{language}"
            destination = folder / "articles" / language
            self.write_json(destination / "metadata.json", {
                "language": language, "title": title, "seo_title": title,
                "meta_description": f"Synthetic test content for {set_id} in {language}; no real product claims.",
                "slug": slug, "canonical_url": f"https://framzia.com/{language}/journal/{slug}",
                "og_image_url": f"https://framzia.com/media/{slug}.jpg",
                "image_alt": "لوحات اختبار ملونة" if language == "ar" else "Synthetic colored test artworks",
                "intent": "Test approval dependencies only"})
            (destination / "article.md").write_text(
                f"# {title}\n\nSynthetic test fixture only.\n\n## Test products\n\n{links}\n", encoding="utf-8")
        for language in ("ar", "en"):
            self.approve_fixture(set_id, "article", language)
        self.cli("export", BATCH, set_id)

    def snapshot(self, folder):
        return {path.relative_to(folder): path.read_bytes() for path in folder.rglob("*") if path.is_file()}

    def assert_preserved(self, folder, expected):
        actual = self.snapshot(folder)
        self.assertEqual(set(actual), set(expected), f"History files changed in {folder}")
        for relative, original in expected.items():
            self.assertTrue(actual[relative] == original, f"Historical bytes changed: {folder / relative}")

    def assert_selected_notes(self, set_id):
        proposal = self.read_json(self.set_folder(set_id) / "proposal.json")
        selected = next(row["pieces"] for row in self.draft["sets"] if row["set_id"] == set_id)
        self.assertEqual(proposal["pieces"], selected)
        expected = {piece["artwork_id"]: self.draft["visual_notes"][piece["artwork_id"]]
                    for piece in selected}
        self.assertEqual(proposal["visual_notes"], expected)

    def test_unused_observation_edit_preserves_legacy_approvals_and_history(self):
        # 2026-09-28 regression: unused batch notes used to revoke every set's approvals.
        self.prepare_legacy_sets()
        stages = (("set", None), ("mockup", None), ("article", "ar"), ("article", "en"))
        prior_reviews = {}
        for proposal in self.draft["sets"]:
            set_id = proposal["set_id"]
            self.finish_bilingual_fixture(set_id)
            prior_reviews[set_id] = {(stage, language): self.review(set_id, stage, language)
                                     for stage, language in stages}
        history = self.snapshot(self.revision / "sets")
        pointers = {path: path.read_bytes() for path in (self.batch_pointer, self.revision / "active_sets.json")}
        self.draft["visual_notes"][self.unused_id] = "TEST ONLY: revised excluded artwork observation"

        self.submit()

        for set_id, reviews in prior_reviews.items():
            for (stage, language), prior in reviews.items():
                with self.subTest(set_id=set_id, stage=stage, language=language):
                    current = self.review(set_id, stage, language)
                    self.assertEqual(current["content_hash"], prior["content_hash"])
                    self.assertTrue(current["approved"], current)
        self.assert_preserved(self.revision / "sets", history)
        for path, original in pointers.items():
            self.assertEqual(path.read_bytes(), original, str(path))

    def test_selected_observation_edit_versions_only_affected_legacy_set(self):
        self.prepare_legacy_sets()
        affected, unaffected = "set-001", "set-002"
        old_folder = self.set_folder(affected)
        old_history = self.snapshot(old_folder)
        unaffected_parent = self.set_folder(unaffected).parent
        untouched = self.snapshot(unaffected_parent)
        selected_id = self.draft["sets"][0]["pieces"][0]["artwork_id"]
        self.draft["visual_notes"][selected_id] = "TEST ONLY: revised selected artwork observation"

        self.submit()

        self.assertNotEqual(self.set_folder(affected), old_folder)
        self.assert_selected_notes(affected)
        self.assertFalse(self.review(affected)["approved"])
        self.assertFalse(list(self.set_folder(affected).rglob("approval-*.json")))
        self.assertIn("approval is required", self.cli("render", BATCH, affected, expected=1))
        self.assertTrue(self.review(unaffected)["approved"])
        self.assert_preserved(old_folder, old_history)
        self.assert_preserved(unaffected_parent, untouched)

    def test_new_proposals_ignore_unselected_observations(self):
        self.submit()
        for proposal in self.draft["sets"]:
            self.assert_selected_notes(proposal["set_id"])
            self.approve_fixture(proposal["set_id"])
        history = self.snapshot(self.revision / "sets")
        self.draft["visual_notes"][self.unused_id] = "TEST ONLY: unrelated note after a new submission"

        self.submit()

        self.assert_preserved(self.revision / "sets", history)
        for proposal in self.draft["sets"]:
            self.assertTrue(self.review(proposal["set_id"])["approved"])

    def test_membership_and_dimensions_change_require_fresh_approval(self):
        self.prepare_legacy_sets()
        unaffected_parent = self.set_folder("set-002").parent
        untouched = self.snapshot(unaffected_parent)
        for change in ("membership", "dimensions"):
            with self.subTest(change=change):
                old_folder = self.set_folder("set-001")
                history = self.snapshot(old_folder)
                piece = self.draft["sets"][0]["pieces"][0]
                if change == "membership":
                    piece["artwork_id"] = self.unused_id
                else:
                    piece.update(width_cm=45, height_cm=60)

                self.submit()

                self.assertNotEqual(self.set_folder("set-001"), old_folder)
                self.assertFalse(self.review("set-001")["approved"])
                self.assert_selected_notes("set-001")
                self.assert_preserved(old_folder, history)
                self.assert_preserved(unaffected_parent, untouched)
                self.approve_fixture("set-001")

    def test_edited_legacy_payload_is_rejected_before_selected_note_comparison(self):
        self.prepare_legacy_sets()
        path = self.set_folder("set-001") / "proposal.json"
        tampered = self.read_json(path)
        tampered["visual_notes"][self.unused_id] = "TEST ONLY: tampered submitted historical record"
        self.write_json(path, tampered)
        history = self.snapshot(self.revision / "sets")

        output = self.submit(expected=1)

        self.assertIn("Submitted proposal was edited", output)
        self.assert_preserved(self.revision / "sets", history)

    def test_returning_to_prior_proposal_preserves_its_approved_historical_bytes(self):
        # 2026-09-29 regression: A -> B -> A regenerated A instead of reusing its history.
        self.submit()
        self.approve_fixture("set-001")
        original_folder = self.set_folder("set-001")
        proposal_path = original_folder / "proposal.json"
        self.write_json(proposal_path, self.read_json(proposal_path))
        original_review = self.review("set-001")
        original_history = self.snapshot(original_folder)
        selected_id = self.draft["sets"][0]["pieces"][0]["artwork_id"]
        original_note = self.draft["visual_notes"][selected_id]
        self.draft["visual_notes"][selected_id] = "TEST ONLY: changed note for intermediate version"
        self.submit()
        intermediate_folder = self.set_folder("set-001")
        self.assertNotEqual(intermediate_folder, original_folder)
        self.assertFalse(self.review("set-001")["approved"])
        intermediate_history = self.snapshot(intermediate_folder)

        self.draft["visual_notes"][selected_id] = original_note
        self.submit()

        self.assertEqual(self.set_folder("set-001"), original_folder)
        current_review = self.review("set-001")
        self.assertEqual(current_review["content_hash"], original_review["content_hash"])
        self.assertTrue(current_review["approved"])
        self.assert_preserved(original_folder, original_history)
        self.assert_preserved(intermediate_folder, intermediate_history)

    def test_return_to_damaged_prior_proposal_fails_without_repairing_history(self):
        self.submit()
        original_folder = self.set_folder("set-001")
        original_history = self.snapshot(original_folder)
        selected_id = self.draft["sets"][0]["pieces"][0]["artwork_id"]
        original_note = self.draft["visual_notes"][selected_id]
        for damage in ("changed_proposal", "missing_review_board"):
            with self.subTest(damage=damage):
                for relative, content in original_history.items():
                    (original_folder / relative).write_bytes(content)
                self.draft["visual_notes"][selected_id] = "TEST ONLY: intermediate version remains current"
                self.submit()
                if damage == "changed_proposal":
                    proposal = self.read_json(original_folder / "proposal.json")
                    proposal["name"] = "TEST ONLY: tampered archived proposal"
                    self.write_json(original_folder / "proposal.json", proposal)
                else:
                    (original_folder / "review-board.png").unlink()
                damaged_history = self.snapshot(self.revision / "sets")
                self.draft["visual_notes"][selected_id] = original_note

                output = self.submit(expected=1)

                self.assertRegex(output, r"(?i)(proposal|history|historical|board|version)")
                self.assert_preserved(self.revision / "sets", damaged_history)


if __name__ == "__main__":
    unittest.main()
