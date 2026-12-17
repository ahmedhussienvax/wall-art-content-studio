"""Real diagnostics, admission and retained subprocess usage in the local browser."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import sys
from unittest.mock import patch

from framzia.v2 import automation_worker
from framzia.v2.automation_config import default_config, usage_totals
from framzia.v2.automation_store import enqueue, job_record
from framzia.v2.diagnostics import format_diagnostic_summary, run_diagnostics
from framzia.v2.store import output_path, update_document


def browser_json(case, path, payload=None):
    return case.page.evaluate('''async ({path,payload}) => {
        const response = await fetch(path, payload === null ? {} : {method:'POST',
          headers:{'Content-Type':'application/json','X-Framzia-Token':window.__framzia.state.csrf},
          body:JSON.stringify(payload)});
        return {status:response.status,body:await response.json()};
    }''', {'path': path, 'payload': payload})


def b19(case, tracker):
    tracker.start('B19')
    root = case.root
    native = root / 'synthetic-native' / ('opencode.exe' if sys.platform == 'win32' else 'opencode')
    native.parent.mkdir()
    shutil.copy2(sys.executable, native)
    native_bytes = native.read_bytes()
    base = default_config()
    base.update(enabled=True, model='synthetic/fixture', executable=str(native), usage_policy='calls-only')
    base['limits'].update(max_total_calls=3, timeout_seconds=10, retry_backoff_seconds=0)
    observations = []
    def progress(label, phase):
        with (case.case_output / 'policy-progress.jsonl').open('a', encoding='utf-8') as log:
            log.write(json.dumps({'condition': label, 'phase': phase}) + '\n')
    def configure(config):
        update_document(root, Path('automation/config.json'), config)
    def refuse(label, config, expected):
        progress(label, 'starting')
        configure(config)
        queued = enqueue(root, {'schema_version': 2, 'kind': 'automation-job-spec', 'batch': case.batch,
            'task': 'candidates', 'inputs': {'context': {'synthetic_only': True, 'case': label}},
            'limits': {'timeout_seconds': 10, 'max_total_calls': 3}}, default_config()['limits'])
        before = usage_totals(root)
        case.go_to_view('setup')
        with case.page.expect_response(lambda response: '/api/diagnostics?' in response.url) as response_info:
            case.page.click('#refresh-diagnostics')
        response = response_info.value
        case.assertEqual(response.status, 200)
        diagnostic = response.json()
        case.assertEqual(diagnostic['configuration']['config'], config, 'This diagnostics response must bind the current condition configuration')
        progress(label, 'diagnostics-received')
        case.assertFalse(diagnostic['ready'], label)
        case.assertTrue(any(expected in issue.lower() for issue in diagnostic['all_issues']), (label, diagnostic['all_issues']))
        for blocker in diagnostic['blockers']:
            case.assertTrue(all(blocker.get(field) for field in ('diagnostic_code', 'stage', 'actor', 'remedy')))
        case.page.wait_for_function("messages => messages.every(text => document.getElementById('setup-actionable-issues').textContent.includes(text))",
                                    arg=[blocker['message'] for blocker in diagnostic['blockers']])
        displayed = case.page.locator('#setup-actionable-issues').text_content()
        for blocker in diagnostic['blockers']:
            binding = f'{blocker["diagnostic_code"]} · {blocker["stage"]} · {blocker["actor"]}'
            row = case.page.locator('#setup-actionable-issues .action-item').filter(has_text=binding).filter(has_text=blocker['message']).filter(has_text=blocker['remedy'])
            case.assertEqual(row.count(), 1)
            case.assertIn(blocker['message'], row.text_content())
            case.assertIn(blocker['remedy'], row.text_content())
        summary = format_diagnostic_summary(diagnostic)
        case.assertIn(diagnostic['blockers'][-1]['diagnostic_code'], summary)
        with patch('framzia.v2.automation_runtime.native_command', side_effect=AssertionError('Blocked runtime must not launch any child')):
            attempted = browser_json(case, '/api/action', {'action': 'run-once'})
        case.assertEqual(attempted['status'], 200, attempted)
        persisted = job_record(root, queued['job_id'])
        case.assertEqual(persisted['state'], 'needs-input', (label, attempted))
        case.assertEqual(persisted['attempts'], [])
        case.assertEqual(usage_totals(root), before)
        progress(label, 'admission-refusal-persisted-without-call')
        observations.append({'case': label, 'diagnostics': diagnostic, 'admission': attempted,
            'job_id': queued['job_id'], 'state': persisted['state'], 'usage_before': before, 'usage_after': usage_totals(root)})
    disabled = deepcopy(base); disabled['enabled'] = False
    refuse('disabled', disabled, 'disabled')
    refuse('absent-probe', base, 'absent')
    missing = deepcopy(base); missing['executable'] = str(root / 'missing-native' / native.name)
    refuse('missing-executable', missing, 'unavailable')
    configure(base)
    runtime = Path(__file__).with_name('stage6_runtime_fixture.py')
    original_token = automation_worker.secrets.token_hex
    def synthetic_probe(mode):
        with patch('framzia.v2.automation_runtime.native_command', return_value=[sys.executable, '-B', str(runtime)]), \
             patch.object(automation_worker.secrets, 'token_hex', side_effect=lambda width=None: '12ab34cd' if width == 4 else original_token(width)), \
             patch.dict('os.environ', {'FRAMZIA_SYNTHETIC_MODE': mode}):
            return automation_worker.probe_runtime(root)
    failed = synthetic_probe('malformed')
    case.assertFalse(failed['passed'])
    refuse('failed-probe', base, 'failed')
    configure(base)
    passed = synthetic_probe('success')
    case.assertTrue(passed['passed'], passed)
    healthy = run_diagnostics(root, case.batch)
    case.assertTrue(healthy['probe_and_restore']['ready'], healthy)
    changed = deepcopy(base); changed['model'] = 'synthetic/changed-model'
    refuse('stale-configuration-probe', changed, 'different configuration')
    configure(base)
    native.write_bytes(native_bytes + b'\nSYNTHETIC ONLY changed executable identity\n')
    refuse('stale-executable-probe', base, 'executable changed')
    native.write_bytes(native_bytes)
    cost = deepcopy(base); cost.update(usage_policy='reported-cost', max_reported_cost_usd=.001)
    refuse('reported-cost-exhausted', cost, 'cost allowance exhausted')
    storage = deepcopy(base); storage['limits']['max_storage_bytes'] = 4096
    refuse('storage-exhausted', storage, 'storage allowance exhausted')
    marker = root / '.tmp/framzia-restore.json'
    marker.parent.mkdir(exist_ok=True)
    marker.write_text(json.dumps({'schema_version': 2, 'kind': 'restore-boundary', 'restore_id': 'a' * 32,
        'manifest_hash': 'b' * 64, 'requires_fresh_probe': True}), encoding='utf-8')
    refuse('incomplete-restore', base, 'incomplete')
    marker.unlink()
    configure(base)
    unknown = synthetic_probe('no-usage')
    case.assertTrue(unknown['passed'])
    case.assertEqual(usage_totals(root)['calls'], 3)
    refuse('three-call-allowance-exhausted', base, 'call allowance exhausted')
    unavailable = deepcopy(base); unavailable.update(usage_policy='reported-cost', max_reported_cost_usd=1)
    refuse('unavailable-provider-cost', unavailable, 'did not report cost')
    report_path = case.case_output / 'policy-matrix.json'
    report_path.write_text(json.dumps({'synthetic_only': True, 'probe_failed': failed, 'probe_passed': passed,
        'probe_without_usage': unknown, 'conditions': observations}, indent=2), encoding='utf-8')
    tracker.record('disabled_runtime_diagnosed', True, evidence=str(report_path) + '#disabled')
    tracker.record('missing_probe_diagnosed', True, evidence=str(report_path) + '#absent-probe')
    tracker.record('reported_cost_missing_blocks_admission', True, evidence=str(report_path) + '#unavailable-provider-cost')
    tracker.record('doctor_summary_matches_ui', True, evidence=str(report_path) + '#all-conditions-code-actor-remedy-and-independent-job-records')
    tracker.record('visible_actor_stage_agreement', True, evidence=str(report_path) + '#exact-visible-code-stage-actor-message-remedy-rows')
    tracker.finish('B19', viewports=['1440x900'], languages=['ltr'], details={
        'conditions_executed': [row['case'] for row in observations], 'actual_retained_calls': usage_totals(root)['calls'],
        'no_live_provider': True, 'report': str(report_path)})
