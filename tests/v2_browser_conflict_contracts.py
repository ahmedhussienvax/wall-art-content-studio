"""Real-browser editor ownership, delayed-response and restart acceptance paths."""
from contextlib import contextmanager
import hashlib
import json
import threading
import time
from urllib.parse import urlsplit

from framzia.storage import digest_json
from framzia.v2.automation_server import LocalReviewServer
from framzia.v2.automation_store import job_record, jobs, process_exists, transition
from framzia.v2.store import json_bytes, read_document

from v2_browser_contracts import action_click, article_selection, open_selection
from worker_identity import worker_tree_identity


def _checkpoint(case, message):
    with (case.case_output / 'progress.log').open('a', encoding='utf-8') as log:
        log.write(f'{time.monotonic():.3f} {message}\n')


@contextmanager
def _page(case, page):
    original = case.page
    case.page = page
    try:
        yield
    finally:
        case.page = original


def _wait(case, predicate, label, timeout=15):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError(f'Observable condition not reached: {label}')
        case.page.wait_for_timeout(20)


def _history_bytes(case):
    return {str(path.relative_to(case.root)): path.read_bytes()
            for path in (case.root / 'work/v2').rglob('*.json') if 'decisions' in path.parts}


def _select_reconnected_batch(case):
    case.page.wait_for_function('() => window.__framzia && !window.__framzia.state.refreshing')
    if case.page.locator('#batch-select').input_value() != case.batch:
        case.page.select_option('#batch-select', case.batch)
        case.page.wait_for_function('(batch) => window.__framzia.state.batch === batch && !window.__framzia.state.refreshing', arg=case.batch)
    case.assertEqual(case.page.locator('#batch-select').input_value(), case.batch)


def _api_action(page, payload):
    return page.evaluate('''async payload => {
        const response = await fetch('/api/action', {method: 'POST',
          headers: {'Content-Type': 'application/json', 'X-Framzia-Token': window.__framzia.state.csrf},
          body: JSON.stringify(payload)});
        return {status: response.status, body: await response.json()};
    }''', payload)


