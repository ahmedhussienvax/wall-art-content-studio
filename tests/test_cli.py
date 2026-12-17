import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_editorial import prepare_editorial_fixture


class SeoCliTests(unittest.TestCase):
    def test_cli_audit_review_preview_and_export_preserve_bilingual_approval_gate(self):
        with tempfile.TemporaryDirectory(prefix="framzia-cli-test-") as temporary:
            root = Path(temporary)
            prepare_editorial_fixture(root)
            command = [sys.executable, "-B", str(Path(__file__).resolve().parents[1] / "workflow.py"), "--root", str(root)]

            def run(*arguments, expected=0):
                completed = subprocess.run([*command, *arguments], capture_output=True, text=True, encoding="utf-8", timeout=30)
                self.assertEqual(completed.returncode, expected, completed.stdout + completed.stderr)
                return completed.stdout

            audit = json.loads(run("seo", "set", "synthetic", "set-001"))
            self.assertTrue(audit["passed"])
            self.assertEqual(set(audit["articles"]), {"ar", "en"})
            for language in ("en", "ar"):
                if language == "ar":
                    run("export", "synthetic", "set-001", expected=1)
                review = json.loads(run("review", "synthetic", "set-001", "article", "--language", language))
                run("approve", "synthetic", "set-001", "article", "--language", language,
                    "--expected-hash", review["content_hash"], "--reviewer", "TEST FIXTURE",
                    "--evidence", "Synthetic CLI regression approval only")
            preview = json.loads(run("preview", "synthetic", "set-001", "--language", "ar"))
            self.assertIn("noindex", Path(preview["preview_path"]).read_text(encoding="utf-8"))
            exported = json.loads(run("export", "synthetic", "set-001"))
            self.assertTrue((Path(exported["export_path"]) / "manifest.json").is_file())
