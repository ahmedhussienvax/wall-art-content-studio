"""Unit tests for editorial topics register and conflict detection (Task I08)."""
from pathlib import Path
import tempfile
import unittest

from framzia.v2.topic_index import detect_topic_conflicts, parse_topics, tokenize_intent


class V2EditorialTopicsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="framzia-topics-test-")
        self.root = Path(self.temp_dir.name)
        (self.root / "work").mkdir(parents=True)
        self.sample_topics = """# Article topic register

## Batch_001

### set-001
- **Intent**: Styling a warm architectural terracotta gallery wall for modern living rooms and entryways in Egypt
- **Working Title (AR)**: ثلاثية الأقواس الترابية الدافئة لغرف المعيشة العصرية
- **Working Title (EN)**: Warm Terracotta Arches Triptych for Modern Living Rooms
- **AR Draft**: `work/Batch_001/sets/set-001/articles/ar/article.md`
- **EN Draft**: `work/Batch_001/sets/set-001/articles/en/article.md`

### set-002
- **Intent**: Styling a Bauhaus-inspired Constructivist gallery quad for modern offices and living rooms in Egypt
- **Working Title (AR)**: رباعية الإيقاع البنائي للمكاتب وغرف المعيشة العصرية
- **Working Title (EN)**: Constructivist Rhythm Quad for Modern Living Rooms and Offices
- **AR Draft**: `work/Batch_001/sets/set-002/articles/ar/article.md`
- **EN Draft**: `work/Batch_001/sets/set-002/articles/en/article.md`
"""
        (self.root / "work" / "TOPICS.md").write_text(self.sample_topics, encoding="utf-8")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_parse_topics(self):
        topics = parse_topics(self.root)
        self.assertEqual(len(topics), 2)
        self.assertEqual(topics[0]["set_id"], "set-001")
        self.assertEqual(topics[0]["batch"], "Batch_001")
        self.assertIn("terracotta", topics[0]["intent"].lower())
        self.assertEqual(topics[1]["set_id"], "set-002")

    def test_tokenize_intent(self):
        tokens = tokenize_intent("Styling a warm architectural terracotta gallery wall")
        self.assertIn("warm", tokens)
        self.assertIn("architectural", tokens)
        self.assertIn("terracotta", tokens)
        self.assertNotIn("a", tokens)  # stop word
        self.assertNotIn("styling", tokens)  # generic decor boilerplate stop word

    def test_detect_topic_conflicts(self):
        # Very similar to set-001
        conflicts = detect_topic_conflicts(
            self.root,
            "Styling an architectural terracotta gallery for modern living rooms in Egypt",
            current_set_id=None,
            threshold=0.45,
        )
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]["set_id"], "set-001")
        self.assertIn("terracotta", conflicts[0]["shared_keywords"])

        # Same set_id ignored
        self_conflicts = detect_topic_conflicts(
            self.root,
            "Styling an architectural terracotta gallery for modern living rooms in Egypt",
            current_set_id="set-001",
            threshold=0.45,
        )
        self.assertEqual(len(self_conflicts), 0)

        # Unrelated topic produces no conflicts
        distinct = detect_topic_conflicts(
            self.root,
            "Oceanic deep blue watercolor for serene bathrooms",
            threshold=0.45,
        )
        self.assertEqual(len(distinct), 0)


if __name__ == "__main__":
    unittest.main()
