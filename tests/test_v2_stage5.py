"""Public-CLI V2 editorial regressions with real histories, files and images."""
import hashlib
import os
import unittest

from PIL import Image

from framzia.seo import audit_html, extract_html
import stage5_support as support
from test_editorial import prepare_editorial_fixture


class V2Stage5Tests(unittest.TestCase):
    def setUp(self):
        self.f = support.EditorialFixture()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def ready(self, count=6):
        self.f.prepare_editorial(count)
        self.f.approve_articles()
        self.assertTrue(self.f.article_command("status")["bilingual_export_ready"])

    def assert_blocked(self, *languages):
        status = self.f.article_command("status")
        self.assertFalse(status["bilingual_export_ready"], status)
        self.assertFalse(status["production_ready"])
        for language in languages:
            edition = status["articles"][language]
            self.assertTrue(edition["issues"] or edition["decision_status"] != "approved", edition)
        return status

    def test_six_and_twelve_piece_bilingual_exports_use_exact_reviewed_images_and_all_products(self):
        for count in (6, 12):
            with self.subTest(count=count):
                self.ready(count)
                originals = self.f.files(self.f.batch)
                previews = {}
                for language, direction in (("ar", "rtl"), ("en", "ltr")):
                    audit = self.f.article_command("audit", language=language)
                    self.assertTrue(audit["passed"], audit["errors"])
                    view = self.f.article_command("preview", language=language)
                    preview = self.f.artifact_path(view, "preview_path")
                    page = extract_html(preview.read_text(encoding="utf-8"), preview.as_uri())
                    self.assertEqual((page["direction"], page["robots"]), (direction, ["noindex, nofollow"]))
                    self.assertEqual(len(page["images"]), count + 1)
                    previews[language] = preview.parent
                exported = self.f.article_command("export")
                package = self.f.artifact_path(exported, "export_path")
                package_bytes = self.f.files(package)
                repeat = self.f.article_command("export")
                self.assertTrue(repeat["idempotent"])
                self.assertEqual(repeat["export_path"], exported["export_path"])
                self.assertEqual(self.f.files(package), package_bytes)
                manifest = self.f.read_json(package / "manifest.json")
                for filename, digest in manifest["files"].items():
                    self.assertEqual(hashlib.sha256((package / filename).read_bytes()).hexdigest(), digest)
                for language, direction in (("ar", "rtl"), ("en", "ltr")):
                    metadata = self.f.read_json(package / language / "metadata.json")
                    html = (package / language / "article.html").read_text(encoding="utf-8")
                    page = extract_html(html, metadata["canonical_url"])
                    self.assertTrue(audit_html(html, metadata["canonical_url"], metadata)["passed"])
                    self.assertEqual((page["direction"], page["robots"]), (direction, ["index, follow"]))
                    self.assertEqual(set(page["alternate_urls"]), {"ar-EG", "en-EG"})
                    expected = {f"https://framzia.com/product/synthetic-stage3-{index}" for index in range(count)}
                    self.assertTrue(expected <= {link["url"] for link in page["links"]})
                    self.assertEqual(len(page["images"]), count + 1)
                    self.assertIn("illustrative" if language == "en" else "تخيلي", html)
                    self.assertNotIn("scaleX", html)
                    for image in (package / language).rglob("*"):
                        if image.suffix in (".png", ".jpg", ".webp"):
                            self.assertEqual(image.read_bytes(), (previews[language] / image.relative_to(package / language)).read_bytes())
                            with Image.open(image) as raster:
                                raster.verify()
                self.assertEqual(self.f.files(self.f.batch), originals)

    def test_draft_refresh_preserves_work_and_language_edits_invalidate_only_that_edition(self):
        self.ready()
        upstream = self.f.files(self.f.v2_root / support.BATCH / "wall-decisions")
        for language, other in (("ar", "en"), ("en", "ar")):
            with self.subTest(language=language):
                prior = self.f.article_command("status")
                self.f.append_text(language)
                draft_bytes = self.f.files(self.f.article_folder / "drafts")
                self.f.article_command("brief")
                self.assertEqual(self.f.files(self.f.article_folder / "drafts"), draft_bytes)
                status = self.assert_blocked(language)
                self.assertEqual(status["articles"][other], prior["articles"][other])
                self.f.article_command("submit", language=language)
                self.f.article_decide(language)
                self.assertTrue(self.f.article_command("status")["bilingual_export_ready"])
                self.f.edit_metadata(language, image_alt=f"SYNTHETIC ONLY revised {language} accessible arrangement description")
                self.assertEqual(self.assert_blocked(language)["articles"][other], prior["articles"][other])
                self.f.article_command("submit", language=language)
                self.f.article_decide(language)
        self.assertEqual(self.f.files(self.f.v2_root / support.BATCH / "wall-decisions"), upstream)
        for language, other in (("ar", "en"), ("en", "ar")):
            with self.subTest(invalid_local_metadata=language):
                status = self.f.article_command("status")
                path = self.f.draft(language, "metadata.json")
                original = path.read_bytes()
                try:
                    self.f.edit_metadata(language, title=4)
                    self.assertEqual(self.assert_blocked(language)["articles"][other], status["articles"][other])
                finally:
                    path.write_bytes(original)
        old = self.f.article_command("review", language="en")
        self.f.edit_metadata("ar", slug="synthetic-new-ar", canonical_url="https://framzia.com/ar/journal/synthetic-new-ar")
        self.assert_blocked("ar", "en")
        self.f.article_decide("en", old, evidence=support.EVIDENCE + " stale locale", expected=1)
        self.f.submit_articles()
        for language in ("ar", "en"):
            self.f.article_decide(language)
        self.assertTrue(self.f.article_command("status")["bilingual_export_ready"])

    def test_stale_reviews_replays_reversals_and_returned_content_never_revive_consent(self):
        self.ready()
        old_view = self.f.article_command("review", language="en")
        old_decision = self.f.article_decide("en", old_view)
        original = self.f.draft("en").read_bytes()
        for outcome in ("reject", "request-changes"):
            with self.subTest(outcome=outcome):
                newest = self.f.article_decide("en", outcome=outcome, evidence=support.EVIDENCE + outcome)
                replay = self.f.article_decide("en", old_view)
                self.assertTrue(replay["idempotent"])
                self.assertFalse(replay["active"])
                self.assertEqual(replay["decision_id"], old_decision["decision_id"])
                self.assert_blocked("en")
                self.assertEqual(self.f.article_command("review", language="en")["history"][-1]["version"], newest["decision_id"])
                self.f.article_decide("en", old_view, evidence=support.EVIDENCE + "different stale request", expected=1)
        self.f.append_text("en")
        self.f.article_command("submit", language="en")
        self.f.article_decide("en")
        self.f.draft("en").write_bytes(original)
        returned = self.f.article_command("submit", language="en")
        self.assertNotEqual(returned["subject_version"], old_view["subject_version"])
        self.assert_blocked("en")
        self.f.article_decide("en", old_view, expected=0)
        self.assert_blocked("en")

    def test_shared_authority_and_template_refresh_invalidate_both_and_keep_previous_exports(self):
        self.ready()
        exported = self.f.article_command("export")
        package = self.f.artifact_path(exported, "export_path")
        retained = self.f.files(package)
        articles = {lang: self.f.draft(lang).read_bytes() for lang in ("ar", "en")}
        self.f.wall_decide("mockups", self.f.wall_review("mockups"), decision="reject", evidence=support.EVIDENCE + "mockup rejected")
        self.assert_blocked("ar", "en")
        self.f.article_failure("export")
        self.f.article_failure("brief")
        self.f.wall_decide("mockups", self.f.wall_review("mockups"), evidence=support.EVIDENCE + "mockup reapproved")
        self.assert_blocked("ar", "en")
        self.f.article_command("brief", "--refresh")
        self.f.approve_articles()
        self.f.template["finish"]["frame_color"] = "#4e3326"
        self.f.submit_template()
        self.f.wall_decide("templates", self.f.wall_review("templates"))
        self.f.render()
        self.f.wall_decide("mockups", self.f.wall_review("mockups"))
        self.assert_blocked("ar", "en")
        self.f.article_failure("brief")
        refreshed = self.f.article_command("brief", "--refresh")
        self.assertFalse(refreshed["idempotent"])
        for language in ("ar", "en"):
            self.assertEqual(self.f.draft(language).read_bytes(), articles[language])
        self.f.approve_articles()
        newer = self.f.article_command("export")
        self.assertNotEqual(newer["export_path"], exported["export_path"])
        self.assertEqual(self.f.files(package), retained)

    def test_unselected_observations_products_and_same_bytes_aliases_preserve_approvals(self):
        self.ready()
        status = self.f.article_command("status")
        self.f.fill_inspections([11])
        self.f.submit_observations([11])
        facts = self.f.command("facts", "prepare", support.BATCH)
        path = self.f.root / facts["draft_path"]
        draft = self.f.read_json(path)
        row = next(row for row in draft["products"] if row["source_sha256"] == self.f.identities[11])
        row["name"] = "SYNTHETIC ONLY unrelated edited name"
        self.f.write_json(path, draft)
        self.f.command("facts", "submit", support.BATCH, path.relative_to(self.f.root))
        old_name = self.f.photo_names[0]
        self.f.photo_names[0] = "same-bytes-renamed-photo.png"
        (self.f.batch / old_name).rename(self.f.batch / self.f.photo_names[0])
        self.f.write_catalog()
        self.f.command("prepare", support.BATCH)
        self.assertEqual(self.f.article_command("status"), status)

    def test_missing_destinations_products_and_unsafe_or_malformed_drafts_cannot_be_approved(self):
        self.f.prepare_editorial()
        original = {language: self.f.files(self.f.draft(language).parent) for language in ("ar", "en")}
        mutations = {
            "missing_other_canonical": lambda: self.f.edit_metadata("ar", canonical_url=""),
            "missing_other_og": lambda: self.f.edit_metadata("ar", og_image_url=""),
            "private_og": lambda: self.f.edit_metadata("en", og_image_url="https://127.0.0.1/test.jpg"),
            "unsafe_html": lambda: self.f.append_text("en", '<script>alert("synthetic")</script>'),
            "unsafe_link": lambda: self.f.append_text("en", "[bad](javascript:bad)"),
            "missing_product": lambda: self.f.draft("en").write_text(self.f.draft("en").read_text(encoding="utf-8").replace("https://framzia.com/product/synthetic-stage3-5", "https://framzia.com/product/other"), encoding="utf-8"),
            "duplicate_canonical": lambda: self.f.edit_metadata("ar", canonical_url=self.f.read_json(self.f.draft("en", "metadata.json"))["canonical_url"]),
        }
        for label, mutate in mutations.items():
            with self.subTest(case=label):
                mutate()
                self.assertFalse(self.f.failed_audit("en")["passed"])
                self.f.submit_articles()
                self.assert_blocked("en")
                self.f.article_failure("export")
                for language, files in original.items():
                    for name, content in files.items():
                        (self.f.draft(language).parent / name).write_bytes(content)
        path = self.f.draft("en", "metadata.json")
        for malformed in (b"[]", b'{"title": 4}', b'{"title":', b'{"title":"one","title":"two"}'):
            with self.subTest(malformed=malformed):
                path.write_bytes(malformed)
                self.f.article_failure("submit", language="en")
                self.f.article_failure("audit", language="en")

    def test_missing_modified_and_rolled_back_edition_authority_fails_closed_without_repairs(self):
        self.ready()
        old_heads = {stream: self.f.current_head(stream, "en").read_bytes() for stream in ("editions", "decisions")}
        self.f.append_text("en")
        self.f.article_command("submit", language="en")
        self.f.article_decide("en")
        newest = self.f.article_command("review", language="en")
        presentation = self.f.artifact_path(newest, "preview_path")
        targets = [(presentation, None), (presentation, b"changed preview")]
        for stream in ("editions", "decisions"):
            head = self.f.current_head(stream, "en")
            record = sorted((head.parent / "versions").glob("*.json"))[-1]
            targets += [(record, None), (record, b'{"broken":'), (head, None), (head, old_heads[stream])]
        submitted = self.f.read_json(sorted((self.f.current_head("editions", "en").parent / "versions").glob("*.json"))[-1])
        blob = self.f.root / submitted["payload"]["article"]["snapshot"]
        targets += [(blob, None), (blob, b"changed submitted article")]
        targets += [(self.f.root / self.f.render_result["full_path"], b"changed selected image"),
                    (self.f.root / "masters" / self.f.photo_names[0], b"changed selected source")]
        for target, replacement in targets:
            with self.subTest(target=str(target.relative_to(self.f.root)), replacement=replacement):
                saved = target.read_bytes()
                try:
                    if replacement is None:
                        target.unlink()
                    else:
                        target.write_bytes(replacement)
                    before = self.f.files(self.f.v2_root)
                    self.assert_blocked("en")
                    self.f.article_failure("export")
                    self.assertEqual(self.f.files(self.f.v2_root), before)
                finally:
                    target.write_bytes(saved)

    def test_canonical_collision_with_legacy_and_another_v2_article_blocks_approval(self):
        self.ready()
        legacy = prepare_editorial_fixture(self.f.root)
        legacy_meta = self.f.read_json(legacy / "articles" / "en" / "metadata.json")
        original = self.f.draft("en", "metadata.json").read_bytes()
        self.f.edit_metadata("en", canonical_url=legacy_meta["canonical_url"], slug=legacy_meta["slug"])
        self.assertFalse(self.f.failed_audit("en")["passed"])
        self.f.article_command("submit", language="en")
        self.assert_blocked("en")
        self.f.draft("en", "metadata.json").write_bytes(original)
        first_metadata = self.f.read_json(self.f.draft("en", "metadata.json"))
        self.f.prepare_editorial(12)
        self.f.edit_metadata("en", canonical_url=first_metadata["canonical_url"], slug=first_metadata["slug"])
        audit = self.f.failed_audit("en")
        self.assertFalse(audit["passed"])
        self.assertTrue(any("already assigned" in issue for issue in audit["errors"]), audit)

    def test_external_symlink_and_hardlinked_drafts_and_escaped_selection_are_rejected(self):
        self.f.prepare_editorial()
        draft = self.f.draft("en")
        original = draft.read_bytes()
        outside = self.f.temporary_root / "outside-article.md"
        outside.write_bytes(original)
        for kind in ("symlink", "hardlink"):
            with self.subTest(kind=kind):
                draft.unlink(missing_ok=True)
                created = True
                try:
                    if kind == "symlink":
                        draft.symlink_to(outside)
                    else:
                        os.link(outside, draft)
                except (NotImplementedError, OSError):
                    created = False
                try:
                    if not created:
                        self.skipTest(f"{kind} unsupported on unprivileged host.")
                    before = outside.read_bytes()
                    self.f.article_failure("submit", language="en")
                    self.f.article_failure("audit", language="en")
                    self.assertEqual(outside.read_bytes(), before)
                finally:
                    draft.unlink(missing_ok=True)
                    draft.write_bytes(original)
        before = self.f.files(self.f.v2_root)
        for candidate in ("../outside", "C:/outside", "stage4-6/../../outside"):
            self.f.cli("articles", "status", support.BATCH, candidate, self.f.template["template_id"], expected=1)
        self.assertEqual(self.f.files(self.f.v2_root), before)

    def test_same_candidate_id_with_changed_declared_geometry_cannot_borrow_editorial_readiness(self):
        self.ready()
        self.f.write_json(self.f.proposal_path, self.f.candidates[0]["proposal"])
        valid = self.f.command("readiness", support.BATCH, self.f.proposal_path.name,
                               "--template-id", self.f.template["template_id"])
        self.assertTrue(valid["editorial_ready"], valid)
        changed = self.f.read_json(self.f.proposal_path)
        changed["layout"]["slots"][0]["x_cm"] += 1
        self.f.write_json(self.f.proposal_path, changed)
        invalid = self.f.command("readiness", support.BATCH, self.f.proposal_path.name,
                                 "--template-id", self.f.template["template_id"])
        self.assertFalse(invalid["editorial_ready"], invalid)

    def test_interrupted_initial_and_later_edition_and_decision_heads_require_exact_retry(self):
        self.f.prepare_editorial()
        self.f.article_command("submit", language="ar")
        for phase in ("initial", "later"):
            with self.subTest(phase=phase, stage="edition"):
                if phase == "later":
                    self.f.append_text("en")
                arguments = self.f.article_arguments("submit", language="en")
                head = self.f.current_head("editions", "en")
                before = self.f.files(head.parent)
                self.f.interrupt_record_write(arguments)
                self.assertEqual(self.f.files(head.parent), before)
                self.f.interrupt_head_write(arguments, head)
                self.assert_blocked("en")
                original = self.f.draft("en").read_bytes()
                self.f.append_text("en", "SYNTHETIC ONLY wrong retry")
                self.f.article_failure("submit", language="en")
                self.f.draft("en").write_bytes(original)
                self.f.article_command("submit", language="en")
            with self.subTest(phase=phase, stage="decision"):
                view = self.f.article_command("review", language="en")
                args = self.f.article_arguments("decide", "approve", "--expected-hash", view["review_hash"],
                     "--reviewer", support.REVIEWER, "--evidence", support.EVIDENCE + phase, language="en")
                head = self.f.current_head("decisions", "en")
                self.f.interrupt_head_write(args, head)
                self.assert_blocked("en")
                self.f.article_decide("en", view, evidence=support.EVIDENCE + "wrong retry", expected=1)
                self.f.command(*args)
                committed = self.f.files(head.parent)
                self.f.command(*args)
                self.assertEqual(self.f.files(head.parent), committed)

    def test_interrupted_initial_and_later_shared_briefs_require_original_inputs(self):
        self.f.prepare_editorial(prepare_drafts=False)
        config_path = self.f.root / "workflow_config.json"
        for phase in ("initial", "later"):
            with self.subTest(phase=phase):
                if phase == "later":
                    config = self.f.read_json(config_path)
                    config["site_url"] = "https://framzia.com/later"
                    self.f.write_json(config_path, config)
                args = self.f.article_arguments("brief", "--refresh")
                head = self.f.current_head("shared")
                before = self.f.files(head.parent)
                self.f.interrupt_record_write(args)
                self.assertEqual(self.f.files(head.parent), before)
                self.f.interrupt_head_write(args, head)
                before = self.f.files(self.f.v2_root)
                self.assert_blocked("ar", "en")
                self.assertEqual(self.f.files(self.f.v2_root), before)
                original = config_path.read_bytes()
                config = self.f.read_json(config_path)
                config["site_url"] = "https://framzia.com/wrong-retry"
                self.f.write_json(config_path, config)
                self.f.article_failure("brief", "--refresh")
                config_path.write_bytes(original)
                self.f.command(*args)
                committed = self.f.files(head.parent)
                self.f.command(*args)
                self.assertEqual(self.f.files(head.parent), committed)

    def test_export_tampering_and_interrupted_export_never_grant_public_readiness(self):
        self.ready()
        args = self.f.article_arguments("export")
        head = self.f.current_head("exports")
        self.f.interrupt_head_write(args, head)
        self.assert_blocked()
        self.f.append_text("en", "SYNTHETIC ONLY export retry changed inputs")
        self.f.article_failure("export")
        self.f.write_article("en", 6)
        result = self.f.article_command("export")
        folder = self.f.artifact_path(result, "export_path")
        for target in (folder / "en" / "article.html", folder / "manifest.json"):
            with self.subTest(target=target.name):
                original = target.read_bytes()
                try:
                    target.write_bytes(b"SYNTHETIC ONLY export corruption")
                    before = self.f.files(self.f.v2_root)
                    self.assert_blocked()
                    self.f.article_failure("export")
                    self.assertEqual(self.f.files(self.f.v2_root), before)
                finally:
                    target.write_bytes(original)


if __name__ == "__main__":
    unittest.main()