def _editor_conflicts(case):
    case.go_to_view('reviews')
    selections = case.page.evaluate('() => window.__framzia.state.reviews.map(item => item.selection)')
    definitions = [
        ('source', '#source-notes-input', '#save-source-btn', 'save-source-draft', 'get-source-draft'),
        ('product', '#facts-title-input', '#save-facts-btn', 'save-product-facts', 'get-product-facts'),
        ('template', '#tmpl-frame-color', '#save-template-btn', 'save-template-draft', 'get-template-authoring'),
        ('article-ar', '#article-title-input', '#save-article-draft-btn', 'save-article-draft', 'get-article-draft'),
        ('article-en', '#article-title-input', '#save-article-draft-btn', 'save-article-draft', 'get-article-draft'),
    ]
    observations = []
    other_context = case.browser.new_context(viewport={'width': 1440, 'height': 900})
    case.addCleanup(other_context.close)
    other_context.route('**/*', lambda route: route.continue_() if route.request.url.startswith('http://127.0.0.1:') else route.abort())
    second = other_context.new_page()
    for index, (name, field, button, save_action, load_action) in enumerate(definitions):
        _checkpoint(case, 'opening first editor ' + name)
        selection = (article_selection(case, name.split('-')[1]) if name.startswith('article-')
                     else next(value for value in selections if value['stage'] == name))
        with case.page.expect_response(lambda response: response.url.endswith('/api/action') and
                response.request.post_data_json.get('action') == load_action) as loaded:
            open_selection(case, selection)
        case.assertEqual(loaded.value.status, 200, loaded.value.text())
        case.page.wait_for_function('() => window.__framzia.state.pending === 0')
        case.page.wait_for_selector(field + ':not([disabled])')
        if name.startswith('article-'):
            case.assertEqual(case.page.locator('#article-editor-section').get_attribute('dir'), 'rtl' if name.endswith('-ar') else 'ltr')
        other_context.tracing.start(screenshots=True, snapshots=True, sources=True)
        try:
            _checkpoint(case, 'opening foreign editor ' + name)
            with _page(case, second):
                if index == 0:
                    case.go_to_view('reviews')
                with second.expect_response(lambda response: response.url.endswith('/api/action') and
                        response.request.post_data_json.get('action') == 'acquire-draft-lease') as lease:
                    open_selection(case, selection)
                case.assertEqual(lease.value.status, 409, lease.value.text())
                lease_error = lease.value.json()
            first_value = '#345678' if name == 'template' else f'SYNTHETIC ONLY {name} owner-A'
            _checkpoint(case, 'saving first editor ' + name)
            case.page.fill(field, first_value)
            saved = action_click(case, button, save_action)
            case.assertRegex(saved['revision'], '^[a-f0-9]{64}$')
            with _page(case, second):
                if second.locator(button).is_enabled():
                    second.fill(field, '#876543' if name == 'template' else f'SYNTHETIC ONLY {name} rejected-B')
                    refused = action_click(case, button, save_action, expected=409)
                    case.assertTrue(second.locator('#notice').is_visible())
                else:
                    # Editors with a failed lease remain read-only by design.
                    case.assertTrue(second.locator(button).is_disabled())
                    case.assertTrue(second.locator(field).is_disabled())
                    refused = {'lease_refusal': lease_error, 'save_disabled': True,
                               'controls_read_only': second.locator(field).is_disabled()}
            canonical = loaded.value.json().get('result', loaded.value.json())
            request = {'action': load_action, 'batch': case.batch}
            if name == 'product':
                request['identity'] = selection['identity']
            if name == 'template':
                request['template_id'] = selection['template_id']
            if name.startswith('article-'):
                request.update({key: value for key, value in selection.items() if key != 'stage'})
            persisted = _api_action(case.page, request)
            case.assertEqual(persisted['status'], 200, persisted)
            result = persisted['body'].get('result', persisted['body'])
            case.assertEqual(result['revision'], saved['revision'])
            observations.append({'editor': name, 'selection': selection, 'saved_revision': saved['revision'],
                                 'lease_status': lease.value.status, 'foreign_save': refused,
                                 'canonical_after': result, 'loaded_before': canonical})
        finally:
            second.screenshot(path=str(case.case_output / f'{name}-foreign-editor.png'), full_page=True)
            other_context.tracing.stop(path=str(case.case_output / f'{name}-foreign-editor-trace.zip'))
    other_context.close()
    # Setup uses the same expected-revision save boundary, including two tabs.
    case.go_to_view('setup')
    _checkpoint(case, 'setup conflict')
    case.page.wait_for_function('(batch) => Boolean(window.__framzia.getBatchSetupData(batch).savedFingerprint)', arg=case.batch)
    second_context = case.browser.new_context(viewport={'width': 1440, 'height': 900})
    second_context.tracing.start(screenshots=True, snapshots=True, sources=True)
    second = second_context.new_page()
    try:
        with _page(case, second):
            case.go_to_view('setup')
            second.wait_for_function('(batch) => Boolean(window.__framzia.getBatchSetupData(batch).savedFingerprint)', arg=case.batch)
        case.page.fill('#cfg-model', 'synthetic/owner-A')
        saved = action_click(case, '#save-setup-draft-btn', 'save-setup-draft')
        with _page(case, second):
            second.fill('#cfg-model', 'synthetic/rejected-B')
            refused = action_click(case, '#save-setup-draft-btn', 'save-setup-draft', expected=409)
            case.assertEqual(second.locator('#cfg-model').input_value(), 'synthetic/rejected-B')
        from framzia.v2.owner_setup import load_setup_draft
        case.assertEqual(load_setup_draft(case.root, case.batch)['runtime']['model'], 'synthetic/owner-A')
        observations.append({'editor': 'setup', 'saved': saved, 'refused': refused})
    finally:
        second.screenshot(path=str(case.case_output / 'setup-foreign-editor.png'), full_page=True)
        second_context.tracing.stop(path=str(case.case_output / 'setup-foreign-editor-trace.zip'))
        second_context.close()
    return observations


