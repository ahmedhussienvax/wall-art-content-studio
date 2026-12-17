"""Canonical facts editing preserves measured evidence and refuses lost updates."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from framzia.v2.automation_server import apply_action
from framzia.v2.blockers import ConflictError, InvalidInputError
from framzia.v2.facts import current_facts, prepare_facts
from framzia.v2.registry import prepare
from framzia.v2.store import output_path, read_document


class FactsEditorTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='framzia-facts-editor-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.batch = 'SyntheticFacts'
        inbox = self.root / 'inbox' / self.batch
        inbox.mkdir(parents=True)
        Image.new('RGB', (80, 100), 'teal').save(inbox / 'SYNTHETIC_ONLY.png')
        prepare(self.root, self.batch)
        prepared = prepare_facts(self.root, self.batch)
        self.identity = prepared['products'][0]['identity']
        self.selected = {'batch': self.batch, 'identity': self.identity}
        self.measurements = [{'print': {'width_cm': 30, 'height_cm': 40},
            'outer_frame': {'width_cm': 38, 'height_cm': 48},
            'mat_cm': dict.fromkeys(('left', 'right', 'top', 'bottom'), 2),
            'frame_cm': dict.fromkeys(('left', 'right', 'top', 'bottom'), 2)}]
        self.evidence = {group: {'text': 'SYNTHETIC ONLY measured fixture', 'observed_at': '2026-10-26'}
                         for group in ('identity', 'destination', 'print_sizes', 'physical', 'artist')}
        self.complete = {'product_id': 'synthetic-only', 'name': 'SYNTHETIC ONLY artwork',
            'url': 'https://framzia.com/products/synthetic-only',
            'supported_print_sizes_cm': [{'width_cm': 30, 'height_cm': 40}],
            'physical_variants': self.measurements, 'optional_facts': {'artist': 'SYNTHETIC ONLY'},
            'evidence': self.evidence}
        initial = self.action('get-product-facts')
        self.saved = self.action('save-product-facts', facts=self.complete, expected_revision=initial['revision'])

    def action(self, action, **extra):
        return apply_action(self.root, {'action': action, **self.selected, **extra})

    def test_partial_name_edit_preserves_measured_variants_evidence_and_submission(self):
        saved = self.action('save-product-facts', facts={'name': 'SYNTHETIC ONLY renamed'},
                            expected_revision=self.saved['revision'])
        reloaded = self.action('get-product-facts')
        self.assertEqual(reloaded['facts']['physical_variants'], self.measurements)
        self.assertEqual(reloaded['facts']['evidence'], self.evidence)
        self.assertEqual(reloaded['facts']['optional_facts'], self.complete['optional_facts'])
        self.assertTrue(self.action('validate-product-facts')['valid'])
        apply_action(self.root, {'action': 'submit-product-facts', 'batch': self.batch,
                                'expected_revision': saved['revision']})
        _, current = current_facts(self.root, self.batch, self.identity)
        self.assertEqual(current['facts'], reloaded['facts'])

    def test_invalid_structured_fields_leave_exact_canonical_bytes_unchanged(self):
        path = output_path(self.root, Path(self.batch) / 'product-facts.draft.json')
        before = path.read_bytes()
        for change in ({'physical_variants': {}}, {'supported_print_sizes_cm': [[True, 40]]},
                       {'evidence': {'inspection': {'note': 'invalid legacy shape'}}},
                       {'optional_facts': {'materials': None}}, {'source_sha256': 'f' * 64}):
            with self.subTest(change=change):
                with self.assertRaises((ValueError, InvalidInputError)):
                    self.action('save-product-facts', facts=change, expected_revision=self.saved['revision'])
                self.assertEqual(path.read_bytes(), before)

    def test_two_same_revision_saves_cannot_both_commit(self):
        def save_name(name):
            try:
                return self.action('save-product-facts', facts={'name': name},
                                   expected_revision=self.saved['revision'])
            except ConflictError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(save_name, ['SYNTHETIC ONLY A', 'SYNTHETIC ONLY B']))
        self.assertEqual(sum(result is not None for result in results), 1)
        winner = next(result for result in results if result is not None)
        self.assertEqual(self.action('get-product-facts')['facts'], winner['facts'])
        attempts = list(output_path(self.root, Path('.tmp/attempted')).glob('*.json'))
        self.assertEqual(len(attempts), 1)
        attempted = read_document(attempts[0])['payload']['facts']['name']
        self.assertNotEqual(attempted, winner['facts']['name'])

    def test_validation_identifies_missing_physical_evidence_without_mutating_draft(self):
        changed = self.action('save-product-facts', facts={'physical_variants': [], 'evidence': {}},
                              expected_revision=self.saved['revision'])
        path = output_path(self.root, Path(self.batch) / 'product-facts.draft.json')
        before = path.read_bytes()
        result = self.action('validate-product-facts')
        self.assertFalse(result['valid'])
        self.assertEqual(result['revision'], changed['revision'])
        self.assertTrue(any('physical' in issue.lower() for issue in result['issues']))
        self.assertEqual(path.read_bytes(), before)


class SourceEditorValidationTests(unittest.TestCase):
    def test_initial_editor_seeds_all_reviewed_pairs_without_writes_and_preserves_unedited_pair(self):
        from framzia.v2.sources import sources
        with tempfile.TemporaryDirectory(prefix='framzia-source-fallback-') as temporary:
            root = Path(temporary)
            batch = 'SyntheticPairs'
            photos = root / 'inbox' / batch
            masters = root / 'alternate_masters'
            photos.mkdir(parents=True)
            masters.mkdir()
            for index, color in enumerate(('teal', 'navy')):
                Image.new('RGB', (80, 100), color).save(photos / f'SYNTHETIC-{index}.png')
                Image.new('RGB', (160, 200), color).save(masters / f'SYNTHETIC-{index}.png')
            prepare(root, batch)
            sources(root, batch, masters.name)
            before = {str(path.relative_to(root)): path.read_bytes() for path in root.rglob('*') if path.is_file()}
            loaded = apply_action(root, {'action': 'get-source-draft', 'batch': batch})
            self.assertEqual(loaded['revision'], '0' * 64)
            self.assertEqual(len(loaded['draft']['mappings']), 2)
            self.assertEqual(before, {str(path.relative_to(root)): path.read_bytes() for path in root.rglob('*') if path.is_file()})
            untouched = dict(loaded['draft']['mappings'][1])
            loaded['draft']['mappings'][0]['evidence'] = 'SYNTHETIC ONLY revised source note'
            saved = apply_action(root, {'action': 'save-source-draft', 'batch': batch,
                'expected_revision': loaded['revision'], 'mappings': loaded['draft']['mappings']})
            reloaded = apply_action(root, {'action': 'get-source-draft', 'batch': batch})
            self.assertEqual(reloaded['draft']['mappings'][1], untouched)
            self.assertEqual(reloaded['draft']['masters'], masters.name)
            submitted = apply_action(root, {'action': 'submit-source-mapping', 'batch': batch,
                                           'expected_revision': saved['revision']})
            self.assertTrue(submitted['submitted'])
            pairs = read_document(output_path(root, Path(batch) / 'source-pairs.submitted.json'))['pairs']
            self.assertEqual(len(pairs), 2)
            self.assertIn(untouched, pairs)

    def test_validation_rejects_changed_linked_or_foreign_images_without_publishing(self):
        import hashlib
        import os
        with tempfile.TemporaryDirectory(prefix='framzia-source-validation-') as temporary:
            root = Path(temporary)
            batch = 'SyntheticSources'
            inbox = root / 'inbox' / batch
            masters = root / 'masters'
            inbox.mkdir(parents=True)
            masters.mkdir()
            photo = inbox / 'SYNTHETIC_ONLY.png'
            master = masters / photo.name
            Image.new('RGB', (80, 100), 'teal').save(photo)
            Image.new('RGB', (160, 200), 'teal').save(master)
            prepare(root, batch)
            mapping = {'photo': photo.relative_to(root).as_posix(), 'master': master.relative_to(root).as_posix(),
                       'photo_sha256': hashlib.sha256(photo.read_bytes()).hexdigest()}
            revision = '0' * 64
            def save(row):
                nonlocal revision
                result = apply_action(root, {'action': 'save-source-draft', 'batch': batch,
                    'mappings': [row], 'expected_revision': revision})
                revision = result['revision']
            save(mapping)
            canonical = output_path(root, Path(batch) / 'source-mapping.draft.json')
            before = canonical.read_bytes()
            self.assertTrue(apply_action(root, {'action': 'validate-source-mapping', 'batch': batch})['valid'])
            self.assertEqual(canonical.read_bytes(), before)
            self.assertFalse(output_path(root, Path(batch) / 'source-pairs.submitted.json').exists())
            save({**mapping, 'photo_sha256': 'f' * 64})
            self.assertFalse(apply_action(root, {'action': 'validate-source-mapping', 'batch': batch})['valid'])
            save(mapping)
            sentinel = root / 'SYNTHETIC_OUTSIDE_MASTER.png'
            master.rename(sentinel)
            os.link(sentinel, master)
            original = sentinel.read_bytes()
            self.assertFalse(apply_action(root, {'action': 'validate-source-mapping', 'batch': batch})['valid'])
            self.assertEqual(sentinel.read_bytes(), original)
            self.assertFalse(output_path(root, Path(batch) / 'source-pairs.submitted.json').exists())


if __name__ == '__main__':
    unittest.main()
