import copy
import re
import unittest

from framzia.seo import audit_article, audit_html, build_schema, extract_html, render_article, suggest_slug


class SeoTests(unittest.TestCase):
    def setUp(self):
        self.metadata = {
            "language": "en", "title": "Botanical prints for a calm living room",
            "seo_title": "Botanical prints for a calm living room | Framzia",
            "meta_description": "Explore a coordinated botanical wall arrangement with warm greens, generous spacing and three individual prints for a calm living room.",
            "slug": "botanical-living-room", "canonical_url": "https://framzia.com/en/blog/botanical-living-room",
            "og_image_url": "https://framzia.com/media/botanical-living-room.jpg",
            "image_alt": "Three green botanical prints in dark frames on a warm neutral wall",
            "intent": "Coordinate a botanical triptych above a living room sofa",
        }
        self.products = [{"product_id": "fern", "url": "https://framzia.com/product/fern"},
                         {"product_id": "leaf", "url": "https://framzia.com/product/leaf"}]
        self.article = ("# Botanical prints for a calm living room\n\n"
                        "## Balance shape and spacing\n\nThe greens connect these prints without making the wall feel busy.\n\n"
                        "- [Fern print](https://framzia.com/product/fern)\n"
                        "- [Leaf print](https://framzia.com/product/leaf)\n\n"
                        "### Leave the artwork room to breathe\n\nKeep a consistent gap between the frames.")
        self.context = {"products": self.products, "hero": {"src": "mockup-800.webp", "width": 800, "height": 467,
                        "srcset": "mockup-480.webp 480w, mockup-800.webp 800w"}}

    def assert_failed(self, report, *check_ids):
        self.assertFalse(report["passed"], report)
        failed = {check["id"] for check in report["checks"] if check["status"] == "fail"}
        self.assertTrue(set(check_ids) <= failed, failed)

    def test_unmanaged_images_and_changed_expected_markup_cannot_pass(self):
        article = self.article + "\n![Unregistered botanical image](https://framzia.com/other.jpg)"
        self.assert_failed(audit_article(article, self.metadata, self.products), "managed_images")
        html = render_article(self.article, self.metadata, self.context)
        expected = {**self.metadata, "preview": True}
        variants = [(re.sub(r"<img[^>]+>", "", html), "expected_hero"),
                    (html.replace('alt="' + self.metadata["image_alt"] + '"', 'alt=""'), "expected_hero"),
                    (html.replace('"headline": "' + self.metadata["title"] + '"', '"headline": "Different article"'), "expected_article_schema")]
        for changed, check in variants:
            with self.subTest(check=check):
                self.assert_failed(audit_html(changed, self.metadata["canonical_url"], expected), check)

    def test_base_url_controls_relative_destinations_and_explicit_private_policy(self):
        html = '<head><base href="https://framzia.com/catalog/"></head><body><a href="leaf">Leaf</a><img src="leaf.jpg" alt="Leaf print"></body>'
        page = extract_html(html, "https://framzia.com/journal/page")
        self.assertEqual(page["links"][0]["url"], "https://framzia.com/catalog/leaf")
        self.assertEqual(page["images"][0]["src"], "https://framzia.com/catalog/leaf.jpg")
        preview = render_article(self.article, self.metadata, self.context)
        report = audit_html(preview, self.metadata["canonical_url"], {"indexable": False})
        self.assertTrue(next(check["passed"] for check in report["checks"] if check["id"] == "indexing"))

    def test_valid_artwork_article_passes_without_question_keywords_or_network_claims(self):
        report = audit_article(self.article, self.metadata, self.products)
        self.assertTrue(report["passed"], report["errors"])
        self.assertTrue(any("Core Web Vitals" in task for task in report["deferred"]))
        self.assertTrue(any("Search Console" in task for task in report["deferred"]))
        self.assertTrue(any("Fetch published" in task for task in report["deferred"]))
        self.assertTrue(any(check["status"] == "deferred" and check["passed"] is None for check in report["checks"]))

    def test_missing_metadata_and_unsafe_public_addresses_block_article(self):
        variants = [
            ({"meta_description": ""}, "metadata_meta_description"),
            ({"language": "French"}, "language"),
            ({"canonical_url": "http://framzia.com/en/blog/botanical-living-room"}, "canonical_https"),
            ({"canonical_url": "https://evil.example/en/blog/botanical-living-room"}, "canonical_https"),
            ({"canonical_url": "https://user:password@framzia.com/en/blog/botanical-living-room"}, "canonical_https"),
            ({"canonical_url": self.metadata["canonical_url"] + "?campaign=1"}, "canonical_clean"),
            ({"og_image_url": "https://127.0.0.1/image.jpg"}, "og_image_https"),
            ({"image_alt": "image"}, "hero_alt"),
            ({"robots": "noindex,follow"}, "public_indexing"),
        ]
        for changes, check_id in variants:
            with self.subTest(changes=changes):
                report = audit_article(self.article, {**self.metadata, **changes}, self.products)
                self.assert_failed(report, check_id)

    def test_heading_count_order_and_visible_title_are_enforced(self):
        variants = [
            (self.article + "\n# Another H1", "one_h1"),
            (self.article.replace("## Balance", "#### Balance"), "heading_hierarchy"),
            (self.article.replace("# Botanical", "## Botanical", 1), "one_h1"),
            (self.article.replace("# Botanical prints", "# Different prints", 1), "h1_title"),
        ]
        for article, check_id in variants:
            with self.subTest(check_id=check_id):
                self.assert_failed(audit_article(article, self.metadata, self.products), check_id)

    def test_verified_product_urls_must_be_clickable_and_declared_links_must_exist(self):
        article = self.article.replace("[Fern print](https://framzia.com/product/fern)", "https://framzia.com/product/fern")
        self.assert_failed(audit_article(article, self.metadata, self.products), "product_fern")
        metadata = {**self.metadata, "internal_links": [{"url": "/guide/frame-spacing", "anchor": "Frame spacing"}]}
        self.assert_failed(audit_article(self.article, metadata, self.products), "internal_link_0")
        article = self.article + "\n\n[Frame spacing](/guide/frame-spacing)"
        self.assertTrue(audit_article(article, metadata, self.products)["passed"])
        metadata["internal_links"][0]["anchor"] = "A different anchor"
        self.assert_failed(audit_article(article, metadata, self.products), "internal_link_0")

    def test_unsafe_html_links_and_malformed_markdown_do_not_render(self):
        variants = ["<script>alert(1)</script>", "[Click](javascript:alert)",
                    "[Click](data:text/html,hello)", "[Click](//evil.example/path)",
                    "[Click](http://framzia.com/plain)", "[Click](https://framzia.com/bad url)",
                    "![Plant image](javascript:bad)"]
        for appendix in variants:
            with self.subTest(appendix=appendix):
                article = self.article + "\n\n" + appendix
                self.assert_failed(audit_article(article, self.metadata, self.products), "markdown")
                with self.assertRaises(ValueError):
                    render_article(article, self.metadata, self.context)

    def test_default_preview_is_protected_and_only_explicit_false_makes_public_output(self):
        for preview_context in ({}, {"preview": True}, {"preview": ""}, {"preview": 0}):
            with self.subTest(preview=preview_context):
                html = render_article(self.article, self.metadata, {**self.context, **preview_context})
                page = extract_html(html, self.metadata["canonical_url"])
                self.assertEqual(page["robots"], ["noindex, nofollow"])
                self.assert_failed(audit_html(html, self.metadata["canonical_url"]), "indexing")
                self.assertTrue(audit_html(html, self.metadata["canonical_url"], {"preview": True})["passed"])
        public = render_article(self.article, self.metadata, {**self.context, "preview": False})
        self.assertTrue(audit_html(public, self.metadata["canonical_url"], self.metadata)["passed"])
        self.assert_failed(audit_html(public, self.metadata["canonical_url"], {"preview": True}), "indexing")

    def test_renderer_escapes_metadata_and_json_ld_without_invented_commerce_claims(self):
        metadata = {**self.metadata, "seo_title": 'Botanical prints & "warmth" <svg onload="bad">',
                    "meta_description": 'A calm wall. </script><script>alert("bad")</script> & details.'}
        html = render_article(self.article, metadata, {**self.context, "preview": False})
        self.assertEqual(html.count("<script"), 1)
        self.assertNotIn('<svg onload="bad">', html)
        page = extract_html(html, metadata["canonical_url"])
        self.assertEqual(page["title"], metadata["seo_title"])
        self.assertEqual(page["meta_description"], metadata["meta_description"])
        schema = page["schema"][0]
        self.assertEqual(schema["description"], metadata["meta_description"])
        self.assertEqual(schema["@type"], "BlogPosting")
        for invented_field in ("author", "offers", "aggregateRating", "datePublished", "dateModified"):
            self.assertNotIn(invented_field, schema)

    def test_arabic_html_preserves_artwork_direction_and_has_verified_language_alternates(self):
        metadata = {**self.metadata, "language": "ar", "title": "لوحات نباتية لغرفة معيشة هادئة", "slug": "لوحات-نباتية",
                    "canonical_url": "https://framzia.com/ar/blog/لوحات-نباتية"}
        article = self.article.replace(self.metadata["title"], metadata["title"], 1)
        alternates = {"ar": metadata["canonical_url"], "en": self.metadata["canonical_url"]}
        html = render_article(article, metadata, {**self.context, "alternate_urls": alternates})
        page = extract_html(html, metadata["canonical_url"])
        self.assertEqual((page["language"], page["direction"]), ("ar-EG", "rtl"))
        self.assertEqual(page["alternate_urls"], {"ar-EG": alternates["ar"], "en-EG": alternates["en"]})
        self.assertEqual(page["schema"][0]["inLanguage"], "ar-EG")
        self.assertNotIn("scaleX", html)
        self.assertEqual(page["images"][0]["width"], "800")
        self.assertEqual(page["images"][0]["height"], "467")
        self.assertEqual(page["images"][0]["fetchpriority"], "high")
        self.assertIn("max-width:100%", html)
        self.assertEqual(page["images"][0]["srcset"], self.context["hero"]["srcset"])

    def test_unsafe_hero_and_alternate_addresses_are_rejected(self):
        variants = [{"hero": {"src": "javascript:bad", "width": 800, "height": 467}},
                    {"hero": {"src": "hero.webp", "width": 0, "height": 467}},
                    {"hero": {**self.context["hero"], "srcset": "javascript:bad 800w"}},
                    {"alternate_urls": {"en": "https://evil.example/article"}}]
        for changes in variants:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                render_article(self.article, self.metadata, {**self.context, **changes})

    def test_live_html_audit_reports_duplicate_head_tags_invalid_schema_and_missing_alt(self):
        html = render_article(self.article, self.metadata, {**self.context, "preview": False})
        variants = [
            (html.replace("</title>", "</title><title>Duplicate</title>", 1), "title"),
            (html.replace(self.metadata["canonical_url"], "/en/blog/botanical-living-room"), "canonical"),
            (html.replace('type="application/ld+json">', 'type="application/ld+json">invalid'), "schema"),
            (html.replace(f'alt="{self.metadata["image_alt"]}"', ""), "image_alt"),
            (html.replace('src="mockup-800.webp"', 'src="http://framzia.com/media/hero.webp"'), "https_assets"),
        ]
        for document, check_id in variants:
            with self.subTest(check_id=check_id):
                self.assert_failed(audit_html(document, self.metadata["canonical_url"]), check_id)

    def test_slug_suggestions_support_arabic_and_never_change_input_metadata(self):
        variants = [("  Botanical & Blue  ", "botanical-blue"), ("لوحات لغرفة المعيشة", "لوحات-لغرفة-المعيشة"),
                    ("--Prints---for Rooms--", "prints-for-rooms"), ("???", "")]
        for title, expected in variants:
            with self.subTest(title=title):
                self.assertEqual(suggest_slug(title), expected)
        original = copy.deepcopy(self.metadata)
        changed = {**self.metadata, "slug": "Another Slug"}
        self.assert_failed(audit_article(self.article, changed, self.products), "slug", "canonical_slug")
        self.assertEqual(changed["canonical_url"], original["canonical_url"])

    def test_schema_includes_only_supplied_author_and_valid_public_images(self):
        metadata = {**self.metadata, "author": "Named editorial author"}
        schema = build_schema(metadata, metadata["canonical_url"],
                              [metadata["og_image_url"], metadata["og_image_url"], "file:///private.png"])
        self.assertEqual(schema["author"], {"@type": "Person", "name": "Named editorial author"})
        self.assertEqual(schema["image"], [metadata["og_image_url"]])
        self.assertEqual(schema["mainEntityOfPage"]["@id"], metadata["canonical_url"])


if __name__ == "__main__":
    unittest.main()
