"""CLI integration checks for provisional V2 geometry and dependency contracts."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]


def synthetic_layout(count=3, mixed=False):
    slots = []
    for index in range(count):
        width, height = (20, 30) if mixed and index % 2 else (30, 40)
        slots.append({
            "slot_id": f"slot-{index}", "x_cm": 10 + (index % 4) * 60,
            "y_cm": 10 + (index // 4) * 70,
            "print": {"width_cm": width, "height_cm": height},
            "outer_frame": {"width_cm": width + 4, "height_cm": height + 4},
            "mat_cm": dict.fromkeys(("left", "right", "top", "bottom"), 1),
            "frame_cm": dict.fromkeys(("left", "right", "top", "bottom"), 1)})
    return {"schema_version": 2, "kind": "layout", "layout_id": "synthetic-grid", "version": 1,
            "units": "cm", "coordinate_origin": "top-left", "minimum_gap_cm": 5,
            "wall": {"width_cm": 300, "height_cm": 220, "scale": "illustrative", "evidence": ""},
            "slots": slots}


def synthetic_proposal(count=3, mixed=False):
    layout = synthetic_layout(count, mixed)
    proposal = {"schema_version": 2, "kind": "proposal", "proposal_id": "synthetic-proposal",
                "name": "Synthetic fixture", "rationale": "Test geometry only; not artwork curation",
                "room": "Synthetic test room", "layout": layout, "sources": {}, "products": {},
                "observations": {}, "assignments": [],
                "editorial": {"ar": {"title": "اختبار", "body": "نص تجريبي"},
                              "en": {"title": "Test", "body": "Synthetic fixture only"}}}
    for index in range(count + 1):
        source_hash = hashlib.sha256(f"synthetic artwork {index}".encode()).hexdigest()
        product_id = f"TEST-{index}"
        proposal["sources"][source_hash] = {"sha256": source_hash, "source_kind": "artwork_master",
                                            "review_status": "unreviewed"}
        proposal["products"][product_id] = {
            "product_id": product_id, "verification": "unverified",
            "supported_print_sizes_cm": [{"width_cm": 30, "height_cm": 40},
                                         {"width_cm": 20, "height_cm": 30}],
            "facts": {"name": f"Synthetic product {index}",
                      "url": f"https://framzia.com/product/synthetic-{index}"}}
        proposal["observations"][source_hash] = f"Synthetic observation {index}"
        if index < count:
            proposal["assignments"].append({"slot_id": layout["slots"][index]["slot_id"],
                                             "source_sha256": source_hash, "product_id": product_id,
                                             "presentation": {"fit": "contain", "crop": None}})
    return proposal


def replace_value(document, path, value):
    changed = deepcopy(document)
    target = changed
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return changed


class V2ValidationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="framzia-v2-validation-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def validate(self, document, expected=0):
        path = self.root / "synthetic-artifact.json"
        path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        original = path.read_bytes()
        completed = subprocess.run(
            [sys.executable, str(REPO / "workflow.py"), "--root", str(self.root),
             "v2", "validate", path.name], capture_output=True, text=True, encoding="utf-8", timeout=20)
        output = completed.stdout + completed.stderr
        self.assertEqual(completed.returncode, expected, output)
        self.assertEqual(path.read_bytes(), original, "Validation must preserve the submitted artifact")
        self.assertFalse((self.root / "work").exists(), "Validation must not create workflow state")
        self.assertNotIn("Traceback", output)
        return json.loads(completed.stdout) if expected == 0 else output

    def test_declared_slot_counts_and_mixed_sizes_validate_without_production_approval(self):
        for count in (3, 4, 5, 6, 12):
            with self.subTest(count=count):
                result = self.validate(synthetic_proposal(count, mixed=True))
                self.assertTrue(result["passed"])
                self.assertFalse(result["production_ready"])
                self.assertEqual(result["review_status"], "unreviewed")
                self.assertTrue(result["warnings"], "Unreviewed source and physical facts must stay visible")
                self.assertEqual(set(result["fingerprints"]), {"shared", "ar", "en"})

    def test_invalid_geometry_and_scale_fail_with_useful_messages(self):
        layout = synthetic_layout()
        overflowing_slot = deepcopy(layout["slots"][0])
        overflowing_slot["print"]["width_cm"] = 10 ** 308
        overflowing_slot["outer_frame"]["width_cm"] = 10 ** 308
        overflowing_slot["mat_cm"]["left"] = 10 ** 308
        cases = (
            ("overlap", ("slots", 1, "x_cm"), 15, r"(?i)overlap"),
            ("gap", ("slots", 1, "x_cm"), 46, r"(?i)gap"),
            ("wall_bounds", ("slots", 0, "x_cm"), 290, r"(?i)(wall|bound)"),
            ("negative_width", ("slots", 0, "print", "width_cm"), -30, r"(?i)(width|positive)"),
            ("infinite_width", ("slots", 0, "print", "width_cm"), float("inf"), r"(?i)(width|finite)"),
            ("oversized_integer_width", ("wall", "width_cm"), 10 ** 400, r"(?i)(width|finite|number)"),
            ("overflowing_frame_total", ("slots", 0), overflowing_slot, r"(?i)(frame|total|finite)"),
            ("boolean_width", ("slots", 0, "print", "width_cm"), True, r"(?i)(width|number|numeric)"),
            ("negative_mat", ("slots", 0, "mat_cm", "left"), -1, r"(?i)(mat|left|nonnegative)"),
            ("outer_frame_sum", ("slots", 0, "outer_frame", "width_cm"), 35, r"(?i)(outer|frame|sum)"),
            ("duplicate_slot", ("slots", 1, "slot_id"), "slot-0", r"(?i)(slot|duplicate)"),
            ("measured_without_evidence", ("wall", "scale"), "measured", r"(?i)evidence"),
            ("missing_physical_units", ("units",), "px", r"(?i)(units|cm)"))
        for scenario, path, value, message in cases:
            with self.subTest(scenario=scenario):
                output = self.validate(replace_value(layout, path, value), expected=1)
                self.assertRegex(output, message)
        measured = replace_value(layout, ("wall", "scale"), "measured")
        measured["wall"]["evidence"] = "SYNTHETIC fixture measurement; not a real wall survey"
        self.assertTrue(self.validate(measured)["passed"])

    def test_invalid_assignments_and_unsupported_print_sizes_cannot_validate(self):
        proposal = synthetic_proposal()
        assignments = proposal["assignments"]
        first_hash = assignments[0]["source_sha256"]
        cases = (
            ("missing_assignment", ("assignments",), assignments[:-1], r"(?i)(assign|slot)"),
            ("duplicate_assignment", ("assignments",), assignments + [assignments[0]], r"(?i)(assign|slot)"),
            ("unknown_slot", ("assignments", 0, "slot_id"), "missing", r"(?i)(assign|slot)"),
            ("duplicate_content", ("assignments", 1, "source_sha256"), first_hash, r"(?i)(distinct|duplicate|repeat)"),
            ("unknown_source", ("assignments", 0, "source_sha256"), "0" * 64, r"(?i)source"),
            ("unknown_product", ("assignments", 0, "product_id"), "TEST-MISSING", r"(?i)product"),
            ("unsupported_size", ("products", "TEST-0", "supported_print_sizes_cm"),
             [{"width_cm": 10, "height_cm": 10}], r"(?i)(size|support)"),
            ("invalid_crop", ("assignments", 0, "presentation", "crop"),
             {"units": "normalized", "x": 0.8, "y": 0, "width": 0.5, "height": 1}, r"(?i)crop"))
        for scenario, path, value, message in cases:
            with self.subTest(scenario=scenario):
                output = self.validate(replace_value(proposal, path, value), expected=1)
                self.assertRegex(output, message)

    def test_dependency_changes_affect_only_selected_content_and_the_relevant_language(self):
        proposal = synthetic_proposal()
        original = self.validate(proposal)["fingerprints"]
        selected = proposal["assignments"][0]["source_sha256"]
        unused = next(key for key in proposal["sources"]
                      if key not in {item["source_sha256"] for item in proposal["assignments"]})
        cases = (
            ("unused_observation", ("observations", unused), "Unrelated revised note", set()),
            ("unused_product", ("products", "TEST-3", "facts", "name"), "Unrelated revised name", set()),
            ("unused_source", ("sources", unused, "source_kind"), "product_photo", set()),
            ("assignment_order", ("assignments",), list(reversed(proposal["assignments"])), set()),
            ("optional_source_metadata", ("sources", selected),
             {**proposal["sources"][selected], "width_px": 120, "height_px": 160,
              "media_type": "image/png", "aliases": ["inbox/synthetic/renamed.png"],
              "snapshot": f"work/v2/blobs/{selected}"}, set()),
            ("arabic_wording", ("editorial", "ar", "body"), "نص تجريبي معدل", {"ar"}),
            ("english_wording", ("editorial", "en", "body"), "Revised test wording", {"en"}),
            ("selected_observation", ("observations", selected), "Changed selected observation", {"shared", "ar", "en"}),
            ("selected_product", ("products", "TEST-0", "facts", "name"), "Changed selected fact", {"shared", "ar", "en"}),
            ("selected_source_presentation", ("sources", selected, "source_kind"), "product_photo", {"shared", "ar", "en"}),
            ("selected_content", ("assignments", 0, "source_sha256"), unused, {"shared", "ar", "en"}),
            ("layout_version", ("layout", "version"), 2, {"shared", "ar", "en"}),
            ("crop_intent", ("assignments", 0, "presentation", "crop"),
             {"units": "normalized", "x": 0.1, "y": 0.1, "width": 0.8, "height": 0.8}, {"shared", "ar", "en"}))
        for scenario, path, value, affected in cases:
            with self.subTest(scenario=scenario):
                current = self.validate(replace_value(proposal, path, value))["fingerprints"]
                self.assertEqual({name for name in original if current[name] != original[name]}, affected)

        physical = deepcopy(proposal)
        physical["layout"]["slots"][0]["print"] = {"width_cm": 45, "height_cm": 60}
        physical["layout"]["slots"][0]["outer_frame"] = {"width_cm": 49, "height_cm": 64}
        physical["products"]["TEST-0"]["supported_print_sizes_cm"].append({"width_cm": 45, "height_cm": 60})
        arranged = deepcopy(proposal)
        for field in ("source_sha256", "product_id"):
            arranged["assignments"][0][field], arranged["assignments"][1][field] = (
                arranged["assignments"][1][field], arranged["assignments"][0][field])
        for scenario, changed in (("physical_dimensions", physical), ("arrangement", arranged)):
            with self.subTest(scenario=scenario):
                current = self.validate(changed)["fingerprints"]
                self.assertEqual({name for name in original if current[name] != original[name]}, {"shared", "ar", "en"})

    def test_claimed_source_and_product_verification_cannot_bypass_review_requirements(self):
        proposal = synthetic_proposal()
        selected = proposal["assignments"][0]["source_sha256"]
        for scenario, path, value in (
                ("source_approval", ("sources", selected, "review_status"), "approved"),
                ("product_verification", ("products", "TEST-0", "verification"), "verified")):
            with self.subTest(scenario=scenario):
                output = self.validate(replace_value(proposal, path, value), expected=1)
                self.assertRegex(output, r"(?i)(review|verif|approval)")

    def test_optional_source_metadata_rejects_invalid_dimensions_and_escaping_paths(self):
        proposal = synthetic_proposal()
        selected = proposal["assignments"][0]["source_sha256"]
        proposal["sources"][selected].update({
            "width_px": 120, "height_px": 160, "media_type": "image/png",
            "aliases": ["inbox/synthetic/photo.png"], "snapshot": f"work/v2/blobs/{selected}"})
        self.assertTrue(self.validate(proposal)["passed"])
        cases = (("width_px", False, r"(?i)(width|pixel|integer)"),
                 ("height_px", -1, r"(?i)(height|pixel|integer)"),
                 ("width_px", 1.5, r"(?i)(width|pixel|integer)"),
                 ("media_type", [], r"(?i)(media|text)"),
                 ("aliases", {"filename": "photo.png"}, r"(?i)(alias|list)"),
                 ("aliases", ["../outside/photo.png"], r"(?i)(alias|relative|workspace|path)"),
                 ("snapshot", "../outside/photo.png", r"(?i)(snapshot|relative|workspace|path)"))
        for field, value, message in cases:
            with self.subTest(field=field, value=value):
                output = self.validate(replace_value(proposal, ("sources", selected, field), value), expected=1)
                self.assertRegex(output, message)

    def test_visual_proposals_without_editorial_report_pending_editions(self):
        proposal = synthetic_proposal()
        reference = self.validate(proposal)["fingerprints"]
        for scenario, editions in (("absent", None), ("empty", {}),
                                   ("arabic_only", {"ar": proposal["editorial"]["ar"]}),
                                   ("english_only", {"en": proposal["editorial"]["en"]})):
            with self.subTest(scenario=scenario):
                candidate = deepcopy(proposal)
                if editions is None:
                    candidate.pop("editorial")
                else:
                    candidate["editorial"] = editions

                result = self.validate(candidate)

                present = set(editions or {})
                self.assertTrue(result["passed"])
                self.assertFalse(result["production_ready"])
                self.assertEqual(result["pending_languages"], [language for language in ("ar", "en")
                                                                if language not in present])
                self.assertTrue(result["pending_work"])
                self.assertEqual(result["fingerprints"], {key: reference[key] for key in {"shared"} | present})

    def test_provisional_product_mapping_and_sizes_allow_visual_review_with_blockers(self):
        proposal = synthetic_proposal()
        unmapped = deepcopy(proposal)
        unmapped.pop("editorial")
        unmapped["products"] = {}
        for assignment in unmapped["assignments"]:
            assignment["product_id"] = None
        cases = (("unmapped", unmapped, r"(?i)(mapping|product)"),
                 ("null_sizes", replace_value(proposal, ("products", "TEST-0", "supported_print_sizes_cm"), None),
                  r"(?i)size"),
                 ("unknown_sizes", replace_value(proposal, ("products", "TEST-0", "supported_print_sizes_cm"), []),
                  r"(?i)size"))
        for scenario, candidate, blocker in cases:
            with self.subTest(scenario=scenario):
                result = self.validate(candidate)
                self.assertTrue(result["passed"])
                self.assertFalse(result["production_ready"])
                self.assertRegex(" ".join(result["production_blockers"]), blocker)


if __name__ == "__main__":
    unittest.main()
