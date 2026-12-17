"""Integrated Stage 4 contracts: real CLI, records, rasters and isolated files."""
from copy import deepcopy
import hashlib
from pathlib import Path
import struct
import unittest
import zlib

from PIL import Image, ImageChops, ImageOps

import stage4_support as support


BATCH = support.BATCH
EVIDENCE = support.EVIDENCE


def color_bounds(image, color):
    difference = ImageChops.difference(image.convert("RGB"), Image.new("RGB", image.size, color))
    red, green, blue = difference.split()
    maximum = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    return maximum.point(lambda distance: 255 if distance < 48 else 0).getbbox()


class V2Stage4Tests(unittest.TestCase):
    def setUp(self):
        self.fixture = support.WallFixture()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.f = self.fixture

    def wall(self, count=6):
        self.f.prepare_template(count)
        submitted = self.f.submit_template()
        self.f.prepare_candidate()
        return submitted

    def assert_markers(self, rendered, index, tolerance=0.04):
        boxes = {name: color_bounds(rendered, color) for name, color in
                 (("left", "magenta"), ("right", "lime"), ("top", "cyan"), ("bottom", "yellow"))}
        self.assertTrue(all(boxes.values()), (index, boxes))
        self.assertLess(boxes["left"][2], boxes["right"][0], "Left/right identity markers were mirrored or collapsed")
        self.assertLess(boxes["top"][3], boxes["bottom"][1], "Top/bottom markers were inverted")
        with Image.open(self.f.batch / self.f.photo_names[index]) as source:
            oriented = ImageOps.exif_transpose(source)
            source_ratio = oriented.width / oriented.height
        width = boxes["right"][2] - boxes["left"][0]
        height = max(boxes["left"][3], boxes["right"][3]) - min(boxes["left"][1], boxes["right"][1])
        self.assertAlmostEqual(width / height, source_ratio, delta=tolerance, msg=f"Source aspect was stretched at {index}")

    def mockup_arguments(self, operation):
        return ("mockups", operation, BATCH, self.f.candidates[0]["candidate_id"], self.f.template["template_id"])

    def read_only_failure(self):
        before = self.f.files(self.f.v2_root)
        self.f.cli(*self.mockup_arguments("review"), expected=1)
        self.f.cli("status", BATCH, expected=1)
        self.assertEqual(self.f.files(self.f.v2_root), before, "Read operation repaired corrupted authority")

    def test_every_count_six_through_twelve_has_complete_mixed_size_deterministic_renders(self):
        originals = self.f.files(self.f.batch)
        for count in range(6, 13):
            with self.subTest(piece_count=count):
                self.wall(count)
                rendered = self.f.render()
                self.assertEqual(len(rendered["details"]), count)
                self.assertTrue(rendered["provisional"])
                self.assertFalse(rendered["eligible_for_approval"])
                self.assertFalse(rendered["production_ready"])
                self.assertEqual(rendered["new_approvals"], 0)
                full_path = self.f.root / rendered["full_path"]
                with Image.open(full_path) as full:
                    self.assertEqual(full.size, (720, 520))
                    for index, (reference, slot) in enumerate(zip(rendered["details"], self.f.template["layout"]["slots"])):
                        path = self.f.root / reference["path"]
                        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), reference["sha256"])
                        with Image.open(path) as detail:
                            self.assertEqual(max(detail.size), 320)
                            self.assertEqual(detail.getpixel((1, 1)), (36, 43, 37))
                            self.assert_markers(detail, index)
                        box = (60 + slot["x_cm"] * 2, 40 + slot["y_cm"] * 2,
                               60 + (slot["x_cm"] + slot["outer_frame"]["width_cm"]) * 2,
                               40 + (slot["y_cm"] + slot["outer_frame"]["height_cm"]) * 2)
                        self.assert_markers(full.crop(box), index, tolerance=0.08)
                before = self.f.files(Path(full_path).parent)
                repeated = self.f.render()
                self.assertTrue(repeated["idempotent"])
                self.assertEqual(repeated["render_version"], rendered["render_version"])
                self.assertEqual(self.f.files(full_path.parent), before)
        self.assertEqual(self.f.files(self.f.batch), originals)

    def test_planar_perspective_maps_independent_marker_positions_and_preserves_exif_alpha(self):
        self.f.prepare_template(9)
        self.f.template["projection"] = {"kind": "perspective", "quad": [[120, 50], [600, 50], [680, 470], [40, 470]]}
        self.f.submit_template()
        self.f.prepare_candidate()
        rendered = self.f.render()
        record = self.f.read_json(self.f.root / rendered["record_path"])
        projected = record["payload"]["artifacts"]["projected_slots"]

        def project(x_cm, y_cm):
            # Closed-form map for this symmetric trapezoid; independent of the
            # production homography solver and its recorded corner results.
            u, v = x_cm / 300, y_cm / 220
            return ((480 * u - 90 * v + 120) / (1 - 0.25 * v), (302.5 * v + 50) / (1 - 0.25 * v))

        with Image.open(self.f.root / rendered["full_path"]) as full:
            for slot in self.f.template["layout"]["slots"]:
                x, y = slot["x_cm"], slot["y_cm"]
                width, height = slot["outer_frame"]["width_cm"], slot["outer_frame"]["height_cm"]
                expected = [project(*point) for point in ((x, y), (x + width, y), (x + width, y + height), (x, y + height))]
                for actual, wanted in zip(projected[slot["slot_id"]], expected):
                    self.assertAlmostEqual(actual[0], wanted[0], delta=1.2)
                    self.assertAlmostEqual(actual[1], wanted[1], delta=1.2)
            first = self.f.template["layout"]["slots"][0]
            for offset, color in ((5.5, "magenta"), (32.5, "lime")):
                x, y = project(first["x_cm"] + offset, first["y_cm"] + 24)
                self.assertIsNotNone(color_bounds(full.crop((round(x) - 2, round(y) - 2, round(x) + 3, round(y) + 3)), color))
        for index in (2, 3):
            with Image.open(self.f.root / rendered["details"][index]["path"]) as detail:
                self.assert_markers(detail, index)
                if index == 3:
                    self.assertEqual(detail.getpixel((detail.width // 2, detail.height // 2)), (255, 255, 255), "Transparent pixels became opaque black")

    def test_invalid_projection_dimensions_layout_and_resource_limits_publish_no_template(self):
        valid = deepcopy(self.f.prepare_template())
        changes = {
            "crossed_quad": (("projection", "quad"), [[60, 40], [660, 480], [660, 40], [60, 480]]),
            "mirrored_quad": (("projection", "quad"), [[660, 40], [60, 40], [60, 480], [660, 480]]),
            "collinear_quad": (("projection", "quad"), [[60, 40], [160, 40], [260, 40], [360, 40]]),
            "outside_canvas": (("projection", "quad"), [[-1, 40], [660, 40], [660, 480], [60, 480]]),
            "tiny_quad": (("projection", "quad"), [[60, 40], [65, 40], [65, 45], [60, 45]]),
            "nonfinite": (("projection", "quad"), [[float("nan"), 40], [660, 40], [660, 480], [60, 480]]),
            "front_stretch": (("projection", "quad"), [[60, 40], [660, 40], [660, 300], [60, 300]]),
            "oversized_output": (("output", "width_px"), 2401),
            "oversized_pixel_area": (("output",), {"width_px": 2200, "height_px": 2000, "detail_px": 320}),
            "oversized_detail": (("output", "detail_px"), 1601),
            "fractional_pixels": (("output", "width_px"), 720.5),
            "boolean_pixels": (("output", "width_px"), True),
            "negative_shadow": (("finish", "shadow", "blur_px"), -1),
            "five_slots": (("layout", "slots"), valid["layout"]["slots"][:5]),
            "measured_without_evidence": (("layout", "wall"), {"width_cm": 300, "height_cm": 220, "scale": "measured", "evidence": ""}),
        }
        baseline = self.f.files(self.f.v2_root)
        for label, (keys, replacement) in changes.items():
            with self.subTest(invalid=label):
                draft = deepcopy(valid)
                parent = draft
                for key in keys[:-1]:
                    parent = parent[key]
                parent[keys[-1]] = replacement
                path = self.f.root / "invalid-template.json"
                self.f.write_json(path, draft)
                self.f.cli("templates", "submit", BATCH, path.name, expected=1)
                self.assertEqual(self.f.files(self.f.v2_root), baseline)
        for count in (5, 13):
            self.f.cli("templates", "prepare", BATCH, "--count", count, expected=2)
        raster = self.f.root / "oversized-raster.png"
        Image.new("RGB", (1, 1), "white").save(raster)
        header = bytearray(raster.read_bytes())
        header[16:24] = struct.pack(">II", 6001, 4000)
        header[29:33] = struct.pack(">I", zlib.crc32(header[12:29]))
        raster.write_bytes(header)
        oversized = deepcopy(valid)
        oversized["background"]["path"] = raster.name
        self.f.write_json(self.f.root / "invalid-template.json", oversized)
        self.assertIn("24 million", self.f.cli("templates", "submit", BATCH, "invalid-template.json", expected=1))
        self.assertEqual(self.f.files(self.f.v2_root), baseline)

    def test_preview_and_template_approval_cannot_grant_mockup_or_prior_stage_authority(self):
        self.wall()
        preview = self.f.render()
        view = self.f.wall_review("mockups")
        self.assertFalse(view["can_approve"])
        self.f.wall_decide("mockups", view, expected=1)
        template = self.f.wall_review("templates")
        self.assertTrue(template["can_approve"])
        rights = self.f.template["background"]["rights"]
        self.f.template["background"]["rights"] = None
        self.f.submit_template()
        unknown = self.f.wall_review("templates")
        self.assertFalse(unknown["can_approve"])
        self.f.wall_decide("templates", unknown, expected=1)
        self.assertTrue(self.f.render()["provisional"])
        self.f.template["background"]["rights"] = rights
        self.f.submit_template()
        self.f.wall_decide("templates", template, expected=1)
        template = self.f.wall_review("templates")
        self.f.wall_decide("templates", template)
        rerendered = self.f.render()
        self.assertFalse(rerendered["eligible_for_approval"])
        self.assertEqual((self.f.root / preview["full_path"]).read_bytes(), (self.f.root / rerendered["full_path"]).read_bytes())
        self.assertNotEqual(preview["render_version"], rerendered["render_version"])
        status = self.f.command("status", BATCH)
        self.assertEqual(status["source_reviews"]["approved"], 0)
        self.assertEqual(status["product_reviews"]["approved"], 0)
        self.assertEqual(status["creative_reviews"]["approved"], 0)
        self.assertFalse(status["production_ready"])
        self.assertTrue(any("retained as supplied" in issue for issue in rerendered["issues"]))

    def test_approved_master_flow_stale_views_and_reversal_replay_preserve_exact_authority(self):
        self.wall()
        self.f.ready_master_candidate()
        rendered = self.f.render()
        self.assertTrue(rendered["eligible_for_approval"], rendered["issues"])
        original = self.f.wall_review("mockups")
        approved = self.f.wall_decide("mockups", original)
        self.assertTrue(approved["active"])
        self.assertTrue(self.f.wall_decide("mockups", original)["idempotent"])
        self.assertTrue(self.f.readiness()["source_product_ready"])
        arguments = ("readiness", BATCH, self.f.proposal_path.name, "--template-id", self.f.template["template_id"])
        initial = self.f.command(*arguments)
        self.assertTrue(initial["template_mockup_ready"])
        changed = deepcopy(self.f.candidates[0]["proposal"])
        changed["editorial"]["ar"]["body"] += " اختبار لغة مستقل"
        self.f.write_json(self.f.proposal_path, changed)
        edition = self.f.command(*arguments)
        self.assertTrue(edition["template_mockup_ready"])
        self.assertEqual(edition["template_mockup_fingerprints"]["en"], initial["template_mockup_fingerprints"]["en"])
        self.assertNotEqual(edition["template_mockup_fingerprints"]["ar"], initial["template_mockup_fingerprints"]["ar"])
        for stage in ("mockups", "templates"):
            with self.subTest(reversed=stage):
                view = self.f.wall_review(stage)
                decision = self.f.wall_decide(stage, view, "reject", EVIDENCE + " Reversed after exact review.")
                if stage == "mockups":
                    replay = self.f.wall_decide(stage, original)
                    self.assertFalse(replay["active"])
                    self.f.wall_decide(stage, original, evidence=EVIDENCE + " Different stale click.", expected=1)
                current = self.f.wall_review(stage)
                self.assertEqual(current["decision_status"], "rejected")
                self.assertEqual(current["current_decision"]["version"], decision["version"])
        self.assertFalse(self.f.wall_review("mockups")["can_approve"])
        self.assertFalse(self.f.readiness()["production_ready"])

    def test_selected_changes_reversion_and_unselected_language_alias_edits_use_distinct_dependencies(self):
        self.wall()
        self.f.inspect()
        self.f.submit_candidates()
        self.f.wall_decide("templates", self.f.wall_review("templates"))
        initial = self.f.render()
        proposal = self.f.candidates[0]["proposal"]
        proposal["observations"][self.f.identities[11]] += " Unselected metadata."
        proposal["editorial"]["ar"]["body"] += " نص إضافي"
        self.f.submit_candidates()
        renamed = self.f.batch / "renamed-identical-photo.png"
        (self.f.batch / self.f.photo_names[0]).rename(renamed)
        self.f.command("prepare", BATCH)
        unchanged = self.f.render()
        self.assertEqual(unchanged["render_version"], initial["render_version"])
        self.assertEqual(unchanged["render_hash"], initial["render_hash"])
        self.f.observations[self.f.identities[0]]["interpretation"] += " Selected interpretation revised."
        self.f.submit_observations([0])
        self.f.submit_candidates()
        changed = self.f.render()
        self.assertNotEqual(changed["render_version"], initial["render_version"])
        old_template = deepcopy(self.f.template)
        self.f.template["finish"]["mat_color"] = "#eeead1"
        self.f.submit_template()
        changed_finish = self.f.render()
        self.assertNotEqual(changed_finish["render_version"], changed["render_version"])
        self.f.template = old_template
        self.f.submit_template()
        reverted = self.f.render()
        self.assertNotEqual(reverted["render_version"], changed["render_version"])
        self.assertEqual(self.f.wall_review("templates")["decision_status"], "stale")
        # Regression: a stale illustrative render must never inherit a newer
        # template's measured label before the actual artifact is rerendered.
        self.f.template["layout"]["wall"]["scale"] = "measured"
        self.f.template["layout"]["wall"]["evidence"] = EVIDENCE + " Synthetic measurement declaration."
        self.f.submit_template()
        stale = self.f.wall_review("mockups")
        self.assertEqual(stale["scale"], "illustrative")
        self.assertEqual(stale["current_inputs"]["template_content"]["template"]["layout"]["wall"]["scale"], "measured")
        self.assertFalse(stale["can_approve"])

    def test_geometry_mismatch_and_selected_photo_cannot_borrow_master_approval(self):
        self.wall()
        masters = self.f.ready_master_candidate()
        self.assertTrue(self.f.render()["eligible_for_approval"])
        candidate = self.f.candidates[0]
        original = deepcopy(candidate)
        candidate["proposal"]["layout"]["slots"][0]["x_cm"] += 1
        self.f.submit_candidates()
        self.f.cli(*self.mockup_arguments("render"), expected=1)
        self.f.candidates[0] = original
        candidate = self.f.candidates[0]
        assignment = candidate["proposal"]["assignments"][0]
        assignment["source_sha256"] = self.f.identities[0]
        candidate["curation"]["roles"][self.f.identities[0]] = candidate["curation"]["roles"].pop(masters[0])
        self.f.inspect([0])
        self.f.submit_candidates()
        self.f.approve_candidate()
        photo_render = self.f.render()
        self.assertFalse(photo_render["eligible_for_approval"])
        self.assertTrue(any("retained as supplied" in issue for issue in photo_render["issues"]))
        self.f.wall_decide("mockups", self.f.wall_review("mockups"), expected=1)

    def test_input_and_output_links_and_unsafe_html_cannot_escape_the_workspace(self):
        self.f.prepare_template()
        valid = deepcopy(self.f.template)
        outside = self.f.temporary_root / "outside.png"
        Image.new("RGB", (32, 32), "red").save(outside)
        linked = self.f.root / "linked-background.png"
        can_symlink = True
        try:
            linked.symlink_to(outside)
        except (NotImplementedError, OSError):
            can_symlink = False
        paths = ["../outside.png", str(outside)]
        if can_symlink:
            paths.append(linked.name)
        try:
            for path in paths:
                with self.subTest(escape=path):
                    self.f.template = deepcopy(valid)
                    self.f.template["background"]["path"] = path
                    self.f.write_json(self.f.template_path, self.f.template)
                    self.f.cli("templates", "submit", BATCH, self.f.template_path.relative_to(self.f.root), expected=1)
        finally:
            if linked.is_symlink():
                linked.unlink()
        self.f.template = valid
        attack = '<script>alert("SYNTHETIC ONLY")</script> <img src=x onerror="bad()"> اختبار عربي طويل'
        self.f.template["name"] = attack
        self.f.submit_template()
        self.f.prepare_candidate()
        self.f.render()
        for stage in ("templates", "mockups"):
            view = self.f.wall_review(stage)
            html = (self.f.root / view["review_path"]).read_text(encoding="utf-8")
            self.assertNotIn("<script>", html)
            self.assertNotIn('<img src=x', html)
            self.assertIn("&lt;script&gt;", html)
            self.assertIn("اختبار عربي", html)
        originals = outside.read_bytes()
        output = self.f.v2_root / BATCH / "mockups" / "escape-candidate"
        output.parent.mkdir(parents=True, exist_ok=True)
        can_symlink_dir = True
        try:
            output.symlink_to(self.f.temporary_root, target_is_directory=True)
        except (NotImplementedError, OSError):
            can_symlink_dir = False
        try:
            if can_symlink_dir:
                self.f.candidates[0]["candidate_id"] = "escape-candidate"
                self.f.candidates[0]["proposal"]["proposal_id"] = "escape-candidate"
                self.f.submit_candidates()
                self.f.cli(*self.mockup_arguments("render"), expected=1)
                self.assertEqual(outside.read_bytes(), originals)
        finally:
            if output.is_symlink():
                output.unlink()

        if not can_symlink and not can_symlink_dir:
            self.skipTest("Symlink creation unsupported on unprivileged host.")

    def test_missing_tampered_and_rolled_back_render_template_histories_fail_without_read_repair(self):
        template = self.wall()
        initial = self.f.render()
        template_record = self.f.root / template["record_path"]
        render_record = self.f.root / initial["record_path"]
        render_head = render_record.parent.parent / "current.json"
        old_head = render_head.read_bytes()
        self.f.template["finish"]["frame_color"] = "#333333"
        self.f.submit_template()
        latest = self.f.render()
        newest = self.f.root / latest["record_path"]
        for target, replacement in ((template_record, b"{}"), (render_record, None),
                                    (newest, b'{"schema_version":'), (render_head, old_head),
                                    (self.f.root / latest["full_path"], b"broken image"),
                                    (self.f.root / latest["details"][0]["path"], None)):
            with self.subTest(corruption=str(target.relative_to(self.f.root))):
                original = target.read_bytes()
                try:
                    target.unlink() if replacement is None else target.write_bytes(replacement)
                    self.read_only_failure()
                finally:
                    target.write_bytes(original)

    def test_initial_and_later_publication_interruptions_require_exact_current_retry(self):
        self.wall()
        for revision in ("initial", "later"):
            with self.subTest(render_revision=revision):
                if revision == "later":
                    self.f.template["finish"]["frame_color"] = "#444444"
                    self.f.submit_template()
                folder = self.f.v2_root / BATCH / "mockups" / self.f.candidates[0]["candidate_id"] / self.f.template["template_id"]
                head = folder / "current.json"
                arguments = self.mockup_arguments("render")
                old_head = head.read_bytes() if head.exists() else None
                self.f.interrupt_record_write(arguments)
                self.assertEqual(head.read_bytes() if head.exists() else None, old_head)
                self.f.interrupt_head_write(arguments, head)
                before = self.f.files(self.f.v2_root)
                self.f.cli(*self.mockup_arguments("review"), expected=1)
                self.assertEqual(self.f.files(self.f.v2_root), before)
                recovered = self.f.render()
                self.assertTrue((self.f.root / recovered["full_path"]).is_file())
                self.assertTrue(self.f.render()["idempotent"])
        for stage, singular in (("templates", "template"), ("mockups", "mockup")):
            for revision, outcome in (("initial", "request-changes"), ("later", "reject")):
                with self.subTest(decision_stage=stage, decision_revision=revision):
                    view = self.f.wall_review(stage)
                    identifiers = (self.f.template["template_id"],) if stage == "templates" else (self.f.candidates[0]["candidate_id"], self.f.template["template_id"])
                    arguments = (stage, "decide", BATCH, *identifiers, outcome, "--expected-hash", view["review_hash"],
                                 "--reviewer", support.REVIEWER, "--evidence", EVIDENCE)
                    head = self.f.v2_root / BATCH / "wall-decisions" / singular
                    for identifier in identifiers:
                        head /= identifier
                    head /= "current.json"
                    self.f.interrupt_head_write(arguments, head)
                    before = self.f.files(self.f.v2_root)
                    self.f.cli(stage, "review", BATCH, *identifiers, expected=1)
                    self.f.wall_decide(stage, view, outcome, evidence=EVIDENCE + " Different pending request.", expected=1)
                    self.assertEqual(self.f.files(self.f.v2_root), before)
                    committed = self.f.wall_decide(stage, view, outcome)
                    self.assertTrue(committed["active"])
                    self.assertTrue(self.f.wall_decide(stage, view, outcome)["idempotent"])
        self.f.template["template_id"] = "fault-template"
        self.f.template_path = self.f.root / "fault-template.json"
        head = self.f.v2_root / BATCH / "templates" / "fault-template" / "current.json"
        for revision in ("initial", "later"):
            with self.subTest(template_revision=revision):
                self.f.template["name"] += " " + revision
                self.f.write_json(self.f.template_path, self.f.template)
                arguments = ("templates", "submit", BATCH, self.f.template_path.name)
                self.f.interrupt_head_write(arguments, head)
                before = self.f.files(self.f.v2_root)
                self.f.cli("templates", "review", BATCH, "fault-template", expected=1)
                self.assertEqual(self.f.files(self.f.v2_root), before)
                self.f.submit_template()
                self.assertTrue(self.f.submit_template()["idempotent"])


if __name__ == "__main__":
    unittest.main()