def _worker_conflict(case):
    """Hold the deterministic native subprocess, externally edit, inspect retained result and resume."""
    import stage6_support
    runtime = stage6_support.AutomationFixture()
    runtime.root, runtime.batch = case.root, case.fixture.batch
    runtime.control = case.root / 'B12-synthetic-control'
    runtime.control.mkdir()
    worker = None
    try:
        _checkpoint(case, 'worker deterministic admission')
        # Existing case fixture queue entries are prerequisites, not executable jobs.
        for existing in jobs(case.root):
            if existing['state'] not in ('completed', 'failed', 'cancelled'):
                transition(case.root, existing, 'cancelled', {'message': 'SYNTHETIC ONLY B12 fixture isolation'})
        runtime.admit(timeout_seconds=120)
        case.fixture.inspect()
        case.fixture.write_json(case.root / 'B12-layout.json', case.fixture.template['layout'])
        case.fixture.write_json(case.root / 'B12-selection.json', {
            'layout_path': 'B12-layout.json', 'candidate_ids': ['B12-synthetic-candidate'],
            'template_id': None, 'identities': case.fixture.identities[6:12]})
        runtime.automation('select', case.batch, 'B12-selection.json')
        runtime.automation('complete', case.batch)
        planned = runtime.automation('plan', case.batch)
        candidate_jobs = [job for job in planned['jobs'] if job['kind'] == 'candidates']
        case.assertEqual(len(candidate_jobs), 1, planned)
        job_id = candidate_jobs[0]['job_id']
        # Plan may also request other missing observations. They are separate inputs.
        for other in jobs(case.root):
            if other['job_id'] != job_id and other['state'] == 'queued':
                transition(case.root, other, 'cancelled', {'message': 'SYNTHETIC ONLY B12 selected job isolation'})
        spec = read_document(case.root / 'work/v2/automation/jobs' / job_id / 'spec.json')
        payload = stage6_support.candidate_payload(spec)
        case.assertEqual(spec['inputs']['context']['approved_product_bindings'], {})
        payload_path = case.root / 'B12-synthetic-result.json'
        case.fixture.write_json(payload_path, payload)
        target_relative, original_fingerprint = next(iter(spec['inputs']['targets'].items()))
        target = case.root / target_relative
        original_bytes = target.read_bytes() if target.is_file() else None
        worker = runtime.start_worker(mode='barrier', payload=payload_path)
        _checkpoint(case, 'worker started; awaiting native barrier')
        invocation = read_document(runtime.started()[0])
        live_job = job_record(case.root, job_id)
        case.assertEqual(live_job['state'], 'running')
        ownership = worker_tree_identity(worker, live_job['lease'], invocation)
        (case.case_output / 'worker-process-identity.json').write_text(json.dumps(ownership, indent=2), encoding='utf-8')
        case.go_to_view('queue')
        live_refusal = action_click(case, f'.job[data-job-id="{job_id}"] button[data-action="recover"]', 'recover', expected=409)
        case.assertEqual(job_record(case.root, job_id)['lease'], live_job['lease'])
        case.assertEqual(job_record(case.root, job_id)['state'], 'running')
        for pid in ownership['owned_pids']:
            case.assertTrue(process_exists(pid), f'Expected exact owned process to be live: {pid}')
        case.assertEqual(len(list(runtime.control.glob('started-*.json'))), 1)
        external = b'{"SYNTHETIC ONLY external edit":"preserve exact bytes"}\n'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(external)
        (runtime.control / 'release').write_text('SYNTHETIC ONLY release observed subprocess', encoding='utf-8')
        stdout, stderr = worker.communicate(timeout=45)
        (case.case_output / 'worker-conflict-stdout.log').write_text(stdout, encoding='utf-8')
        (case.case_output / 'worker-conflict-stderr.log').write_text(stderr, encoding='utf-8')
        case.assertEqual(worker.returncode, 0, stdout + stderr)
        _wait(case, lambda: not any(process_exists(pid) for pid in ownership['owned_pids']), 'owned conflict worker tree exited')
        job = job_record(case.root, job_id)
        case.assertEqual(job['state'], 'needs-input', job)
        case.assertEqual(target.read_bytes(), external)
        folder = case.root / 'work/v2/automation/jobs' / job_id
        retained = read_document(folder / 'result.json')
        conflict = read_document(folder / 'apply-conflict.json')
        case.assertEqual(retained['draft']['payload'], payload)
        case.assertEqual(conflict['retained_draft'], retained['draft'])
        calls_before = sorted(path.name for path in runtime.control.glob('started-*.json'))
        case.assertEqual(len(calls_before), 1)
        case.go_to_view('queue')
        _checkpoint(case, 'worker conflict visible; explicit reconciliation')
        row = case.page.locator(f'.job[data-job-id="{job_id}"]')
        case.assertEqual(row.count(), 1)
        case.assertIn('Concurrent', row.text_content())
        comparison = action_click(case, f'button[data-conflict-job="{job_id}"]', 'get-job-conflict')
        case.assertTrue(comparison['available'], comparison)
        case.assertEqual(comparison['job_id'], job_id)
        case.assertEqual(comparison['incoming_draft_fingerprint'], digest_json(retained['draft']))
        case.assertEqual(len(comparison['targets']), 1)
        target_projection = comparison['targets'][0]
        case.assertEqual(target_projection['path'], target_relative)
        case.assertEqual(target_projection['current']['sha256'], hashlib.sha256(external).hexdigest())
        case.assertEqual(target_projection['incoming']['sha256'], hashlib.sha256(json_bytes(payload)).hexdigest())
        panel = case.page.locator(f'.job-conflict-panel[data-job-id="{job_id}"][data-ready="true"]')
        panel.wait_for(state='visible')
        case.assertEqual(panel.locator('.retained-current-target').text_content(), external.decode('utf-8'))
        case.assertEqual(json.loads(panel.locator('.retained-incoming-target').text_content()), payload)
        case.assertEqual(json.loads(panel.locator('.retained-incoming-payload').text_content()), payload)
        case.assertIn(hashlib.sha256(external).hexdigest(), panel.text_content())
        case.assertIn(hashlib.sha256(json_bytes(payload)).hexdigest(), panel.text_content())
        case.assertEqual(target.read_bytes(), external, 'Read-only comparison must not reconcile or overwrite either draft')
        case.assertEqual(read_document(folder / 'result.json'), retained)
        retained_panel = panel.element_handle()
        with case.page.expect_response(lambda response: '/api/overview?' in response.url) as polled:
            case.page.evaluate('() => window.__framzia.pollOverview()')
        case.assertEqual(polled.value.status, 200)
        case.assertEqual(polled.value.json()['batch'], case.batch)
        still_visible = retained_panel.evaluate('(node) => node.isConnected && !node.hidden')
        case.assertTrue(still_visible, 'Routine overview tick must preserve the open read-only comparison node')
        case.assertEqual(panel.locator('.retained-current-target').text_content(), external.decode('utf-8'))
        case.assertEqual(json.loads(panel.locator('.retained-incoming-target').text_content()), payload)
        case.assertIn(hashlib.sha256(external).hexdigest(), panel.text_content())
        case.assertIn(hashlib.sha256(json_bytes(payload)).hexdigest(), panel.text_content())
        retained_panel.dispose()
        comparison['observed_poll_retained_panel'] = {'batch': polled.value.json()['batch'], 'same_node_visible': still_visible}
        (case.case_output / 'visible-conflict-comparison.json').write_text(json.dumps(comparison, indent=2), encoding='utf-8')
        case.page.screenshot(path=str(case.case_output / 'worker-conflict.png'), full_page=True)
        # Explicit reconciliation retains both copies before restoring the exact
        # queued target version. This is not a silent overwrite or changed job.
        (case.case_output / 'external-editor-retained.json').write_bytes(external)
        (case.case_output / 'incoming-runtime-retained.json').write_text(json.dumps(retained, indent=2), encoding='utf-8')
        if original_bytes is None:
            target.unlink()
        else:
            target.write_bytes(original_bytes)
        action_click(case, f'.job[data-job-id="{job_id}"] button[data-action="resume"]', 'resume')
        completed = runtime.automation('run-once', synthetic=True, payload=payload_path)
        case.assertEqual(completed['jobs'][0]['job_id'], job_id, completed)
        case.assertEqual(completed['jobs'][0]['state'], 'needs-review', completed)
        case.assertEqual(sorted(path.name for path in runtime.control.glob('started-*.json')), calls_before)
        resumed = job_record(case.root, job_id)
        case.assertEqual(len(resumed['attempts']), len(job['attempts']))
        case.assertEqual(read_document(target), payload)
        case.assertTrue((folder / 'applied.json').is_file())
        case.go_to_view('queue')
        case.assertEqual(case.page.locator(f'.job[data-job-id="{job_id}"] .job-title .badge').text_content(), 'Needs review')
        return {'job_id': job_id, 'conflict': conflict, 'external_sha256': hashlib.sha256(external).hexdigest(),
                'live_worker_refusal': live_refusal, 'live_lease_preserved': live_job['lease'],
                'process_identity': ownership,
                'processes_alive_after': {str(pid): process_exists(pid) for pid in ownership['owned_pids']},
                'visible_comparison': comparison,
                'result_sha256': hashlib.sha256((folder / 'result.json').read_bytes()).hexdigest(),
                'queued_target_fingerprint': original_fingerprint, 'calls_before': calls_before,
                'calls_after': sorted(path.name for path in runtime.control.glob('started-*.json')),
                'attempts_before': len(job['attempts']), 'attempts_after': len(resumed['attempts']),
                'resumed_job': resumed}
    finally:
        if worker is not None:
            runtime.stop_worker(worker)
        runtime.doCleanups()


