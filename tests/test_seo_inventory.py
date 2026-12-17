from pathlib import Path
import tempfile
import unittest

from framzia.seo_inventory import audit_unique_metadata
from framzia.storage import write_json


class MetadataInventoryTests(unittest.TestCase):
    def test_only_current_editions_collide_and_language_pairs_are_not_duplicate_copy(self):
        with tempfile.TemporaryDirectory(prefix="framzia-inventory-test-") as temporary:
            root = Path(temporary)
            batch = root / "work" / "test"
            write_json(batch / "current.json", {"revision": "revision-1"})
            revision = batch / "revision-1"
            write_json(revision / "active_sets.json", ["set-1", "set-2"])
            metadata = {"language": "en", "canonical_url": "https://framzia.com/en/gallery",
                        "seo_title": "A warm gallery wall", "meta_description": "A real styling concept"}
            editions = []
            for set_id in ("set-1", "set-2"):
                folder = revision / "sets" / set_id
                write_json(folder / "current.json", {"proposal_hash": "current-version"})
                edition = folder / "current-version" / "articles" / "en"
                write_json(edition / "metadata.json", metadata)
                editions.append(edition)
                write_json(folder / "old-version" / "articles" / "en" / "metadata.json", metadata)
            findings = audit_unique_metadata(root, editions[0], metadata)
            self.assertEqual(len(findings["errors"]), 1)
            self.assertEqual(len(findings["warnings"]), 2)
            translated = {**metadata, "language": "ar", "canonical_url": "https://framzia.com/ar/gallery"}
            write_json(editions[1] / "metadata.json", translated)
            self.assertEqual(audit_unique_metadata(root, editions[0], metadata), {"errors": [], "warnings": []})
            write_json(editions[1] / "metadata.json", {**translated, "canonical_url": metadata["canonical_url"] + "/"})
            self.assertEqual(len(audit_unique_metadata(root, editions[0], metadata)["errors"]), 1)
