import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parents[1]


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="framzia-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.batch = self.root / "inbox" / "pilot"
        self.batch.mkdir(parents=True)
        configuration = json.loads((REPO / "workflow_config.json").read_text())
        configuration.pop("article_languages", None)
        configuration.update(article_language="English", target_market="Egypt")
        self.write_json(self.root / "workflow_config.json", configuration)
        for index, color in enumerate(("red", "green", "blue", "orange", "purple")):
            artwork = Image.new("RGB", (300, 400), color)
            ImageDraw.Draw(artwork).rectangle((0, 0, 35, 35), fill="black")
            artwork.save(self.batch / f"art-{index}.png")
        with (self.batch / "products.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["filename", "product_id", "name", "url", "sizes_cm"])
            for index in range(5):
                writer.writerow([f"art-{index}.png", f"SKU-{index}", f"Artwork {index}",
                                 f"https://framzia.com/product/art-{index}", "30x40"])
        self.cli("scan")
        self.revision = self.current_revision()
        inventory = self.read_json(self.revision / "inventory.json")["artworks"]
        self.draft = {"visual_notes": {art["artwork_id"]: "Synthetic test observation" for art in inventory},
                      "sets": [{"set_id": "set-001", "name": "Synthetic test set",
                                "visual_rationale": "Fixture only; no commercial curation",
                                "room": "Living room", "spacing_cm": 5,
                                "pieces": [{"artwork_id": art["artwork_id"], "width_cm": 30, "height_cm": 40}
                                           for art in inventory[:3]]}]}
        self.draft_path = self.revision / "proposals.draft.json"

    def write_json(self, path, document):
        path.write_text(json.dumps(document), encoding="utf-8")

    def read_json(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def cli(self, *arguments, expected=0):
        completed = subprocess.run([sys.executable, str(REPO / "workflow.py"), "--root", str(self.root),
                                    *map(str, arguments)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(completed.returncode, expected, completed.stdout + completed.stderr)
        return completed.stdout + completed.stderr

    def current_revision(self):
        revision = self.read_json(self.root / "work" / "pilot" / "current.json")["revision"]
        return self.root / "work" / "pilot" / revision

    def submit(self):
        self.write_json(self.draft_path, self.draft)
        self.cli("submit", "pilot", self.draft_path)

    def set_folder(self):
        parent = self.revision / "sets" / "set-001"
        return parent / self.read_json(parent / "current.json")["proposal_hash"]

    def approve(self, stage):
        review = self.read_review(stage)
        self.cli("approve", "pilot", "set-001", stage,
                 "--reviewer", "TEST FIXTURE", "--evidence", "Synthetic test approval",
                 "--expected-hash", review["content_hash"])

    def read_review(self, stage):
        return json.loads(self.cli("review", "pilot", "set-001", stage))

    def test_pipeline_enforces_gates_and_invalidates_edited_article(self):
        self.submit()
        self.assertIn("approval is required", self.cli("render", "pilot", "set-001", expected=1))
        self.approve("set")
        self.cli("render", "pilot", "set-001")
        self.assertIn("approval is required", self.cli("brief", "pilot", "set-001", expected=1))
        self.approve("mockup")
        self.cli("brief", "pilot", "set-001")
        folder = self.set_folder()
        article = folder / "article.md"
        article.write_text("# Synthetic article\nContent for gate testing only.", encoding="utf-8")
        self.approve("article")
        self.assertIn("COMPLETE", self.cli("status"))
        article.write_text("# Revised synthetic article", encoding="utf-8")
        self.assertIn("USER: review article", self.cli("status"))
        with Image.open(folder / "mockup.png") as mockup:
            self.assertEqual(mockup.size, (2400, 1400))

    def test_scan_preserves_drafts_and_source_change_starts_unapproved_revision(self):
        self.submit()
        self.approve("set")
        self.cli("scan")
        self.assertEqual(self.current_revision(), self.revision)
        self.assertEqual(self.read_json(self.draft_path), self.draft)
        Image.new("RGB", (300, 400), "yellow").save(self.batch / "art-0.png")
        self.assertIn("Batch changed", self.cli("render", "pilot", "set-001", expected=1))
        self.cli("scan")
        self.assertNotEqual(self.current_revision(), self.revision)
        self.assertTrue((self.set_folder() / "approval-set.json").exists())
        self.assertIn("open contact sheets", self.cli("status"))

    def test_changed_proposal_requires_new_approval(self):
        self.submit()
        self.approve("set")
        prior_folder = self.set_folder()
        self.draft["sets"][0]["pieces"].reverse()
        self.submit()
        self.assertNotEqual(self.set_folder(), prior_folder)
        self.assertIn("approval is required", self.cli("render", "pilot", "set-001", expected=1))

    def test_three_four_and_five_piece_layouts_keep_source_colors_and_fit(self):
        all_artworks = self.read_json(self.revision / "inventory.json")["artworks"]
        for count in (3, 4, 5):
            with self.subTest(count=count):
                self.draft["sets"][0]["pieces"] = [
                    {"artwork_id": art["artwork_id"], "width_cm": 30, "height_cm": 40}
                    for art in all_artworks[:count]]
                self.submit()
                self.approve("set")
                self.cli("render", "pilot", "set-001")
                with Image.open(self.set_folder() / "mockup.png") as mockup:
                    rendered_colors = set(mockup.get_flattened_data())
                for artwork in all_artworks[:count]:
                    with Image.open(self.batch / artwork["filename"]) as original:
                        self.assertIn(original.getpixel((150, 200)), rendered_colors)

    def test_missing_metadata_allows_proposals_but_blocks_approval(self):
        (self.batch / "products.csv").unlink()
        self.cli("scan")
        self.revision = self.current_revision()
        self.draft_path = self.revision / "proposals.draft.json"
        self.submit()
        output = self.cli("approve", "pilot", "set-001", "set",
                          "--reviewer", "TEST", "--evidence", "TEST",
                          "--expected-hash", self.read_review("set")["content_hash"], expected=1)
        self.assertIn("product_id", output)

    def test_invalid_selection_and_unseen_images_are_rejected(self):
        original = json.loads(json.dumps(self.draft))
        for failure in ("too_few", "duplicate", "missing_note", "negative_size", "outside_batch"):
            with self.subTest(failure=failure):
                self.draft = json.loads(json.dumps(original))
                pieces = self.draft["sets"][0]["pieces"]
                if failure == "too_few":
                    pieces.pop()
                elif failure == "duplicate":
                    pieces[1]["artwork_id"] = pieces[0]["artwork_id"]
                elif failure == "missing_note":
                    self.draft["visual_notes"][pieces[0]["artwork_id"]] = ""
                elif failure == "negative_size":
                    pieces[0]["width_cm"] = -1
                else:
                    pieces[0]["artwork_id"] = "../unknown"
                self.write_json(self.draft_path, self.draft)
                self.cli("submit", "pilot", self.draft_path, expected=1)

    def test_corrupt_file_reported_without_losing_usable_images(self):
        (self.batch / "broken.png").write_bytes(b"not an image")
        self.cli("scan")
        report = self.read_json(self.current_revision() / "inventory.json")
        self.assertEqual(len(report["artworks"]), 5)
        self.assertEqual(report["failures"][0]["filename"], "broken.png")

    def test_modified_mockup_cannot_be_approved(self):
        self.submit()
        self.approve("set")
        self.cli("render", "pilot", "set-001")
        content_hash = self.read_review("mockup")["content_hash"]
        (self.set_folder() / "mockup.png").write_bytes(b"changed")
        output = self.cli("approve", "pilot", "set-001", "mockup",
                          "--reviewer", "TEST", "--evidence", "TEST",
                          "--expected-hash", content_hash, expected=1)
        self.assertIn("Mockup was edited", output)



    def test_watcher_prepares_a_new_batch_without_agent_launch(self):
        watcher = subprocess.Popen(
            [sys.executable, str(REPO / "workflow.py"), "--root", str(self.root), "watch"],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            incoming = self.root / "inbox" / "new-batch"
            incoming.mkdir()
            Image.new("RGB", (80, 120), "navy").save(incoming / "incoming.png")
            pointer = self.root / "work" / "new-batch" / "current.json"
            deadline = time.monotonic() + 18
            while not pointer.exists() and time.monotonic() < deadline:
                if watcher.poll() is not None:
                    self.fail(watcher.stderr.read().decode("utf-8"))
                time.sleep(0.2)
            self.assertTrue(pointer.exists(), "Watcher did not prepare the incoming batch")
            revision = self.read_json(pointer)["revision"]
            prepared = pointer.parent / revision
            self.assertTrue((prepared / "contact-01.jpg").exists())
            self.assertEqual(self.read_json(prepared / "proposals.draft.json")["sets"], [])
        finally:
            watcher.terminate()
            watcher.communicate(timeout=5)


if __name__ == "__main__":
    unittest.main()
