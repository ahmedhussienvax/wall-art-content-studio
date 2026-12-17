"""Unit tests for review filtering, search, and ergonomics (Tasks I05 and I06)."""
import unittest

from framzia.v2.automation_review import matches_review_filter


class V2ReviewFiltersTests(unittest.TestCase):
    def setUp(self):
        self.reviews = [
            {
                "selection": {"batch": "Batch_001", "stage": "source", "identity": "abc123456789"},
                "title": "photo-01.jpg",
                "stage": "source",
                "decision_status": "pending",
                "can_approve": False,
                "issues": ["No matching clean master found."],
                "product_id": "PRD-001",
            },
            {
                "selection": {"batch": "Batch_001", "stage": "source", "identity": "def123456789"},
                "title": "photo-02.jpg",
                "stage": "source",
                "decision_status": "unsuitable",
                "can_approve": False,
                "issues": ["unsuitable: photo and master have identical content"],
                "product_id": "PRD-002",
            },
            {
                "selection": {"batch": "Batch_001", "stage": "product", "identity": "abc123456789"},
                "title": "PRD-001 facts",
                "stage": "product",
                "decision_status": "ready",
                "can_approve": True,
                "issues": [],
                "product_id": "PRD-001",
            },
            {
                "selection": {"batch": "Batch_001", "stage": "creative", "candidate_id": "cand-01"},
                "title": "Serene Landscape Composition",
                "stage": "creative",
                "decision_status": "approved",
                "can_approve": True,
                "issues": [],
            },
            {
                "selection": {"batch": "Batch_001", "stage": "article", "candidate_id": "cand-01", "template_id": "t-01", "language": "ar"},
                "title": "تنسيق فني متكامل",
                "stage": "article",
                "decision_status": "pending",
                "can_approve": False,
                "issues": ["Incomplete Arabic translation"],
            },
        ]

    def test_filter_by_stage(self):
        sources = [r for r in self.reviews if matches_review_filter(r, stage="source")]
        self.assertEqual(len(sources), 2)
        self.assertTrue(all(r["stage"] == "source" for r in sources))

        articles = [r for r in self.reviews if matches_review_filter(r, stage="article")]
        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0]["stage"], "article")

    def test_filter_by_status(self):
        ready = [r for r in self.reviews if matches_review_filter(r, status_filter="ready")]
        self.assertEqual(len(ready), 2)
        self.assertTrue(all(r["can_approve"] for r in ready))

        unsuitable = [r for r in self.reviews if matches_review_filter(r, status_filter="unsuitable")]
        self.assertEqual(len(unsuitable), 1)
        self.assertEqual(unsuitable[0]["title"], "photo-02.jpg")

        approved = [r for r in self.reviews if matches_review_filter(r, status_filter="approved")]
        self.assertEqual(len(approved), 1)
        self.assertEqual(approved[0]["title"], "Serene Landscape Composition")

    def test_search_by_query(self):
        # Search by product ID
        prd1 = [r for r in self.reviews if matches_review_filter(r, search="PRD-001")]
        self.assertEqual(len(prd1), 2)

        # Search by identity prefix
        id_search = [r for r in self.reviews if matches_review_filter(r, search="def123")]
        self.assertEqual(len(id_search), 1)
        self.assertEqual(id_search[0]["title"], "photo-02.jpg")

        # Search by Arabic title
        ar_search = [r for r in self.reviews if matches_review_filter(r, search="تنسيق")]
        self.assertEqual(len(ar_search), 1)
        self.assertEqual(ar_search[0]["title"], "تنسيق فني متكامل")

    def test_combined_filter(self):
        combined = [r for r in self.reviews if matches_review_filter(r, stage="source", status_filter="unsuitable", search="photo-02")]
        self.assertEqual(len(combined), 1)

        none = [r for r in self.reviews if matches_review_filter(r, stage="creative", status_filter="ready", search="nonexistent")]
        self.assertEqual(len(none), 0)


if __name__ == "__main__":
    unittest.main()
