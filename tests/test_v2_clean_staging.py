"""No-clobber source staging, including alias and interrupted-copy boundaries."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from framzia.v2.release import scan_release_files, stage_clean_source


class CleanStagingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='framzia-clean-staging-')
        self.addCleanup(temporary.cleanup)
        self.parent = Path(temporary.name).resolve()
        self.source = self.parent / 'source'
        self.source.mkdir()
        self.readme = self.source / 'README.md'
        self.readme.write_bytes(b'SYNTHETIC ONLY source baseline\n')
        self.destination = self.parent / 'new-clean-copy'

    def test_fresh_copy_verifies_members_and_excludes_private_data(self):
        (self.source / 'OWNER_SETUP_INPUTS.md').write_text('SYNTHETIC ONLY private fixture', encoding='utf-8')
        (self.source / '.env').write_text('SYNTHETIC_ONLY_TOKEN=not-a-secret', encoding='utf-8')
        tools = self.source / 'tools'
        tools.mkdir()
        helper = tools / 'stage_clean_source.py'
        helper.write_bytes(b'# SYNTHETIC ONLY portable helper\n')
        (tools / 'credentials.json').write_text('{"SYNTHETIC_ONLY":"private fixture"}', encoding='utf-8')
        stage_clean_source(self.destination, self.source)
        receipt = json.loads((self.destination / 'clean_source_staging_receipt.json').read_text(encoding='utf-8'))
        self.assertEqual(receipt['manifest'], {name: {
            'size': len(path.read_bytes()), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
            for name, path in (('README.md', self.readme), ('tools/stage_clean_source.py', helper))})
        self.assertEqual((self.destination / 'README.md').read_bytes(), self.readme.read_bytes())
        self.assertFalse((self.destination / '.env').exists())
        self.assertFalse((self.destination / 'OWNER_SETUP_INPUTS.md').exists())
        self.assertFalse((self.destination / 'tools/credentials.json').exists())

    def test_release_inventory_does_not_visit_excluded_runtime_trees(self):
        for relative in ('.tmp/historical-copy', 'inbox/owner-images', 'framzia/__pycache__', 'tests/.venv'):
            folder = self.source / relative
            folder.mkdir(parents=True)
            (folder / 'README.md').write_bytes(b'SYNTHETIC ONLY excluded data')
        public = self.source / 'framzia/public.py'
        public.write_bytes(b'# SYNTHETIC ONLY public source\n')
        original_scan = os.scandir
        def source_only_scan(path):
            parts = Path(path).relative_to(self.source).parts
            self.assertFalse(any(part in ('.tmp', 'inbox', '__pycache__', '.venv') for part in parts))
            return original_scan(path)
        with patch('os.scandir', side_effect=source_only_scan):
            inventory = scan_release_files(self.source)
        self.assertEqual(set(inventory), {'README.md', 'framzia/public.py'})

    def test_missing_empty_or_hardlinked_source_never_creates_destination(self):
        with self.assertRaises(ValueError):
            stage_clean_source(self.destination, self.parent / 'missing')
        self.assertFalse(self.destination.exists())
        self.readme.unlink()
        with self.assertRaises(ValueError):
            stage_clean_source(self.destination, self.source)
        self.assertFalse(self.destination.exists())
        sentinel = self.parent / 'outside-sentinel'
        sentinel.write_bytes(b'SYNTHETIC ONLY outside source')
        os.link(sentinel, self.readme)
        with self.assertRaises(ValueError):
            stage_clean_source(self.destination, self.source)
        self.assertFalse(self.destination.exists())
        self.assertEqual(sentinel.read_bytes(), b'SYNTHETIC ONLY outside source')

    def test_existing_ancestor_descendant_and_unrelated_destinations_preserve_sentinels(self):
        other = self.parent / 'unrelated'
        other.mkdir()
        sentinel = other / 'user-data.txt'
        sentinel.write_bytes(b'SYNTHETIC ONLY unrelated user data')
        for destination in (self.parent, self.source, self.source / 'nested', other):
            with self.subTest(destination=destination):
                with self.assertRaises(ValueError):
                    stage_clean_source(destination, self.source)
                self.assertEqual(sentinel.read_bytes(), b'SYNTHETIC ONLY unrelated user data')
                self.assertEqual(self.readme.read_bytes(), b'SYNTHETIC ONLY source baseline\n')
        self.assertFalse((self.source / 'nested').exists())

    def test_concurrent_destination_member_is_not_overwritten_or_certified(self):
        original_open = Path.open
        target = self.destination / 'README.md'
        def competing_creation(path, mode='r', *args, **kwargs):
            if path == target and mode == 'xb':
                with original_open(path, 'wb') as stream:
                    stream.write(b'SYNTHETIC ONLY competing writer')
            return original_open(path, mode, *args, **kwargs)
        with patch.object(Path, 'open', competing_creation):
            with self.assertRaises(FileExistsError):
                stage_clean_source(self.destination, self.source)
        self.assertEqual(target.read_bytes(), b'SYNTHETIC ONLY competing writer')
        self.assertFalse((self.destination / 'clean_source_staging_receipt.json').exists())

    def test_source_change_during_copy_never_receives_success_receipt(self):
        original_open = Path.open
        def changed_source(path, mode='r', *args, **kwargs):
            # The scanner hashes first. Change bytes only at the subsequent copy open.
            if path == self.readme and mode == 'rb':
                with original_open(path, 'wb') as stream:
                    stream.write(b'SYNTHETIC ONLY modified source\n')
            return original_open(path, mode, *args, **kwargs)
        with patch.object(Path, 'open', changed_source):
            with self.assertRaises(ValueError):
                stage_clean_source(self.destination, self.source)
        self.assertFalse((self.destination / 'clean_source_staging_receipt.json').exists())

    def test_dangling_destination_and_source_alias_links_are_refused(self):
        missing_target = self.parent / 'must-not-be-created'
        try:
            self.destination.symlink_to(missing_target, target_is_directory=True)
        except OSError as error:
            self.skipTest(f'Host cannot create required alias-link fixture: {error}')
        with self.assertRaises(ValueError):
            stage_clean_source(self.destination, self.source)
        self.assertTrue(self.destination.is_symlink())
        self.assertFalse(missing_target.exists())
        alias = self.parent / 'source-alias'
        alias.symlink_to(self.source, target_is_directory=True)
        with self.assertRaises(ValueError):
            stage_clean_source(self.parent / 'another-copy', alias)
        self.assertFalse((self.parent / 'another-copy').exists())


if __name__ == '__main__':
    unittest.main()
