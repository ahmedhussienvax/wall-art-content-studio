"""Actual filesystem mutations must invalidate lightweight overview hints."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from framzia.v2.automation_config import default_config
from framzia.v2.automation_plan import automation_overview
from framzia.v2.store import update_document


class OverviewRefreshTests(unittest.TestCase):
    def test_storage_growth_and_configuration_changes_invalidate_runtime_display(self):
        with tempfile.TemporaryDirectory(prefix='framzia-overview-') as temporary:
            root = Path(temporary)
            config = default_config()
            config['limits']['max_storage_bytes'] = 4096
            update_document(root, Path('automation/config.json'), config)
            before = automation_overview(root)
            self.assertFalse(any('Stored-work allowance exhausted' in issue for issue in before['runtime']['issues']))
            padding = root / 'work/v2/automation/synthetic-storage.bin'
            padding.write_bytes(b'SYNTHETIC ONLY' * 400)
            grown = automation_overview(root)
            self.assertTrue(any('Stored-work allowance exhausted' in issue for issue in grown['runtime']['issues']))
            changed = deepcopy(config)
            changed['limits']['max_storage_bytes'] = 8192
            changed['limits']['max_total_calls'] = 3
            update_document(root, Path('automation/config.json'), changed)
            refreshed = automation_overview(root)
            self.assertFalse(any('Stored-work allowance exhausted' in issue for issue in refreshed['runtime']['issues']))
            self.assertEqual(refreshed['runtime']['limits']['max_total_calls'], 3)
            self.assertNotEqual(before['runtime']['config_fingerprint'], refreshed['runtime']['config_fingerprint'])
            self.assertFalse(refreshed['runtime']['ready'])

    def test_selected_draft_changes_advance_hint_without_changing_production_authority(self):
        with tempfile.TemporaryDirectory(prefix='framzia-overview-draft-') as temporary:
            root = Path(temporary)
            before = automation_overview(root)
            update_document(root, Path('Batch_A/product-facts.draft.json'), {'synthetic_only': 'initial'})
            first = automation_overview(root)
            # No selected inbox batch is invented by the presence of a draft.
            self.assertEqual(first['batches'], [])
            self.assertEqual(first['detail_revision'], before['detail_revision'])
            (root / 'inbox/Batch_A').mkdir(parents=True)
            selected = automation_overview(root, 'Batch_A')
            update_document(root, Path('Batch_A/product-facts.draft.json'), {'synthetic_only': 'external edit'})
            edited = automation_overview(root, 'Batch_A')
            self.assertNotEqual(selected['detail_revision'], edited['detail_revision'])
            self.assertFalse(edited['production_ready'])
            self.assertFalse(edited['batches'][0]['marked_complete'])

    def test_actual_restore_marker_invalidates_cached_runtime_diagnostics(self):
        import json
        with tempfile.TemporaryDirectory(prefix='framzia-overview-restore-') as temporary:
            root = Path(temporary)
            before = automation_overview(root)
            self.assertFalse(any('Restore is incomplete' in issue for issue in before['runtime']['issues']))
            marker = root / '.tmp/framzia-restore.json'
            marker.parent.mkdir(parents=True)
            marker.write_text(json.dumps({'schema_version': 2, 'kind': 'restore-boundary',
                'restore_id': 'a' * 32, 'manifest_hash': 'b' * 64, 'requires_fresh_probe': True}), encoding='utf-8')
            restored = automation_overview(root)
            self.assertTrue(any('Restore is incomplete' in issue for issue in restored['runtime']['issues']))
            self.assertFalse(restored['runtime']['ready'])


if __name__ == '__main__':
    unittest.main()
