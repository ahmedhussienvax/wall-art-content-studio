"""Unit tests for template validation, visual matrix, and provisional render (Task I07)."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from framzia.v2.wall_geometry import output_resolution_warnings, validate_template_draft
from framzia.v2.wall_templates import example_layout, provisional_render, template_matrix


class V2TemplateQATests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="framzia-template-qa-")
        self.root = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_synthetic_matrix_all_counts_6_to_12_valid(self):
        matrix = template_matrix(self.root, "Batch_001")
        self.assertEqual(len(matrix), 7)
        for count in range(6, 13):
            self.assertIn(count, matrix)
            self.assertTrue(matrix[count]["valid"], f"Count {count} failed: {matrix[count]['issues']}")
            self.assertEqual(matrix[count]["slots"], count)
            self.assertEqual(matrix[count]["issues"], [])

    def test_geometry_validation_and_resolution_warnings(self):
        layout = example_layout(6)
        scale = min(1280 / layout["wall"]["width_cm"], 860 / layout["wall"]["height_cm"])
        wall_width, wall_height = layout["wall"]["width_cm"] * scale, layout["wall"]["height_cm"] * scale
        left, top = (1440 - wall_width) / 2, 100 + (860 - wall_height) / 2

        valid_draft = {
            "schema_version": 2, "kind": "wall-template", "template_id": "test-6",
            "name": "Test template", "layout": layout,
            "background": {
                "path": "test.png",
                "origin": "origin", "rights": "rights", "evidence": "evidence"
            },
            "projection": {
                "kind": "front-facing",
                "quad": [[left, top], [left + wall_width, top],
                         [left + wall_width, top + wall_height], [left, top + wall_height]]
            },
            "finish": {
                "frame_color": "#302d29", "mat_color": "#f4f0e6",
                "shadow": {"offset_x_px": 5, "offset_y_px": 6, "blur_px": 4, "opacity": 0.22}
            },
            "output": {"width_px": 1440, "height_px": 1080, "detail_px": 1000}
        }

        val = validate_template_draft(valid_draft)
        self.assertTrue(val["valid"])

        # Small print size triggers resolution warning
        small_draft = deepcopy(valid_draft)
        small_draft["output"]["width_px"] = 300
        small_draft["output"]["height_px"] = 300
        # Scale down projection quad to fit in 300x300
        small_draft["projection"]["quad"] = [[20, 20], [200, 20], [200, 200], [20, 200]]
        warnings = output_resolution_warnings(small_draft)
        self.assertTrue(len(warnings) > 0)

        # Invalid slot count triggers validation error
        invalid_draft = deepcopy(valid_draft)
        invalid_draft["layout"]["slots"] = invalid_draft["layout"]["slots"][:4]  # only 4 slots
        val_inv = validate_template_draft(invalid_draft)
        self.assertFalse(val_inv["valid"])


if __name__ == "__main__":
    unittest.main()
