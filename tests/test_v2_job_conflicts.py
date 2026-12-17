"""Bounded, read-only local conflict comparison retains both exact versions."""
from pathlib import Path
import hashlib
import http.client
import os
import tempfile
import unittest

from framzia.storage import digest_json
from framzia.v2.automation_apply import preserve_conflict_record
from framzia.v2.automation_config import default_config
from framzia.v2.automation_server import apply_action
from framzia.v2.automation_store import enqueue, transition
from framzia.v2.job_conflicts import MAX_CONFLICT_BYTES
from framzia.v2.store import immutable_bytes, json_bytes
from stage6_support import ReviewHTTP


class JobConflictTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='framzia-job-compare-')
        self.addCleanup(temporary.cleanup)
        self.parent = Path(temporary.name)
        self.root = self.parent / 'workspace'
        self.root.mkdir()
        self.batch = 'SyntheticCompare'
        spec = {'schema_version': 2, 'kind': 'automation-job-spec', 'batch': self.batch,
                'task': 'visual-check', 'inputs': {'targets': {}, 'context': {}},
                'input_fingerprint': 'a' * 64, 'runtime_fingerprint': 'b' * 64,
                'limits': {'timeout_seconds': 10, 'max_total_calls': 1}}
        self.job = enqueue(self.root, spec, default_config()['limits'])
        payload = {'summary': 'SYNTHETIC ONLY incoming review', 'issues': [],
                   'refinement': 'SYNTHETIC ONLY proposed correction'}
        self.draft = {'schema_version': 2, 'kind': 'automation-draft', 'job_id': self.job['job_id'],
                      'task': spec['task'], 'input_fingerprint': spec['input_fingerprint'], 'payload': payload}
        relative = Path('automation/jobs') / self.job['job_id'] / 'result.json'
        immutable_bytes(self.root, relative, json_bytes({'draft': self.draft, 'usage': None}))
        preserve_conflict_record(self.root, self.job, self.draft, 'SYNTHETIC ONLY external draft change')
        self.job = transition(self.root, self.job, 'running')
        self.job = transition(self.root, self.job, 'needs-input')
        self.target = self.root / 'work/v2' / self.batch / 'automation-drafts' / (self.job['job_id'] + '.json')
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b'SYNTHETIC ONLY current human draft')
        self.request = {'action': 'get-job-conflict', 'batch': self.batch, 'job_id': self.job['job_id']}

    def test_http_comparison_contains_exact_both_versions_and_changes_no_records(self):
        before = {str(path.relative_to(self.root)): path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        client = ReviewHTTP(self.root)
        try:
            status, _, response = client.request('POST', '/api/action', self.request)
            self.assertEqual(status, 200, response)
            result = response['result']
            self.assertEqual(result['job_id'], self.job['job_id'])
            self.assertEqual(result['incoming_draft_fingerprint'], digest_json(self.draft))
            self.assertEqual(result['targets'][0]['current']['text'], self.target.read_text(encoding='utf-8'))
            self.assertEqual(result['targets'][0]['current']['sha256'], hashlib.sha256(self.target.read_bytes()).hexdigest())
            self.assertIn(self.draft['payload']['summary'], result['targets'][0]['incoming']['text'])
            self.assertFalse(result['targets'][0]['incoming']['truncated'])
            status, _, _ = client.request('POST', '/api/action', {**self.request, 'batch': 'OtherSynthetic'})
            self.assertEqual(status, 400)
        finally:
            client.close()
        after = {str(path.relative_to(self.root)): path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        self.assertEqual(after, before)

    def test_outside_link_and_oversized_current_target_are_refused_without_modification(self):
        self.target.unlink()
        sentinel = self.parent / 'outside-sentinel'
        sentinel.write_bytes(b'SYNTHETIC ONLY outside target')
        os.link(sentinel, self.target)
        with self.assertRaises(ValueError):
            apply_action(self.root, self.request)
        self.assertEqual(sentinel.read_bytes(), b'SYNTHETIC ONLY outside target')
        self.target.unlink()
        with self.target.open('wb') as stream:
            stream.truncate(MAX_CONFLICT_BYTES + 1)
        with self.assertRaises(ValueError):
            apply_action(self.root, self.request)
        self.assertEqual(self.target.stat().st_size, MAX_CONFLICT_BYTES + 1)

    def test_http_refusals_supply_stable_diagnostic_and_remedy_fields(self):
        client = ReviewHTTP(self.root)
        try:
            requests = [
                ('POST', '/api/action', {'action': 'unknown-action'}, None, 400, 'INVALID_INPUT'),
                ('GET', '/api/status?unknown=1', None, None, 400, 'INVALID_REQUEST'),
                ('GET', '/missing-resource', None, None, 404, 'NOT_FOUND'),
                ('POST', '/api/action', self.request, {'Origin': 'https://outside.invalid'}, 403, 'FORBIDDEN'),
                ('POST', '/api/action', {'action': 'get-job-conflict', 'batch': self.batch}, None, 400, 'INVALID_INPUT'),
            ]
            for method, path, payload, headers, expected_status, expected_code in requests:
                with self.subTest(status=expected_status, code=expected_code):
                    status, _, document = client.request(method, path, payload, headers)
                    self.assertEqual(status, expected_status, document)
                    self.assertEqual(document['diagnostic_code'], expected_code)
                    for field in ('stage', 'actor', 'category', 'remedy', 'next_action'):
                        self.assertTrue(document[field], (field, document))
        finally:
            client.close()

    def test_idle_http_client_pools_cannot_exhaust_active_request_slots(self):
        server = ReviewHTTP(self.root)
        clients = []
        try:
            for _ in range(24):
                client = http.client.HTTPConnection('127.0.0.1', server.port, timeout=5)
                clients.append(client)
                client.request('GET', '/api/session', headers={'Origin': server.origin})
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                response.read()
                self.assertTrue(response.will_close, 'Completed local responses must release the bounded active slot.')
        finally:
            for client in clients:
                client.close()
            server.close()


if __name__ == '__main__':
    unittest.main()
