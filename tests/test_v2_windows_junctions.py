"""Actual unprivileged Windows junction boundaries in owned disposable roots."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from PIL import Image

from framzia.v2.editor_reads import editor_bytes
from framzia.v2.registry import prepare
from framzia.v2.release import scan_release_files, stage_clean_source
from framzia.v2.safe_io import recover_coherent_draft_state, safe_report_destination
from framzia.v2.sources import sources
from framzia.v2.store import output_path, rooted_path
from stage6_support import ReviewHTTP


@unittest.skipUnless(os.name == 'nt', 'Windows junction capability is verified on Windows.')
class WindowsJunctionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='framzia-windows-junctions-')
        self.addCleanup(temporary.cleanup)
        self.parent = Path(temporary.name).resolve()
        self.root = self.parent / 'workspace'
        self.root.mkdir()
        self.outside = self.parent / 'outside-fixture'
        self.outside.mkdir()
        Image.new('RGB', (60, 80), 'teal').save(self.outside / 'SYNTHETIC_ONLY.png')
        (self.outside / 'article.md').write_text('SYNTHETIC ONLY outside body', encoding='utf-8')
        (self.outside / 'metadata.json').write_text(json.dumps({'title': 'SYNTHETIC ONLY outside metadata'}), encoding='utf-8')
        (self.outside / 'README.md').write_text('SYNTHETIC ONLY outside source', encoding='utf-8')
        self.before = self.outside_bytes()

    def outside_bytes(self):
        return {str(path.relative_to(self.outside)): path.read_bytes()
                for path in self.outside.rglob('*') if path.is_file()}

    def junction(self, relative):
        link = self.root / relative
        self.assertTrue(link.absolute().is_relative_to(self.root))
        self.assertTrue(self.outside.absolute().is_relative_to(self.parent))
        link.parent.mkdir(parents=True, exist_ok=True)
        created = subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(link), str(self.outside)],
                                 capture_output=True, text=True, timeout=10)
        self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
        self.assertTrue(link.is_junction())
        self.assertEqual(link.resolve(), self.outside)
        self.addCleanup(self.remove_junction, link)
        return link

    def remove_junction(self, link):
        if link.is_junction():
            self.assertEqual(link.resolve(), self.outside)
            os.rmdir(link)  # Remove this junction entry only; never recurse into its target.

    def tearDown(self):
        self.assertEqual(self.outside_bytes(), self.before)

    def test_source_master_and_output_registry_junctions_are_refused(self):
        batch = self.root / 'inbox/SyntheticJunction'
        batch.mkdir(parents=True)
        Image.new('RGB', (80, 100), 'navy').save(batch / 'photo.png')
        prepare(self.root, 'SyntheticJunction')
        self.junction('masters')
        with self.assertRaises(ValueError):
            sources(self.root, 'SyntheticJunction', 'masters')
        self.junction('work/v2/SyntheticJunction/decisions')
        with self.assertRaises(ValueError):
            output_path(self.root, 'SyntheticJunction/decisions/current.json')

    def test_draft_recovery_record_reads_and_export_destinations_refuse_junctions(self):
        folder = self.junction('work/v2/SyntheticJunction/articles/c/t/drafts/en')
        with self.assertRaises(ValueError):
            recover_coherent_draft_state(folder)
        records = self.junction('work/v2/SyntheticJunction/records')
        with self.assertRaises(ValueError):
            editor_bytes(self.root, (records / 'metadata.json').relative_to(self.root))
        self.junction('exports/SyntheticJunction')
        with self.assertRaises(ValueError):
            rooted_path(self.root, 'exports/SyntheticJunction/article.md')

    def test_actual_provisional_http_route_refuses_junction_media(self):
        self.junction('work/v2/.tmp/provisional')
        client = ReviewHTTP(self.root)
        try:
            status, _, response = client.request('GET', '/provisional/SYNTHETIC_ONLY.png')
            self.assertIn(status, (400, 404), response)
        finally:
            client.close()

    def test_report_staging_and_release_inventory_refuse_junction_aliases(self):
        reports = self.junction('.tmp/reports')
        with self.assertRaises(ValueError):
            safe_report_destination(self.root, reports / 'report.json')
        self.junction('docs')
        self.assertEqual(scan_release_files(self.root), {})
        destination = self.parent / 'destination-alias'
        created = subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(destination), str(self.outside)],
                                 capture_output=True, text=True, timeout=10)
        self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
        self.addCleanup(self.remove_junction, destination)
        with self.assertRaises(ValueError):
            stage_clean_source(destination / 'must-not-be-created', self.root)
        self.assertFalse((self.outside / 'must-not-be-created').exists())


if __name__ == '__main__':
    unittest.main()
