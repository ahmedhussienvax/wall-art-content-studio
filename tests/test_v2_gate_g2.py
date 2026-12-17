"""Tests for Gate G2: Missing App Workflows & Integration (N05, N06, N07, M01-M08)."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from framzia.v2.automation_server import LocalReviewServer, apply_action
from framzia.v2.blockers import InvalidInputError, WorkflowError
from framzia.v2.wall_templates import provisional_render, template_matrix


class GateG2Tests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name).resolve()
        self.batch = "Batch_001"
        self._seed_workspace()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _seed_workspace(self):
        inbox = self.root / "inbox" / self.batch
        inbox.mkdir(parents=True, exist_ok=True)
        # Create minimal valid JPEG artwork
        from PIL import Image
        img = Image.new("RGB", (200, 200), (120, 150, 180))
        img.save(inbox / "art_01.jpg", format="JPEG")
        img.save(inbox / "art_02.jpg", format="JPEG")

        placeholder = self.root / "inbox" / "placeholder.png"
        placeholder.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1440, 1080), (245, 242, 235)).save(placeholder, format="PNG")

        from framzia.v2.registry import prepare
        prepare(self.root, self.batch)

    def test_n05_save_and_get_article_draft(self):
        """N05: Operator can save and retrieve bilingual article draft content."""
        candidate_id = "cand_01"
        template_id = "tmpl_01"

        # Save Arabic draft
        ar_payload = {
            "action": "save-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "ar",
            "expected_revision": "0" * 64,
            "article": "# معرض الجدار الأنيق\n\nنص تحليلي باللغة العربية مع تفاصيل المنتجات.",
            "metadata": {
                "title": "معرض الجدار الفني الأنيق",
                "slug": "elegant-gallery-ar",
                "meta_description": "مجموعة فنية جدارية مختارة بعناية للمنازل العصرية.",
                "canonical_url": "https://framzia.com/articles/elegant-gallery-ar"
            }
        }
        res_ar = apply_action(self.root, ar_payload)
        self.assertTrue(res_ar.get("ok"))

        # Retrieve Arabic draft
        get_ar = apply_action(self.root, {
            "action": "get-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "ar"
        })
        self.assertTrue(get_ar.get("ok"))
        self.assertIn("معرض الجدار", get_ar["draft"]["article"])
        self.assertEqual(get_ar["draft"]["metadata"]["slug"], "elegant-gallery-ar")

        # Save English draft independently
        en_payload = {
            "action": "save-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "en",
            "expected_revision": "0" * 64,
            "article": "# Elegant Wall Gallery\n\nCurated styling guide with product coverage.",
            "metadata": {
                "title": "Elegant Wall Gallery",
                "slug": "elegant-gallery-en",
                "meta_description": "Curated modern art collection for inspired living spaces.",
                "canonical_url": "https://framzia.com/articles/elegant-gallery-en"
            }
        }
        res_en = apply_action(self.root, en_payload)
        self.assertTrue(res_en.get("ok"))

        # Retrieve English draft
        get_en = apply_action(self.root, {
            "action": "get-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "en"
        })
        self.assertTrue(get_en.get("ok"))
        self.assertIn("Curated styling guide", get_en["draft"]["article"])

        # Check Arabic was not overwritten by English
        get_ar_again = apply_action(self.root, {
            "action": "get-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "ar"
        })
        self.assertIn("معرض الجدار", get_ar_again["draft"]["article"])

    def test_n05_save_product_facts_and_source_mapping(self):
        """N05: Operator can save product facts draft and source mapping draft."""
        photo_identity = "a" * 64
        facts_get = apply_action(self.root, {
            "action": "get-product-facts",
            "batch": self.batch,
            "identity": photo_identity,
        })
        facts_payload = {
            "action": "save-product-facts",
            "batch": self.batch,
            "identity": photo_identity,
            "expected_revision": facts_get["revision"],
            "facts": {
                "product_id": "art_01",
                "name": "SYNTHETIC ONLY Serene Horizon Print",
                "optional_facts": {"materials": "SYNTHETIC ONLY archival pigment print"},
                "supported_print_sizes_cm": [{"width_cm": 50, "height_cm": 70}],
                "url": "https://framzia.com/products/serene-horizon",
                "evidence": {"materials": {"text": "SYNTHETIC ONLY catalog fixture.", "observed_at": "2026-10-26"}}
            }
        }
        res_facts = apply_action(self.root, facts_payload)
        self.assertTrue(res_facts.get("ok"))

        # Check disk persistence
        from framzia.v2.facts import fact_folder
        from framzia.v2.store import output_path
        folder = fact_folder(self.batch, photo_identity)
        saved_file = output_path(self.root, folder / "facts-draft.json")
        self.assertTrue(saved_file.is_file())
        saved_data = json.loads(saved_file.read_text(encoding="utf-8"))
        self.assertEqual(saved_data["name"], "SYNTHETIC ONLY Serene Horizon Print")
        canonical = output_path(self.root, Path(self.batch) / 'product-facts.draft.json')
        canonical_record = next(row for row in json.loads(canonical.read_text(encoding='utf-8'))['products']
                                if row['source_sha256'] == photo_identity)
        self.assertEqual(canonical_record, saved_data)
        self.assertEqual(canonical_record['supported_print_sizes_cm'], [{'width_cm': 50, 'height_cm': 70}])

        # Save source draft
        source_payload = {
            "action": "save-source-draft",
            "batch": self.batch,
            "expected_revision": "0" * 64,
            "mappings": [
                {
                    "source": "inbox/Batch_001/art_01.jpg",
                    "master": "clean_masters/art_01_master.png",
                    "evidence": "Color matched within Delta E 1.2, borders intact."
                }
            ]
        }
        res_source = apply_action(self.root, source_payload)
        self.assertTrue(res_source.get("ok"))
        src_file = output_path(self.root, Path(self.batch) / "sources-draft.json")
        self.assertTrue(src_file.is_file())

    def test_n06_provisional_render_and_serving(self):
        """N06: Provisional render generates inspectable full and detail artifacts and serves them."""
        from framzia.v2.wall_templates import example_layout
        layout = example_layout(6)
        scale = min(1280 / layout["wall"]["width_cm"], 860 / layout["wall"]["height_cm"])
        wall_width, wall_height = layout["wall"]["width_cm"] * scale, layout["wall"]["height_cm"] * scale
        left, top = (1440 - wall_width) / 2, 100 + (860 - wall_height) / 2
        quad = [
            [left, top],
            [left + wall_width, top],
            [left + wall_width, top + wall_height],
            [left, top + wall_height]
        ]
        draft = {
            "schema_version": 2,
            "kind": "wall-template",
            "template_id": "test-tmpl-6",
            "name": "Test 6-Piece Template",
            "layout": layout,
            "background": {
                "path": "inbox/placeholder.png",
                "origin": "Synthetic authoring test.",
                "rights": "Generated locally.",
                "evidence": "SYNTHETIC PROVISIONAL TEST."
            },
            "projection": {
                "kind": "front-facing",
                "quad": quad
            },
            "finish": {
                "frame_color": "#222222",
                "mat_color": "#f8f6f0",
                "shadow": {"offset_x_px": 4, "offset_y_px": 5, "blur_px": 3, "opacity": 0.2}
            },
            "output": {"width_px": 1440, "height_px": 1080, "detail_px": 800}
        }

        # Apply action
        action_res = apply_action(self.root, {
            "action": "preview-provisional-template",
            "example_mode": True,
            "draft": draft
        })
        self.assertTrue(action_res.get("ok"))
        preview = action_res["preview"]
        self.assertEqual(preview["template_id"], "test-tmpl-6")
        self.assertEqual(preview["detail_count"], 6)
        self.assertTrue(preview["full_url"].startswith("/provisional/"))

        # Verify artifacts exist on disk
        full_path = Path(preview["full_path"])
        self.assertTrue(full_path.is_file())
        self.assertGreater(full_path.stat().st_size, 1000)

        # Test serving via LocalReviewServer
        import threading
        import urllib.request
        server = LocalReviewServer(self.root, 0)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        try:
            url = f"{server.origin}{preview['full_url']}"
            req = urllib.request.Request(url, headers={"Host": f"127.0.0.1:{server.server_port}"})
            with urllib.request.urlopen(req) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("Content-Type"), "image/png")
                data = resp.read()
                self.assertEqual(len(data), full_path.stat().st_size)
        finally:
            server.shutdown()
            server.server_close()

    def test_n06_provisional_render_rejects_invalid_geometry(self):
        """N06: Provisional render rejects invalid drafts (e.g. overlapping slots) with 400 error."""
        invalid_draft = {
            "schema_version": 2,
            "kind": "wall-template",
            "template_id": "invalid-overlap-tmpl",
            "name": "Invalid Overlap Template",
            "layout": {
                "wall": {"width_cm": 200, "height_cm": 200},
                "slots": [
                    {"id": "slot-1", "width_cm": 100, "height_cm": 100, "outer_left_cm": 10, "outer_top_cm": 10, "frame_width_cm": 2, "mat_width_cm": 2},
                    {"id": "slot-2", "width_cm": 100, "height_cm": 100, "outer_left_cm": 20, "outer_top_cm": 20, "frame_width_cm": 2, "mat_width_cm": 2}
                ]
            },
            "background": {"path": "inbox/placeholder.png", "origin": "", "rights": "", "evidence": ""},
            "projection": {"kind": "front-facing", "quad": [[0, 0], [1000, 0], [1000, 1000], [0, 1000]]},
            "finish": {"frame_color": "#000", "mat_color": "#fff", "shadow": {"offset_x_px": 0, "offset_y_px": 0, "blur_px": 0, "opacity": 0}},
            "output": {"width_px": 1000, "height_px": 1000, "detail_px": 500}
        }
        with self.assertRaises(ValueError) as ctx:
            provisional_render(self.root, invalid_draft)
        self.assertIn("invalid template draft", str(ctx.exception).lower())

    def test_n06_template_matrix_counts_6_to_12(self):
        """N06: Template matrix covers counts 6 to 12 with mixed front-facing and perspective."""
        results = template_matrix(self.root, self.batch)
        self.assertEqual(len(results), 7) # 6, 7, 8, 9, 10, 11, 12
        projections = set()
        for count, info in results.items():
            self.assertEqual(info["slots"], count)
            self.assertTrue(info["valid"], f"Template count {count} is invalid: {info['issues']}")
            projections.add(info["projection"])
        self.assertIn("front-facing", projections)
        self.assertIn("perspective", projections)

    def test_n07_automation_overview_contract(self):
        """N07: Automation overview returns bounded summary without full status fetch."""
        from framzia.v2.automation_server import automation_overview
        overview = automation_overview(self.root, self.batch)
        self.assertEqual(overview["schema_version"], 2)
        self.assertEqual(overview["kind"], "automation-overview")
        self.assertEqual(overview["batch"], self.batch)
        self.assertIn("batches", overview)
        self.assertIn("job_counts", overview)
        self.assertIn("runtime", overview)
        self.assertFalse(overview["production_ready"])


if __name__ == "__main__":
    unittest.main()
