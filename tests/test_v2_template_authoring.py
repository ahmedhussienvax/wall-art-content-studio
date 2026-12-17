"""Real saved-candidate/template authoring regressions; synthetic consent only."""
from copy import deepcopy
from pathlib import Path
import os
import sys
import tempfile
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import stage4_support
from framzia.v2.automation_server import apply_action
from framzia.v2.blockers import ConflictError, InvalidInputError
from framzia.v2.store import read_document, snapshot, verified_snapshot


class TemplateAuthoringTests(unittest.TestCase):
    def setUp(self):
        self.fixture = stage4_support.WallFixture()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.prepare_template(6)
        self.fixture.submit_template()
        self.fixture.prepare_candidate()
        self.root = self.fixture.root
        self.batch = self.fixture.batch.name
        self.template_id = self.fixture.template["template_id"]

    def authoring(self):
        return apply_action(self.root, {"action": "get-template-authoring", "batch": self.batch,
                                        "template_id": self.template_id})

    def preview(self, draft, **extra):
        return apply_action(self.root, {"action": "preview-provisional-template", "batch": self.batch,
            "candidate_id": self.fixture.candidates[0]["candidate_id"], "draft": draft, **extra})["preview"]

    def test_saved_context_and_render_bind_exact_sources_by_slot_not_array_order(self):
        context = self.authoring()
        self.assertEqual(context["draft"], self.fixture.template)
        self.assertEqual(context["candidates"][0]["candidate_id"], self.fixture.candidates[0]["candidate_id"])
        draft = deepcopy(context["draft"])
        draft["layout"]["slots"].reverse()
        preview = self.preview(draft, expected_candidate_version=context["candidates"][0]["candidate_version"],
                               expected_template_version=context["template_version"])
        expected = {a["slot_id"]: a["source_sha256"] for a in self.fixture.candidates[0]["proposal"]["assignments"]}
        self.assertEqual(preview["artwork_hashes"], expected)
        self.assertEqual(preview["selection_binding"]["source_sha256_by_slot"], expected)
        self.assertEqual(set(preview["detail_paths"]), set(expected))
        with Image.open(preview["detail_paths"]["slot-01"]) as detail:
            pixels = [color for _, color in detail.convert("RGB").getcolors(maxcolors=detail.width * detail.height)]
            self.assertTrue(any(r > 220 and b > 220 and g < 70 for r, g, b in pixels), "Selected asymmetric magenta source marker must render")
            self.assertTrue(any(g > 180 and r < 70 and b < 70 for r, g, b in pixels), "Selected asymmetric lime source marker must render")

    def test_selected_render_refuses_partial_or_stale_binding_without_placeholder_fallback(self):
        context = self.authoring()
        wrong_slots = deepcopy(context["draft"])
        wrong_slots["layout"]["slots"][0]["slot_id"] = "unassigned-slot"
        with self.assertRaisesRegex(ValueError, "bind every template slot"):
            self.preview(wrong_slots)
        for field in ("expected_candidate_version", "expected_template_version"):
            with self.subTest(field=field), self.assertRaises(ConflictError):
                self.preview(context["draft"], **{field: "0" * 64})
        with self.assertRaisesRegex(InvalidInputError, "explicitly select example_mode"):
            apply_action(self.root, {"action": "preview-provisional-template", "batch": self.batch, "draft": context["draft"]})

    def test_canonical_draft_save_reloads_preserved_geometry_and_refuses_stale_foreign_editors(self):
        context = self.authoring()
        apply_action(self.root, {"action": "acquire-draft-lease", "path": context["draft_path"],
            "session_id": "SYNTHETIC-EDITOR-A", "owner_name": "SYNTHETIC ONLY", "expected_fingerprint": context["revision"]})
        draft = deepcopy(context["draft"])
        draft["name"] = "SYNTHETIC ONLY edited saved geometry"
        draft["layout"]["minimum_gap_cm"] = 7
        request = {"action": "save-template-draft", "batch": self.batch, "template_id": self.template_id,
            "draft": draft, "expected_revision": context["revision"], "lease_token": "SYNTHETIC-EDITOR-A"}
        with self.assertRaises(ConflictError):
            apply_action(self.root, {**request, "lease_token": "SYNTHETIC-EDITOR-B"})
        saved = apply_action(self.root, request)
        self.assertEqual(self.authoring()["draft"], draft)
        self.assertEqual(read_document(self.root / "work/v2" / context["draft_path"]), draft)
        with self.assertRaises(ConflictError):
            apply_action(self.root, request)
        self.assertNotEqual(saved["revision"], context["revision"])
        submitted = apply_action(self.root, {"action": "submit-template-draft", "batch": self.batch,
            "template_id": self.template_id, "expected_revision": saved["revision"], "lease_token": "SYNTHETIC-EDITOR-A"})
        self.assertEqual(submitted["submission"]["new_approvals"], 0)
        self.assertNotEqual(submitted["submission"]["template_version"], context["template_version"])


class SnapshotBoundaryTests(unittest.TestCase):
    def test_linked_snapshot_is_refused_before_outside_content_is_read(self):
        with tempfile.TemporaryDirectory(prefix="framzia-snapshot-hardlink-") as tmp:
            root = Path(tmp) / "workspace"
            root.mkdir()
            reference = snapshot(root, b"SYNTHETIC ONLY snapshot")
            source = root / reference["snapshot"]
            outside = Path(tmp) / "outside-sentinel"
            outside.write_bytes(source.read_bytes())
            source.unlink()
            os.link(outside, source)
            with self.assertRaisesRegex(ValueError, "non-hardlinked"):
                verified_snapshot(root, reference)
            self.assertEqual(outside.read_bytes(), b"SYNTHETIC ONLY snapshot")


if __name__ == "__main__":
    unittest.main()