def b12(case, tracker):
    tracker.start('B12')
    conflicts = _editor_conflicts(case)
    worker = _worker_conflict(case)
    evidence = {'editors': conflicts, 'worker': worker}
    (case.case_output / 'editor-worker-conflicts.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
    tracker.record('foreign_lease_collision_refused', True, evidence=json.dumps(conflicts))
    tracker.record('human_and_incoming_bytes_retained', True, evidence=json.dumps(worker))
    tracker.record('reconciliation_visible', True, evidence=json.dumps({'job': worker['job_id'], 'final_state': worker['resumed_job']['state'], 'retained_files': ['external-editor-retained.json', 'incoming-runtime-retained.json']}))
    tracker.finish('B12', viewports=['1440x900'], languages=['rtl', 'ltr'])


class _HeldResponse:
    def __init__(self, case, pattern, predicate):
        self.case, self.pattern, self.predicate = case, pattern, predicate
        self.path = urlsplit(pattern.lstrip('*')).path
        self.pending = []
        self.released = []
        self.captured = False
        self.closed = False

    def matches(self, request):
        return (not self.closed and not self.captured and request.url.startswith(self.case.origin + '/') and
                urlsplit(request.url).path == self.path and self.predicate(request))

    def capture(self, route):
        self.captured = True
        response = route.fetch()
        if self.closed:
            route.fulfill(response=response)
        else:
            self.pending.append((route, response))

    def install(self):
        self.registration = self.case.register_response_handler(self.pattern, self.matches, self.capture)

    def release(self):
        while self.pending:
            route, response = self.pending.pop()
            self.released.append({'url': route.request.url, 'status': response.status,
                                  'route_guid': route._impl_obj._guid, 'request_guid': route.request._impl_obj._guid,
                                  'body_sha256': hashlib.sha256(response.body()).hexdigest()})
            route.fulfill(response=response)

    def close(self):
        self.closed = True
        try:
            self.release()
        finally:
            self.case.remove_response_handler(self.registration)


def _action_is(request, action, language=None):
    return request.method == 'POST' and request.post_data_json.get('action') == action and (
        language is None or request.post_data_json.get('language') == language)


def _detail_batch_race(case):
    case.go_to_view('overview')
    case.page.wait_for_function('() => !window.__framzia.state.polling')
    original_batch = case.batch
    job = next(record for record in jobs(case.root) if record['state'] == 'paused')
    held = _HeldResponse(case, '**/api/status?*',
                         lambda request: 'batch=' + original_batch in request.url)
    held.install()
    try:
        transition(case.root, job, 'queued', {'message': 'SYNTHETIC ONLY B13 delayed selected detail'})
        case.page.evaluate('() => { void window.__framzia.pollOverview(); }')
        _wait(case, lambda: bool(held.pending), 'old selected-batch status response held')
        old_detail = held.pending[0][1].json()
        case.assertEqual(held.pending[0][1].status, 200)
        case.assertEqual([record['batch'] for record in old_detail['batches']], [original_batch])
        case.page.select_option('#batch-select', 'Batch_002')
        case.page.wait_for_function('() => window.__framzia.state.batch === "Batch_002" && !window.__framzia.state.refreshing')
        newer_status = case.page.evaluate('() => window.__framzia.state.status')
        controls = case.page.evaluate('''() => ({title: document.getElementById('next-title').textContent,
            run_disabled: document.getElementById('run-once').disabled,
            queue_disabled: document.getElementById('queue-toggle').disabled})''')
        held.release()
        case.page.wait_for_function('() => !window.__framzia.state.polling')
        case.assertEqual(case.page.evaluate('() => window.__framzia.state.status'), newer_status)
        case.assertEqual(case.page.locator('#batch-select').input_value(), 'Batch_002')
        case.assertEqual(case.page.evaluate('() => window.__framzia.state.overview.batch'), 'Batch_002')
        case.assertTrue(all(record['batch'] == 'Batch_002' for record in
                            case.page.evaluate('() => window.__framzia.state.reviews.map(review => review.selection)')))
        case.assertEqual(case.page.evaluate('''() => ({title: document.getElementById('next-title').textContent,
            run_disabled: document.getElementById('run-once').disabled,
            queue_disabled: document.getElementById('queue-toggle').disabled})'''), controls)
        case.page.screenshot(path=str(case.case_output / 'delayed-detail-batch-isolation.png'), full_page=True)
        return {'condition': 'delayed-selected-detail-after-batch-switch', 'responses': held.released,
                'old_batch': original_batch, 'active_batch': 'Batch_002',
                'newer_status_sha256': digest_json(newer_status), 'unchanged_visible_controls': controls}
    finally:
        held.close()


def _detail_dirty_editor_race(case):
    case.go_to_view('reviews')
    selection = article_selection(case, 'ar')
    view = open_selection(case, selection)
    case.page.wait_for_selector('#article-editor-section[data-ready="true"]')
    case.page.wait_for_function('() => !window.__framzia.state.polling')
    canonical = case.fixture.draft('ar').read_bytes()
    decisions = _history_bytes(case)
    job = next(record for record in jobs(case.root) if record['state'] == 'queued')
    held = _HeldResponse(case, '**/api/status?*',
                         lambda request: 'batch=' + case.batch in request.url)
    held.install()
    try:
        transition(case.root, job, job['state'], {'message': 'SYNTHETIC ONLY B13 newer queue detail'})
        case.page.evaluate('() => { void window.__framzia.pollOverview(); }')
        _wait(case, lambda: bool(held.pending), 'selected-detail response held while editing')
        case.assertEqual(held.pending[0][1].status, 200)
        dirty = case.page.locator('#article-body-input').input_value() + '\n\nSYNTHETIC ONLY typed while selected detail was pending.'
        case.page.fill('#article-body-input', dirty)
        held.release()
        case.page.wait_for_function('() => !window.__framzia.state.polling')
        case.assertEqual(case.page.locator('#article-body-input').input_value(), dirty)
        case.assertEqual(case.page.evaluate('() => window.__framzia.state.review.selection'), selection)
        case.assertEqual(case.page.evaluate('() => window.__framzia.state.review.review_hash'), view['review_hash'])
        case.assertEqual(case.page.locator('#article-editor-section').get_attribute('dir'), 'rtl')
        case.assertTrue(case.page.locator('#save-article-draft-btn').is_enabled())
        case.assertEqual(case.fixture.draft('ar').read_bytes(), canonical)
        case.assertEqual(_history_bytes(case), decisions)
        case.page.screenshot(path=str(case.case_output / 'delayed-detail-dirty-editor.png'), full_page=True)
        return {'condition': 'delayed-selected-detail-during-Arabic-edit', 'responses': held.released,
                'selection': selection, 'review_hash': view['review_hash'],
                'canonical_sha256': hashlib.sha256(canonical).hexdigest(),
                'dirty_body_sha256': hashlib.sha256(dirty.encode('utf-8')).hexdigest(),
                'decision_history_unchanged': True, 'save_enabled': True}
    finally:
        held.close()


def b13(case, tracker):
    tracker.start('B13')
    _checkpoint(case, 'B13 overview race')
    observations = []
    case.go_to_view('overview')
    original_batch = case.batch
    held = _HeldResponse(case, '**/api/overview?*', lambda request: 'batch=' + original_batch in request.url)
    held.install()
    try:
        case.page.evaluate('() => { void window.__framzia.pollOverview(); }')
        _wait(case, lambda: bool(held.pending), 'old overview response held')
        case.page.select_option('#batch-select', 'Batch_002')
        case.page.wait_for_function('() => window.__framzia.state.batch === "Batch_002" && !window.__framzia.state.refreshing')
        held.release()
        case.page.wait_for_function('() => window.__framzia.state.pending === 0')
        case.assertEqual(case.page.locator('#batch-select').input_value(), 'Batch_002')
        case.assertEqual(case.page.evaluate('() => window.__framzia.state.batch'), 'Batch_002')
        case.assertEqual(case.page.evaluate('() => window.__framzia.state.overview.batch'), 'Batch_002')
        case.assertEqual(case.page.locator('#candidate-shortlist-panel .shortlist-card').count(), 0)
        observations.extend(held.released)
    finally:
        held.close()
    _checkpoint(case, 'B13 selected-detail batch and dirty-editor races')
    observations.extend((_detail_batch_race(case), _detail_dirty_editor_race(case)))
    case.go_to_view('setup')
    _checkpoint(case, 'B13 setup race')
    case.page.wait_for_function('(batch) => Boolean(window.__framzia.getBatchSetupData(batch).savedFingerprint)', arg=case.batch)
    held = _HeldResponse(case, '**/api/setup-draft?*', lambda request: 'batch=' + case.batch in request.url)
    held.install()
    try:
        case.page.evaluate('() => { void window.__framzia.loadSetupDraft(); }')
        _wait(case, lambda: bool(held.pending), 'old setup response held')
        value = 'synthetic/B13-newer-unsaved-setup'
        case.page.fill('#cfg-model', value)
        held.release()
        case.page.wait_for_function('(expected) => document.getElementById("cfg-model").value === expected', arg=value)
        case.assertTrue(case.page.evaluate('(batch) => window.__framzia.getBatchSetupData(batch).dirty', case.batch))
        observations.extend(held.released)
    finally:
        held.close()
    case.go_to_view('reviews')
    _checkpoint(case, 'B13 source and review races')
    selections = case.page.evaluate('() => window.__framzia.state.reviews.map(item => item.selection)')
    source_selection = next(selection for selection in selections if selection['stage'] == 'source')
    product_selection = next(selection for selection in selections if selection['stage'] == 'product')
    held = _HeldResponse(case, '**/api/action', lambda request: _action_is(request, 'get-source-draft'))
    held.install()
    try:
        open_selection(case, source_selection)
        _wait(case, lambda: bool(held.pending), 'old source draft hydration held')
        open_selection(case, product_selection)
        case.page.wait_for_selector('#facts-editor-section[data-ready="true"]')
        product_title = case.page.locator('#facts-title-input').input_value()
        held.release()
        case.assertEqual(case.page.locator('#facts-title-input').input_value(), product_title)
        case.assertEqual(case.page.evaluate('() => window.__framzia.state.review.selection.stage'), 'product')
        case.assertEqual(case.page.locator('#source-editor-section').count(), 0)
        observations.extend(held.released)
    finally:
        held.close()
    ar, en = article_selection(case, 'ar'), article_selection(case, 'en')
    held = _HeldResponse(case, '**/api/review', lambda request: request.post_data_json.get('selection') == en)
    held.install()
    try:
        # Choose EN through the actual list while delaying its real response.
        case.page.select_option('#review-filter', 'article')
        choices = case.page.locator('.review-choice')
        items = choices.evaluate_all('(els) => els.map(el => JSON.parse(el.dataset.reviewSelection))')
        choices.nth(items.index(en)).click()
        _wait(case, lambda: bool(held.pending), 'old English review held')
        open_selection(case, ar)
        held.release()
        case.page.wait_for_function('(sel) => window.__framzia.state.review?.selection.language === sel.language', arg=ar)
        case.assertEqual(case.page.locator('#article-editor-section').get_attribute('dir'), 'rtl')
        observations.extend(held.released)
    finally:
        held.close()
    case.page.wait_for_selector('#article-editor-section[data-ready="true"]')
    held = _HeldResponse(case, '**/api/action', lambda request: _action_is(request, 'get-article-draft', 'ar'))
    held.install()
    try:
        open_selection(case, ar)
        _wait(case, lambda: bool(held.pending), 'old Arabic draft hydration held')
        dirty = case.page.locator('#article-body-input').input_value() + '\n\nSYNTHETIC ONLY B13 recoverable Arabic-side note.'
        case.page.fill('#article-body-input', dirty)
        open_selection(case, en)
        held.release()
        case.page.wait_for_function('() => document.getElementById("article-editor-section")?.dir === "ltr"')
        case.assertNotEqual(case.page.locator('#article-body-input').input_value(), dirty)
        open_selection(case, ar)
        case.page.wait_for_function('(body) => document.getElementById("article-body-input")?.value === body', arg=dirty)
        observations.extend(held.released)
    finally:
        held.close()
    # Delay the actual server save response, then type a still newer buffer.
    held = _HeldResponse(case, '**/api/action', lambda request: _action_is(request, 'save-article-draft', 'ar'))
    held.install()
    try:
        case.page.locator('#save-article-draft-btn').click()
        _wait(case, lambda: bool(held.pending), 'committed save response held')
        newer = dirty + '\n\nSYNTHETIC ONLY typed after submitted save payload.'
        case.page.fill('#article-body-input', newer)
        held.release()
        case.page.wait_for_selector('#save-article-draft-btn:not([disabled])')
        case.assertEqual(case.page.locator('#article-body-input').input_value(), newer)
        buffers = case.page.evaluate('() => Object.entries(sessionStorage).filter(([key]) => key.startsWith("framzia_article_buffer_")).map(([key,value]) => JSON.parse(value))')
        case.assertTrue(any(buffer.get('article') == newer for buffer in buffers), buffers)
        with case.read_transition('navigation'):
            case.page.reload(wait_until='networkidle')
        _select_reconnected_batch(case)
        case.page.locator('a[data-view="reviews"]').click()
        open_selection(case, ar)
        case.page.wait_for_function('(body) => document.getElementById("article-body-input")?.value === body', arg=newer)
        observations.extend(held.released)
    finally:
        held.close()
    # A completed old provisional render may not replace the newly selected
    # article review, even though the actual rendering request succeeded.
    template_selection = next(selection for selection in selections if selection['stage'] == 'template')
    open_selection(case, template_selection)
    case.page.wait_for_selector('#btn-preview-provisional:not([disabled])')
    held = _HeldResponse(case, '**/api/action', lambda request: _action_is(request, 'preview-provisional-template'))
    held.install()
    try:
        case.page.locator('#btn-preview-provisional').click()
        _wait(case, lambda: bool(held.pending), 'old selected-artwork provisional response held', timeout=30)
        case.assertEqual(held.pending[0][1].status, 200, held.pending[0][1].text())
        open_selection(case, ar)
        held.release()
        case.page.wait_for_function('() => window.__framzia.state.review?.selection.language === "ar"')
        case.assertEqual(case.page.locator('#provisional-preview-img').count(), 0)
        case.assertEqual(case.page.locator('#article-editor-section').get_attribute('dir'), 'rtl')
        observations.extend(held.released)
    finally:
        held.close()
    case.page.screenshot(path=str(case.case_output / 'dirty-buffer-races.png'), full_page=True)
    (case.case_output / 'delayed-response-observations.json').write_text(json.dumps(observations, indent=2), encoding='utf-8')
    for check in tracker.registry['B13']['required_checks']:
        tracker.record(check, True, evidence=json.dumps({'responses': observations, 'recovered_body_sha256': hashlib.sha256(newer.encode()).hexdigest(), 'isolated_batch': 'Batch_002'}))
    tracker.finish('B13', viewports=['1440x900'], languages=['rtl', 'ltr'])


def b14(case, tracker):
    tracker.start('B14')
    _checkpoint(case, 'B14 open dirty review')
    case.go_to_view('reviews')
    selection = article_selection(case, 'en')
    view = open_selection(case, selection)
    case.ensure_review_artifacts_viewed()
    case.page.wait_for_function('() => window.__framzia.state.pending === 0')
    dirty = case.page.locator('#article-body-input').input_value() + '\n\nSYNTHETIC ONLY unsaved restart recovery.'
    case.page.fill('#article-body-input', dirty)
    canonical = case.fixture.draft('en').read_bytes()
    decisions = _history_bytes(case)
    replayed_decisions = []
    case.page.on('request', lambda request: replayed_decisions.append(request.url)
                 if request.method == 'POST' and request.url.endswith('/api/decision') else None)
    old_token = case.page.evaluate('() => window.__framzia.state.csrf')
    old_review_token = view['review_token']
    old_artifact_urls = sorted({case.origin + artifact['url'] for artifact in view['artifacts']} |
        {response['url'] for response in case.responses if response['url'].startswith(case.origin + '/artifacts/')})
    case.assertGreater(len(old_artifact_urls), 0)
    case.expected_http_statuses.update((url, 404) for url in old_artifact_urls)
    case.expected_http_statuses.add((case.origin + '/api/action', 403))
    case.expected_http_statuses.add((case.origin + '/api/decision', 409))
    restart_urls = {case.origin + f'/api/{endpoint}?batch={case.batch}'
                    for endpoint in ('overview', 'status', 'reviews')}
    restart_window = [True]
    restart_reads = {request for request in case.active_requests
                     if request.method == 'GET' and request.url in restart_urls}
    restart_failures = []
    def restart_read(request):
        if restart_window[0] and request.method == 'GET' and request.url in restart_urls:
            restart_reads.add(request)
    def restart_failure(request):
        if request in restart_reads and request.failure == 'net::ERR_EMPTY_RESPONSE':
            case.expected_failed_requests.add((request.url, request.failure))
            restart_failures.append({'url': request.url, 'failure': request.failure,
                                     'condition': 'read pending while its original server stopped'})
    case.context.on('request', restart_read)
    case.context.on('requestfailed', restart_failure)
    port = case.server.server_port
    case.server.shutdown()
    _checkpoint(case, 'B14 old server stopped')
    case.server.server_close()
    case.server_thread.join(timeout=5)
    replacement = LocalReviewServer(case.root, port)
    case.server = replacement
    case.server_thread = threading.Thread(target=replacement.serve_forever, kwargs={'poll_interval': .02}, daemon=True)
    case.server_thread.start()
    case.assertNotEqual(replacement.csrf_token, old_token)
    case.page.wait_for_timeout(50)
    restart_window[0] = False
    old_artifact_statuses = case.page.evaluate('''async urls => {
        const results = [];
        for (const url of urls) results.push({url, status: (await fetch(url)).status});
        return results;
    }''', old_artifact_urls)
    case.assertTrue(all(item['status'] == 404 for item in old_artifact_statuses), old_artifact_statuses)
    # The open page really sends its stale session through its Save button.
    with case.page.expect_response(lambda response: response.url.endswith('/api/action') and
            _action_is(response.request, 'save-article-draft', 'en')) as refused:
        case.page.locator('#save-article-draft-btn').click()
    case.assertEqual(refused.value.status, 403, refused.value.text())
    case.assertEqual(case.fixture.draft('en').read_bytes(), canonical)
    case.assertEqual(_history_bytes(case), decisions)
    case.assertEqual(case.page.locator('#article-body-input').input_value(), dirty)
    # Reload is an explicit reconnect to the same origin; sessionStorage retains
    # the unsaved edit while /api/session provides fresh server authority.
    with case.page.expect_response(lambda response: response.url.endswith('/api/session')) as session:
        with case.read_transition('navigation'):
            case.page.reload(wait_until='networkidle')
    case.assertEqual(session.value.status, 200)
    case.page.wait_for_function('() => window.__framzia && !window.__framzia.state.refreshing')
    fresh_token = case.page.evaluate('() => window.__framzia.state.csrf')
    case.assertEqual(fresh_token, replacement.csrf_token)
    case.assertNotEqual(fresh_token, old_token)
    _select_reconnected_batch(case)
    case.page.locator('a[data-view="reviews"]').click()
    current = open_selection(case, selection)
    case.assertNotEqual(current['review_token'], old_review_token)
    case.assertEqual(current['review_hash'], view['review_hash'], 'A server restart alone must not change the exact reviewed subject')
    case.page.wait_for_function('(body) => document.getElementById("article-body-input")?.value === body', arg=dirty)
    case.assertFalse(case.page.locator('#review-ack').is_checked())
    case.assertTrue(case.page.locator('#decision-approve').is_disabled())
    case.assertEqual(case.fixture.draft('en').read_bytes(), canonical)
    case.assertEqual(_history_bytes(case), decisions)
    automatic_replays = len(replayed_decisions)
    case.assertEqual(automatic_replays, 0, 'Restart/reconnect must not replay a prior consent request')
    stale_review = case.page.evaluate('''async payload => {
        const response = await fetch('/api/decision', {method: 'POST',
          headers: {'Content-Type': 'application/json', 'X-Framzia-Token': window.__framzia.state.csrf},
          body: JSON.stringify(payload)});
        return {status: response.status, body: await response.json()};
    }''', {'selection': selection, 'expected_hash': view['review_hash'], 'review_token': old_review_token,
          'decision': 'approve', 'reviewer': 'SYNTHETIC ONLY stale-session refusal QA',
          'evidence': 'SYNTHETIC ONLY explicit negative stale review token; never owner consent'})
    case.assertEqual(stale_review['status'], 409, stale_review)
    case.assertEqual(_history_bytes(case), decisions)
    case.context.remove_listener('request', restart_read)
    case.context.remove_listener('requestfailed', restart_failure)
    case.page.locator('#article-body-input').evaluate('(el) => { el.scrollTop = el.scrollHeight; }')
    case.page.screenshot(path=str(case.case_output / 'server-restart-recovered-buffer.png'), full_page=True)
    evidence = {'origin': case.origin, 'old_token_sha256': hashlib.sha256(old_token.encode()).hexdigest(),
                'fresh_token_sha256': hashlib.sha256(fresh_token.encode()).hexdigest(),
                'stale_save_status': refused.value.status, 'stale_review_refusal': stale_review,
                'invalidated_prior_artifacts': old_artifact_statuses,
                'controlled_restart_read_failures': restart_failures,
                'automatic_decision_replays': automatic_replays, 'canonical_sha256': hashlib.sha256(canonical).hexdigest(),
                'recovered_body_sha256': hashlib.sha256(dirty.encode()).hexdigest(),
                'decision_history_sha256': digest_json({name: hashlib.sha256(content).hexdigest() for name, content in decisions.items()})}
    (case.case_output / 'restart-observations.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
    for check in tracker.registry['B14']['required_checks']:
        tracker.record(check, True, evidence=json.dumps(evidence))
    tracker.finish('B14', viewports=['1440x900'], languages=['ltr'])
