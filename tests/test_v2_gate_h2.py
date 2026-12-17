"""Unit tests for Gate H2 corrections (D04, D07, M06).

Audience: Verification of canonical product facts editing/locking/submission,
provisional template rendering without silent substitutions, inspectable
6-12 template matrix, and bilingual article draft + full SEO metadata.
"""
from copy import deepcopy
import csv
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from framzia.storage import digest_bytes, digest_json
from framzia.v2.automation_server import LocalReviewServer, apply_action, get_article_draft_state
from framzia.v2.blockers import ConflictError, InvalidInputError, MutationLockedError
from framzia.v2.draft_leases import acquire_draft_lease, release_draft_lease
from framzia.v2.facts import fact_folder, prepare_facts, submit_facts
from framzia.v2.registry import prepare
from framzia.v2.safe_io import atomic_write_text
from framzia.v2.sources import sources
from framzia.v2.store import output_path, read_document, update_document
from framzia.v2.wall_geometry import validate_template_draft
from framzia.v2.wall_templates import example_layout, prepare_template, provisional_render, template_matrix


class V2GateH2Tests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="framzia-h2-test-")
        self.root = Path(self.temp_dir.name).resolve()
        (self.root / "work" / "v2" / "Batch_001").mkdir(parents=True)
        (self.root / "work" / "v2" / "leases").mkdir(parents=True)
        (self.root / "automation").mkdir(parents=True)
        (self.root / ".tmp" / "provisional").mkdir(parents=True)
        self.batch = "Batch_001"

    def tearDown(self):
        self.temp_dir.cleanup()

    # =========================================================================
    # D04: Canonical Product Facts Load, Save, Lock, Sidecars, and Submission
    # =========================================================================

    def test_d04_get_product_facts_creates_or_loads_canonical_draft(self):
        """D04: get-product-facts returns draft revision and products from Batch_001/product-facts.draft.json."""
        res = apply_action(self.root, {
            "action": "get-product-facts",
            "batch": self.batch,
        })
        self.assertTrue(res["ok"])
        self.assertEqual(res["batch"], self.batch)
        self.assertIn("revision", res)
        self.assertIsInstance(res["products_count"], int)

    def test_d04_save_product_facts_updates_canonical_and_sidecar(self):
        """D04: save-product-facts updates canonical product-facts.draft.json and sidecar facts-draft.json."""
        sha = "a" * 64
        facts_payload = {
            "product_id": "art-print-001",
            "name": "Botanical Study No. 1",
            "url": "https://framzia.com/products/botanical-1",
            "supported_print_sizes_cm": [[30, 40], [50, 70]],
            "physical_variants": [],
            "optional_facts": {"artist": "Elena Rostova", "year": "2024"},
            "evidence": {"identity": {"text": "SYNTHETIC ONLY p. 12", "observed_at": "2026-10-25"}},
        }

        initial_facts = apply_action(self.root, {
            "action": "get-product-facts",
            "batch": self.batch,
            "identity": sha,
        })
        init_rev = initial_facts["revision"]

        save_res = apply_action(self.root, {
            "action": "save-product-facts",
            "batch": self.batch,
            "identity": sha,
            "facts": facts_payload,
            "expected_revision": init_rev,
        })
        self.assertTrue(save_res["ok"])
        self.assertTrue(save_res["saved"])
        new_rev = save_res["revision"]

        # Reread canonical draft from disk
        canon_path = output_path(self.root, Path(self.batch) / "product-facts.draft.json")
        self.assertTrue(canon_path.is_file())
        canon_doc = read_document(canon_path)
        self.assertEqual(canon_doc["kind"], "product-facts-draft")
        matching = [p for p in canon_doc["products"] if p["source_sha256"] == sha]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0]["name"], "Botanical Study No. 1")
        self.assertEqual(matching[0]["supported_print_sizes_cm"], [
            {"width_cm": 30.0, "height_cm": 40.0},
            {"width_cm": 50.0, "height_cm": 70.0}
        ])

        # Verify sidecar proposal was also recorded safely
        sidecar_path = output_path(self.root, fact_folder(self.batch, sha) / "facts-draft.json")
        self.assertTrue(sidecar_path.is_file())
        sidecar_doc = read_document(sidecar_path)
        self.assertEqual(sidecar_doc["source_sha256"], sha)
        self.assertEqual(sidecar_doc["product_id"], "art-print-001")

        # Now test get-product-facts loads both the record and sidecar
        get_res = apply_action(self.root, {
            "action": "get-product-facts",
            "batch": self.batch,
            "identity": sha,
        })
        self.assertEqual(get_res["facts"]["name"], "Botanical Study No. 1")
        self.assertIsNotNone(get_res["unsubmitted_proposal"])
        self.assertEqual(get_res["revision"], new_rev)

    def test_d04_save_product_facts_stale_revision_conflict(self):
        """D04: save-product-facts with stale expected_revision raises ConflictError."""
        sha = "b" * 64
        init_facts = apply_action(self.root, {
            "action": "get-product-facts",
            "batch": self.batch,
            "identity": sha,
        })
        init_rev = init_facts["revision"]

        # Initial save
        save1 = apply_action(self.root, {
            "action": "save-product-facts",
            "batch": self.batch,
            "identity": sha,
            "facts": {"name": "First Name"},
            "expected_revision": init_rev,
        })
        rev1 = save1["revision"]

        # Concurrent update advances revision
        save2 = apply_action(self.root, {
            "action": "save-product-facts",
            "batch": self.batch,
            "identity": sha,
            "facts": {"name": "Second Name"},
            "expected_revision": rev1,
        })
        rev2 = save2["revision"]
        self.assertNotEqual(rev1, rev2)

        # Stale update with rev1 must fail
        with self.assertRaises(ConflictError) as ctx:
            apply_action(self.root, {
                "action": "save-product-facts",
                "batch": self.batch,
                "identity": sha,
                "facts": {"name": "Stale Attempt"},
                "expected_revision": rev1,
            })
        self.assertEqual(ctx.exception.diagnostic_code, "STALE_REVISION")

    def test_d04_save_product_facts_lease_locking(self):
        """D04: save-product-facts refuses save if active lease is held by another session."""
        rel_path = f"{self.batch}/product-facts.draft.json"
        lease = acquire_draft_lease(self.root, rel_path, "session-owner", "Alice", timeout_seconds=300)
        self.assertEqual(lease["session_id"], "session-owner")

        init_facts = apply_action(self.root, {
            "action": "get-product-facts",
            "batch": self.batch,
            "identity": "c" * 64,
        })
        init_rev = init_facts["revision"]

        # Bob attempts to save with different lease token -> MutationLockedError
        with self.assertRaises(MutationLockedError):
            apply_action(self.root, {
                "action": "save-product-facts",
                "batch": self.batch,
                "identity": "c" * 64,
                "facts": {"name": "Bob edit"},
                "expected_revision": init_rev,
                "lease_token": "session-bob",
            })

        # Alice saves with matching lease token -> Success
        res = apply_action(self.root, {
            "action": "save-product-facts",
            "batch": self.batch,
            "identity": "c" * 64,
            "facts": {"name": "Alice edit"},
            "expected_revision": init_rev,
            "lease_token": "session-owner",
        })
        self.assertTrue(res["ok"])

    def test_d04_submit_product_facts_publishes_immutable_version(self):
        """D04: submit-product-facts publishes immutable record to history and updates product-facts.json."""
        # Create minimal valid batch with an image and catalog
        inbox_batch = self.root / "inbox" / self.batch
        inbox_batch.mkdir(parents=True, exist_ok=True)
        img_path = inbox_batch / "photo-0.png"
        Image.new("RGB", (100, 100), "blue").save(img_path)
        sha = digest_bytes(img_path.read_bytes())

        masters_dir = self.root / "masters"
        masters_dir.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (100, 100), "gold").save(masters_dir / "photo-0.png")

        with (inbox_batch / "products.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["filename", "product_id", "name", "url", "sizes_cm"])
            writer.writerow(["photo-0.png", "PROD-001", "Fine Art Print", "https://framzia.com/products/001", "40x50"])

        prepare(self.root, self.batch)
        sources(self.root, self.batch, "masters")
        prepare_facts(self.root, self.batch)

        # Update facts via canonical API
        facts_get = apply_action(self.root, {
            "action": "get-product-facts",
            "batch": self.batch,
            "identity": sha,
        })
        apply_action(self.root, {
            "action": "save-product-facts",
            "batch": self.batch,
            "identity": sha,
            "expected_revision": facts_get["revision"],
            "facts": {
                "product_id": "PROD-001",
                "name": "Fine Art Print",
                "url": "https://framzia.com/products/001",
                "supported_print_sizes_cm": [[40, 50]],
                "evidence": {
                    "identity": {"text": "SYNTHETIC TEST ONLY", "observed_at": "2026-10-25"},
                    "destination": {"text": "SYNTHETIC TEST ONLY", "observed_at": "2026-10-25"},
                    "print_sizes": {"text": "SYNTHETIC TEST ONLY", "observed_at": "2026-10-25"},
                    "physical": {"text": "SYNTHETIC TEST ONLY", "observed_at": "2026-10-25"},
                },
            },
        })

        sub_res = apply_action(self.root, {
            "action": "submit-product-facts",
            "batch": self.batch,
        })
        self.assertTrue(sub_res["ok"])
        self.assertTrue(sub_res["submitted"])
        submission = sub_res["submission"]
        self.assertEqual(submission["kind"], "product-facts-submission")
        self.assertGreater(len(submission["products"]), 0)
        self.assertIn("candidate_version", submission["products"][0])
        self.assertIn("record_path", submission["products"][0])

        # Check published immutable version record on disk
        record_file = self.root / submission["products"][0]["record_path"]
        self.assertTrue(record_file.is_file())
        record_doc = read_document(record_file)
        self.assertEqual(record_doc["facts"]["name"], "Fine Art Print")
        self.assertEqual(record_doc["facts"]["product_id"], "PROD-001")

        # Check current pointer
        current_file = output_path(self.root, fact_folder(self.batch, sha) / "current.json")
        self.assertTrue(current_file.is_file())
        self.assertEqual(read_document(current_file)["version"], submission["products"][0]["candidate_version"])

    # =========================================================================
    # D07: Provisional Templates, Strict Layouts, and Matrix Rendering
    # =========================================================================

    def test_d07_preview_provisional_template_rejects_missing_schema_or_slots(self):
        """D07: preview-provisional-template refuses drafts missing schema_version or slots without silent substitution."""
        # Missing schema_version in layout
        with self.assertRaises(InvalidInputError) as ctx:
            apply_action(self.root, {
                "action": "preview-provisional-template",
                "draft": {
                    "template_id": "tpl-bad",
                    "layout": {"slots": []},
                },
            })
        self.assertIn("Silent substitution is prohibited", str(ctx.exception))

        # Missing slots in layout
        with self.assertRaises(InvalidInputError) as ctx:
            apply_action(self.root, {
                "action": "preview-provisional-template",
                "draft": {
                    "template_id": "tpl-bad",
                    "layout": {"schema_version": 2},
                },
            })
        self.assertIn("Silent substitution is prohibited", str(ctx.exception))

    def test_d07_provisional_render_rejects_missing_background_path(self):
        """D07: provisional_render refuses when specified background path does not exist (no hidden neutral fallback)."""
        layout = example_layout(6)
        scale = min(1280 / layout["wall"]["width_cm"], 860 / layout["wall"]["height_cm"])
        wall_width, wall_height = layout["wall"]["width_cm"] * scale, layout["wall"]["height_cm"] * scale
        left, top = (1440 - wall_width) / 2, 100 + (860 - wall_height) / 2
        quad = [[left, top], [left + wall_width, top], [left + wall_width, top + wall_height], [left, top + wall_height]]

        draft = {
            "schema_version": 2,
            "kind": "wall-template",
            "template_id": "tpl-missing-bg",
            "name": "Template with missing background",
            "layout": layout,
            "background": {
                "path": "nonexistent/room.png",
                "origin": "test",
                "rights": "test",
                "evidence": "SYNTHETIC ONLY",
            },
            "projection": {"kind": "front-facing", "quad": quad},
            "finish": {
                "frame_color": "#302d29", "mat_color": "#f4f0e6",
                "shadow": {"offset_x_px": 5, "offset_y_px": 6, "blur_px": 4, "opacity": 0.22}
            },
            "output": {"width_px": 1440, "height_px": 1080, "detail_px": 1000}
        }
        with self.assertRaises(ValueError) as ctx:
            provisional_render(self.root, draft)
        self.assertIn("Hidden substitution is prohibited", str(ctx.exception))
        self.assertIn("Selected background image", str(ctx.exception))

    def test_d07_provisional_render_writes_distinct_version_bound_files(self):
        """D07: provisional_render writes distinct version-bound PNG files into .tmp/provisional/."""
        layout = example_layout(6)
        scale = min(1280 / layout["wall"]["width_cm"], 860 / layout["wall"]["height_cm"])
        wall_width, wall_height = layout["wall"]["width_cm"] * scale, layout["wall"]["height_cm"] * scale
        left, top = (1440 - wall_width) / 2, 100 + (860 - wall_height) / 2
        quad = [[left, top], [left + wall_width, top], [left + wall_width, top + wall_height], [left, top + wall_height]]

        draft = {
            "schema_version": 2,
            "kind": "wall-template",
            "template_id": "tpl-prov-test",
            "name": "Test template",
            "layout": layout,
            "background": {
                "type": "neutral",
                "origin": "test",
                "rights": "test",
                "evidence": "SYNTHETIC ONLY",
            },
            "projection": {"kind": "front-facing", "quad": quad},
            "finish": {
                "frame_color": "#302d29", "mat_color": "#f4f0e6",
                "shadow": {"offset_x_px": 5, "offset_y_px": 6, "blur_px": 4, "opacity": 0.22}
            },
            "output": {"width_px": 1440, "height_px": 1080, "detail_px": 1000}
        }
        res = provisional_render(self.root, draft, example_mode=True)
        self.assertTrue(res["ok"])
        self.assertEqual(res["template_id"], "tpl-prov-test")
        self.assertGreater(res["rendered_full_bytes"], 0)
        self.assertEqual(res["detail_count"], 6)

        # Verify full PNG exists and is valid
        full_path = Path(res["full_path"])
        self.assertTrue(full_path.is_file())
        img = Image.open(full_path)
        img.verify()

        # Verify filename has template_id and _provisional_full.png
        self.assertIn("tpl-prov-test", full_path.name)
        self.assertIn("_provisional_full.png", full_path.name)

        # Verify detail PNGs exist and are valid
        for slot_id, det_path_str in res["detail_paths"].items():
            det_path = Path(det_path_str)
            self.assertTrue(det_path.is_file())
            d_img = Image.open(det_path)
            d_img.verify()
            self.assertIn(f"_detail_{slot_id}.png", det_path.name)

    def test_d07_template_matrix_renders_inspectable_6_to_12_matrix(self):
        """D07: template_matrix renders all counts 6-12 with mixed front-facing and perspective projections."""
        results = template_matrix(self.root, batch=self.batch, render=True)
        self.assertEqual(len(results), 7)
        for count in range(6, 13):
            self.assertIn(count, results)
            item = results[count]
            self.assertEqual(item["slots"], count)
            self.assertTrue(item["valid"])
            # Odd counts are perspective, even counts are front-facing
            expected_proj = "perspective" if count % 2 == 1 else "front-facing"
            self.assertEqual(item["projection"], expected_proj)

            # Verify render was generated
            self.assertIsNotNone(item["render"])
            self.assertTrue(item["render"]["ok"])
            full_file = Path(item["render"]["full_path"])
            self.assertTrue(full_file.is_file())
            self.assertGreater(full_file.stat().st_size, 1000)

    # =========================================================================
    # M06: Bilingual Article Editor, Full SEO Metadata, and Separate Approvals
    # =========================================================================

    def test_m06_save_article_draft_preserves_full_seo_metadata(self):
        """M06: Full SEO metadata fields are preserved without destructive omission."""
        candidate_id = "cand_m06"
        template_id = "tmpl_m06"
        seo_meta = {
            "seo_title": "Modern Abstract Gallery Wall Guide",
            "og_image_url": "https://framzia.com/images/og-abstract.jpg",
            "image_alt": "Six-piece coordinated abstract art prints on gallery wall",
            "intent": "styling_guide",
            "author": "Antigravity Curatorial Studio",
            "robots": "index,follow",
            "keywords": ["gallery wall", "abstract art", "modern prints"],
            "canonical_url": "https://framzia.com/gallery-walls/modern-abstract",
        }
        article_text = "# Modern Abstract Gallery Wall\n\nCurated for balance and visual contrast."

        save_res = apply_action(self.root, {
            "action": "save-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "en",
            "expected_revision": "0" * 64,
            "article": article_text,
            "metadata": seo_meta,
        })
        self.assertTrue(save_res["ok"])
        rev = save_res["revision"]

        # Reload via get-article-draft
        get_res = apply_action(self.root, {
            "action": "get-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "en",
        })
        self.assertTrue(get_res["ok"])
        self.assertEqual(get_res["revision"], rev)
        self.assertEqual(get_res["draft"]["article"], article_text)
        loaded_meta = get_res["draft"]["metadata"]
        for k, v in seo_meta.items():
            self.assertEqual(loaded_meta.get(k), v, f"Metadata field '{k}' must match")

    def test_m06_independent_arabic_and_english_edits(self):
        """M06: Arabic and English article drafts are edited independently without mutative cross-leak."""
        candidate_id = "cand_bilingual"
        template_id = "tmpl_bilingual"

        # Save Arabic draft
        ar_text = "# جدارية الفن التجريدي المعاصر\n\nتنسيق متناسق بست قطع فنية."
        ar_meta = {"seo_title": "دليل جداريات الفن التجريدي", "language": "ar"}
        ar_res = apply_action(self.root, {
            "action": "save-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "ar",
            "expected_revision": "0" * 64,
            "article": ar_text,
            "metadata": ar_meta,
        })
        ar_rev = ar_res["revision"]

        # Save English draft
        en_text = "# Contemporary Abstract Gallery Wall\n\nA six-piece harmonious arrangement."
        en_meta = {"seo_title": "Abstract Gallery Wall Guide", "language": "en"}
        en_res = apply_action(self.root, {
            "action": "save-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "en",
            "expected_revision": "0" * 64,
            "article": en_text,
            "metadata": en_meta,
        })
        en_rev = en_res["revision"]

        # Verify Arabic is unmodified
        get_ar = apply_action(self.root, {
            "action": "get-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "ar",
        })
        self.assertEqual(get_ar["revision"], ar_rev)
        self.assertEqual(get_ar["draft"]["article"], ar_text)
        self.assertEqual(get_ar["draft"]["metadata"]["seo_title"], "دليل جداريات الفن التجريدي")

        # Verify English is unmodified
        get_en = apply_action(self.root, {
            "action": "get-article-draft",
            "batch": self.batch,
            "candidate_id": candidate_id,
            "template_id": template_id,
            "language": "en",
        })
        self.assertEqual(get_en["revision"], en_rev)
        self.assertEqual(get_en["draft"]["article"], en_text)
        self.assertEqual(get_en["draft"]["metadata"]["seo_title"], "Abstract Gallery Wall Guide")

    # =========================================================================
    # E05: Canonical Source Mapping Lifecycle (Draft, Lease, Submit, Invariants)
    # =========================================================================

    def test_e05_source_mapping_draft_and_submit_lifecycle(self):
        """E05: Source mapping drafts follow canonical identity, lease authority, and submission invariants."""
        # Setup inbox photo and batch preparation
        inbox_batch = self.root / "inbox" / self.batch
        inbox_batch.mkdir(parents=True, exist_ok=True)
        photo_path = inbox_batch / "art-01.png"
        Image.new("RGB", (200, 200), "navy").save(photo_path)
        prepare(self.root, self.batch)

        # 1. get-source-draft returns initial draft with 64 zeros revision
        get_res = apply_action(self.root, {
            "action": "get-source-draft",
            "batch": self.batch,
        })
        self.assertTrue(get_res["ok"])
        self.assertEqual(get_res["revision"], "0" * 64)
        self.assertEqual(get_res["draft"]["mappings"], [])

        # 2. save-source-draft requires expected_revision
        with self.assertRaises(ConflictError) as ctx:
            apply_action(self.root, {
                "action": "save-source-draft",
                "batch": self.batch,
                "mappings": [{"photo": "inbox/Batch_001/art-01.png", "master": "masters/art-01-master.png"}],
            })
        self.assertEqual(ctx.exception.diagnostic_code, "MISSING_REVISION_AUTHORITY")

        # 3. save-source-draft rejects stale revision
        with self.assertRaises(ConflictError) as ctx:
            apply_action(self.root, {
                "action": "save-source-draft",
                "batch": self.batch,
                "mappings": [{"photo": "inbox/Batch_001/art-01.png", "master": "masters/art-01-master.png"}],
                "expected_revision": "f" * 64,
            })
        self.assertEqual(ctx.exception.diagnostic_code, "STALE_REVISION")

        # 4. save-source-draft respects active lease held by other session
        rel_path = f"{self.batch}/source-mapping.draft.json"
        acquire_draft_lease(self.root, rel_path, "session-curator", "Alice", timeout_seconds=300)
        with self.assertRaises(MutationLockedError):
            apply_action(self.root, {
                "action": "save-source-draft",
                "batch": self.batch,
                "mappings": [{"photo": "inbox/Batch_001/art-01.png", "master": "masters/art-01-master.png"}],
                "expected_revision": "0" * 64,
                "lease_token": "session-bob",
            })

        # 5. save-source-draft succeeds with matching lease
        save_res = apply_action(self.root, {
            "action": "save-source-draft",
            "batch": self.batch,
            "mappings": [{"photo": f"inbox/{self.batch}/art-01.png", "master": "masters/art-01-master.png"}],
            "expected_revision": "0" * 64,
            "lease_token": "session-curator",
        })
        self.assertTrue(save_res["ok"])
        rev1 = save_res["revision"]
        self.assertNotEqual(rev1, "0" * 64)

        with self.assertRaises(MutationLockedError):
            apply_action(self.root, {"action": "submit-source-mapping", "batch": self.batch,
                                     "expected_revision": rev1, "lease_token": "session-bob"})

        # 6. submit-source-mapping fails when master image does not exist
        with self.assertRaises(ValueError) as ctx:
            apply_action(self.root, {
                "action": "submit-source-mapping",
                "batch": self.batch,
                "expected_revision": rev1,
                "lease_token": "session-curator",
            })
        self.assertIn("Master image not found", str(ctx.exception))

        # 7. submit-source-mapping fails when master and photo are identical bytes
        masters_dir = self.root / "masters"
        masters_dir.mkdir(parents=True, exist_ok=True)
        master_path = masters_dir / "art-01-master.png"
        master_path.write_bytes(photo_path.read_bytes())
        with self.assertRaises(ValueError) as ctx:
            apply_action(self.root, {
                "action": "submit-source-mapping",
                "batch": self.batch,
                "expected_revision": rev1,
                "lease_token": "session-curator",
            })
        self.assertIn("identical content", str(ctx.exception))

        # 8. submit-source-mapping succeeds when master exists with distinct high-res content
        Image.new("RGB", (1200, 1200), "navy").save(master_path)
        sub_res = apply_action(self.root, {
            "action": "submit-source-mapping",
            "batch": self.batch,
            "expected_revision": rev1,
            "lease_token": "session-curator",
        })
        self.assertTrue(sub_res["ok"])
        self.assertTrue(sub_res["submitted"])
        self.assertEqual(sub_res["submission"]["kind"], "source-review")
        self.assertIn("review_hash", sub_res["submission"])


if __name__ == "__main__":
    unittest.main()
