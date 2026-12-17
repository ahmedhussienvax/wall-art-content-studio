import csv
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from PIL import Image

from framzia import pipeline
from framzia.intake import scan
from framzia.seo import extract_html
from framzia.storage import digest_bytes, read_json, write_json


def record_fixture_approval(root, stage, language=None):
    review = pipeline.review_state(root, "synthetic", "set-001", stage, language)
    request = SimpleNamespace(batch="synthetic", set_id="set-001", stage=stage, language=language,
                              expected_hash=review["content_hash"], reviewer="TEST FIXTURE",
                              evidence="Synthetic fixture approval; never a commercial review")
    pipeline.approve(root, request)


def prepare_editorial_fixture(root):
    batch = root / "inbox" / "synthetic"
    batch.mkdir(parents=True)
    write_json(root / "workflow_config.json", {"article_languages": ["ar", "en"],
               "target_market": "Egypt", "site_url": "https://framzia.com",
               "sales_mode": "individual_products", "brand_voice": "Clear and specific",
               "allow_artwork_reuse": True})
    with (batch / "products.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["filename", "product_id", "name", "url", "sizes_cm"])
        for index, color in enumerate(("#D48155", "#467176", "#D4C491")):
            filename = f"synthetic-{index}.png"
            Image.new("RGB", (300, 400), color).save(batch / filename)
            writer.writerow([filename, f"TEST-{index}", f"Synthetic artwork {index}",
                             f"https://framzia.com/product/synthetic-{index}", "30x40"])
    scan(root)
    revision = read_json(root / "work" / "synthetic" / "current.json")["revision"]
    destination = root / "work" / "synthetic" / revision
    inventory = read_json(destination / "inventory.json")["artworks"]
    draft = {"visual_notes": {art["artwork_id"]: "Synthetic colored rectangle for lifecycle tests" for art in inventory},
             "sets": [{"set_id": "set-001", "name": "Synthetic test set", "visual_rationale": "Test-only colors",
                       "room": "Test room", "spacing_cm": 5,
                       "pieces": [{"artwork_id": art["artwork_id"], "width_cm": 30, "height_cm": 40}
                                  for art in inventory]}]}
    write_json(destination / "proposals.draft.json", draft)
    pipeline.submit(root, "synthetic", destination / "proposals.draft.json")
    record_fixture_approval(root, "set")
    pipeline.render(root, "synthetic", "set-001")
    record_fixture_approval(root, "mockup")
    pipeline.brief(root, "synthetic", "set-001")
    folder, _, _ = pipeline.current_set(root, "synthetic", "set-001")
    for language in ("ar", "en"):
        write_fixture_article(folder, language, inventory)
    return folder


def write_fixture_article(folder, language, inventory):
    title = "تنسيق لوحات بألوان دافئة" if language == "ar" else "Styling a warm gallery wall"
    slug = "تنسيق-لوحات-دافئة" if language == "ar" else "warm-gallery-wall"
    description = ("تنسيق ثلاث لوحات تجريبية بألوان دافئة مع إرشادات لترتيبها والمسافات بينها في غرفة المعيشة."
                   if language == "ar" else
                   "Arrange three synthetic artworks with warm tones, considered spacing and product links for a coordinated living room gallery wall.")
    metadata = {"language": language, "title": title, "seo_title": title,
                "meta_description": description, "slug": slug,
                "canonical_url": f"https://framzia.com/{language}/journal/{slug}",
                "og_image_url": f"https://framzia.com/media/synthetic-{language}.jpg",
                "image_alt": "ثلاث لوحات ملونة داخل إطارات داكنة" if language == "ar" else "Three colored test artworks in dark frames",
                "intent": "تنسيق لوحات في مصر" if language == "ar" else "Gallery wall styling in Egypt"}
    paragraph = "ألوان دافئة مع أزرق هادئ. اترك مسافات متساوية بين الإطارات." if language == "ar" else "Warm colors balance a quiet blue. Leave equal spaces between the frames."
    links = "\n".join(f"- [{art['product']['name']}]({art['product']['url']})" for art in inventory)
    article = f"# {title}\n\n{paragraph}\n\n## {'اللوحات' if language == 'ar' else 'The artworks'}\n\n{links}\n"
    destination = folder / "articles" / language
    write_json(destination / "metadata.json", metadata)
    (destination / "article.md").write_text(article, encoding="utf-8")


class EditorialTests(unittest.TestCase):
    def test_canonical_collision_blocks_approval_and_refreshed_brief_preserves_draft(self):
        english = read_json(self.folder / "articles" / "en" / "metadata.json")
        arabic_path = self.folder / "articles" / "ar" / "metadata.json"
        arabic = read_json(arabic_path)
        write_json(arabic_path, {**arabic, "canonical_url": english["canonical_url"], "slug": english["slug"]})
        audit = pipeline.audit(self.root, "synthetic", "set-001")
        self.assertFalse(audit["passed"])
        self.assertTrue(any("Canonical URL is already assigned" in error for error in audit["articles"]["ar"]["errors"]))
        with self.assertRaisesRegex(ValueError, "Canonical URL is already assigned"):
            record_fixture_approval(self.root, "article", "en")
        write_json(arabic_path, arabic)
        draft = self.folder / "articles" / "en" / "article.md"
        preserved = draft.read_bytes()
        config = read_json(self.root / "workflow_config.json")
        write_json(self.root / "workflow_config.json", {**config, "brand_voice": "Updated factual styling tone"})
        self.assertFalse(pipeline.audit(self.root, "synthetic", "set-001")["passed"])
        pipeline.brief(self.root, "synthetic", "set-001")
        self.assertTrue(pipeline.audit(self.root, "synthetic", "set-001")["passed"])
        self.assertEqual(draft.read_bytes(), preserved)
        self.assertTrue(list((draft.parent / "brief-history").glob("*.json")))

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="framzia-editorial-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.folder = prepare_editorial_fixture(self.root)

    def approve_articles(self):
        for language in ("ar", "en"):
            record_fixture_approval(self.root, "article", language)

    def review(self, language):
        return pipeline.review_state(self.root, "synthetic", "set-001", "article", language)

    def test_locale_edit_preserves_other_approval_but_shared_change_invalidates_both(self):
        self.approve_articles()
        arabic_hash = self.review("ar")["content_hash"]
        article = self.folder / "articles" / "en" / "article.md"
        article.write_text(article.read_text(encoding="utf-8") + "\nA revised styling suggestion.\n", encoding="utf-8")
        self.assertTrue(self.review("ar")["approved"])
        self.assertEqual(self.review("ar")["content_hash"], arabic_hash)
        self.assertFalse(self.review("en")["approved"])
        record_fixture_approval(self.root, "article", "en")
        config = read_json(self.root / "workflow_config.json")
        config["brand_voice"] = "Detailed and calm"
        write_json(self.root / "workflow_config.json", config)
        for language in ("ar", "en"):
            with self.subTest(language=language):
                self.assertFalse(self.review(language)["approved"])
        self.assertNotIn("COMPLETE", pipeline.next_stage(self.root, self.folder, read_json(self.folder / "proposal.json")))

    def test_stale_hash_rejects_approval_and_preserves_history(self):
        self.approve_articles()
        prior = self.review("en")
        approval_path = self.folder / "articles" / "en" / "approval-article.json"
        original_record = approval_path.read_bytes()
        article = self.folder / "articles" / "en" / "article.md"
        article.write_text(article.read_text(encoding="utf-8") + "\nChanged after the owner reviewed.\n", encoding="utf-8")
        request = SimpleNamespace(batch="synthetic", set_id="set-001", stage="article", language="en",
                                  expected_hash=prior["content_hash"], reviewer="TEST FIXTURE", evidence="Stale fixture reference")
        with self.assertRaisesRegex(ValueError, "Review hash changed"):
            pipeline.approve(self.root, request)
        self.assertEqual(approval_path.read_bytes(), original_record)
        self.assertEqual(len(list((self.folder / "approval-history").glob("*.json"))), 4)
        for stage in ("set", "mockup"):
            with self.subTest(stage=stage):
                request.stage, request.language, request.expected_hash = stage, None, "0" * 64
                with self.assertRaisesRegex(ValueError, "Review hash changed"):
                    pipeline.approve(self.root, request)

    def test_missing_translation_blocks_export_and_brief_preserves_editor_work(self):
        arabic = self.folder / "articles" / "ar"
        draft_bytes = {name: (arabic / name).read_bytes() for name in ("article.md", "metadata.json", "article-brief.json")}
        (self.folder / "articles" / "en" / "article.md").unlink()
        pipeline.brief(self.root, "synthetic", "set-001")
        for name, content in draft_bytes.items():
            self.assertEqual((arabic / name).read_bytes(), content)
        self.assertFalse((self.folder / "articles" / "en" / "article.md").exists())
        audit = pipeline.audit(self.root, "synthetic", "set-001")
        self.assertFalse(audit["passed"])
        self.assertIn("en: missing article.md", audit["articles"]["en"]["errors"][0])
        record_fixture_approval(self.root, "article", "ar")
        with self.assertRaisesRegex(ValueError, "Export SEO audit failed"):
            pipeline.export(self.root, "synthetic", "set-001")
        self.assertFalse((self.folder / "exports").exists())

    def test_preview_is_protected_and_export_is_complete_and_immutable(self):
        self.approve_articles()
        original = digest_bytes((self.folder / "mockup.png").read_bytes())
        preview = pipeline.preview(self.root, "synthetic", "set-001", "en")
        preview_page = extract_html(preview.read_text(encoding="utf-8"), preview.as_uri())
        self.assertEqual(preview_page["robots"], ["noindex, nofollow"])
        package = pipeline.export(self.root, "synthetic", "set-001")
        self.assertEqual(pipeline.export(self.root, "synthetic", "set-001"), package)
        manifest = read_json(package / "manifest.json")
        self.assertEqual(set(manifest["article_hashes"]), {"ar", "en"})
        for language, direction in (("ar", "rtl"), ("en", "ltr")):
            with self.subTest(language=language):
                metadata = read_json(package / language / "metadata.json")
                media = read_json(package / language / "media.json")
                self.assertEqual(media["source_sha256"], original)
                self.assertEqual(media["public_og_mapping"]["url"], metadata["og_image_url"])
                page = extract_html((package / language / "article.html").read_text(encoding="utf-8"), metadata["canonical_url"])
                self.assertEqual(page["robots"], ["index, follow"])
                self.assertEqual(page["canonical_url"], metadata["canonical_url"])
                self.assertEqual(page["title"], metadata["seo_title"])
                self.assertEqual(page["direction"], direction)
                self.assertEqual(len([heading for heading in page["headings"] if heading["level"] == 1]), 1)
                self.assertEqual(set(page["alternate_urls"]), {"ar-EG", "en-EG"})
                self.assertEqual(page["schema"][0]["@type"], "BlogPosting")
                self.assertEqual(page["images"][0]["fetchpriority"], "high")
                self.assertTrue((package / language / "og-image.jpg").exists())
        for filename, fingerprint in manifest["files"].items():
            self.assertEqual(digest_bytes((package / filename).read_bytes()), fingerprint)
        self.assertEqual(digest_bytes((self.folder / "mockup.png").read_bytes()), original)
        (package / "en" / "article.html").write_text("Changed export", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "export package was modified"):
            pipeline.export(self.root, "synthetic", "set-001")


if __name__ == "__main__":
    unittest.main()
