"""Actual UI pause/cancel of owned deterministic native workers and descendants."""
import json
import time

from PIL import Image, ImageDraw

from framzia.v2.automation_config import usage_totals
from framzia.v2.automation_store import job_record, jobs, process_exists, transition
from framzia.v2.store import read_document

import stage6_support
from v2_browser_contracts import action_click
from worker_identity import descendant_tree_identity, worker_tree_identity


def _wait_for(case, predicate, label, timeout=15):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError('Observed worker condition not reached: ' + label)
        case.page.wait_for_timeout(25)


def _new_batch(case, runtime, name):
    folder = case.root / 'inbox' / name
    folder.mkdir()
    for index in range(2):
        image = Image.new('RGB', (96 + index * 7, 128), (35 + index * 80, 100, 145))
        marker = ImageDraw.Draw(image)
        marker.rectangle((0, 0, 10, 127), fill='magenta')
        marker.rectangle((image.width - 10, 0, image.width - 1, 127), fill='lime')
        image.save(folder / f'SYNTHETIC_ONLY_{index}.png')
    case.fixture.cli('prepare', name)
    runtime.automation('complete', name)
    planned = runtime.automation('plan', name)
    case.assertEqual(len(planned['jobs']), 1, planned)
    case.assertEqual(planned['jobs'][0]['kind'], 'observations')
    return planned['jobs'][0]['job_id']


def _start_observed_worker(case, runtime, job_id):
    process = runtime.start_worker(mode='child')
    invocation = read_document(runtime.started()[0])
    descendant_file = runtime.control / 'descendant-pid.txt'
    _wait_for(case, descendant_file.is_file, 'actual native descendant PID file')
    descendant = int(descendant_file.read_text(encoding='utf-8'))
    record = job_record(case.root, job_id)
    case.assertEqual(record['state'], 'running')
    ownership = descendant_tree_identity(worker_tree_identity(process, record['lease'], invocation), descendant)
    for pid in ownership['owned_pids']:
        case.assertTrue(process_exists(pid), f'Expected owned worker/child/descendant to exist: {pid}')
    return {'process': process, 'child': invocation['pid'], 'descendant': descendant,
            'job_id': job_id, 'initial_job': record, 'control': runtime.control, 'ownership': ownership}


def _finish_controlled_worker(case, execution, expected, stem):
    process, child, descendant = (execution[key] for key in ('process', 'child', 'descendant'))
    job_id = execution['job_id']
    stdout, stderr = process.communicate(timeout=45)
    (case.case_output / f'{stem}-stdout.log').write_text(stdout, encoding='utf-8')
    (case.case_output / f'{stem}-stderr.log').write_text(stderr, encoding='utf-8')
    case.assertEqual(process.returncode, 0, stdout + stderr)
    result = json.loads(stdout)
    case.assertEqual(result['jobs'][0]['job_id'], job_id)
    case.assertEqual(result['jobs'][0]['state'], expected, result)
    owned_pids = execution['ownership']['owned_pids']
    _wait_for(case, lambda: not any(process_exists(pid) for pid in owned_pids), 'owned process tree cleaned up')
    record = job_record(case.root, job_id)
    case.assertEqual(record['state'], expected)
    case.assertIsNone(record['lease'])
    case.assertEqual(len(record['attempts']), 1)
    case.assertEqual(record['attempts'][0]['status'], expected)
    case.assertFalse((case.root / 'work/v2/automation/jobs' / job_id / 'applied.json').exists())
    case.assertFalse(any((case.root / 'work/v2' / record['batch'] / 'observations').glob('*/versions/*.json')))
    return {'job': record, 'observed_exit': process.returncode, 'launcher_pid': process.pid,
            'worker_pid': execution['ownership']['worker']['pid'], 'process_identity': execution['ownership'],
            'child_pid': child, 'descendant_pid': descendant,
            'alive_after': {str(pid): process_exists(pid) for pid in owned_pids},
            'invocations': sorted(path.name for path in execution['control'].glob('started-*.json'))}


def native_worker_controls(case):
    runtime = stage6_support.AutomationFixture()
    runtime.root, runtime.batch = case.root, case.fixture.batch
    runtime.control = case.root / 'B15-synthetic-pause-control'
    runtime.control.mkdir()
    active = []
    try:
        # These existing rows are synthetic setup records, not running children.
        for existing in jobs(case.root):
            if existing['state'] not in ('completed', 'cancelled', 'failed'):
                transition(case.root, existing, 'cancelled', {'message': 'SYNTHETIC ONLY native B15 fixture isolation'})
        runtime.admit(timeout_seconds=120, max_total_calls=20, max_attempts=2)
        before_calls = usage_totals(case.root)['calls']
        pause_batch = 'B15-Pause-SYNTHETIC'
        paused_id = _new_batch(case, runtime, pause_batch)
        execution = _start_observed_worker(case, runtime, paused_id)
        active.append(execution['process'])
        case.go_to_view('queue', batch=pause_batch)
        requested = action_click(case, f'.job[data-job-id="{paused_id}"] button[data-action="pause"]', 'pause')
        case.assertEqual(requested['state'], 'running')
        case.assertTrue(requested['pause_requested'])
        case.assertEqual(requested['lease']['worker_pid'], execution['initial_job']['lease']['worker_pid'])
        paused = _finish_controlled_worker(case, execution, 'paused', 'native-paused')
        case.go_to_view('queue', batch=pause_batch)
        row = f'.job[data-job-id="{paused_id}"]'
        case.assertEqual(case.page.locator(row + ' .job-title .badge').text_content(), 'Paused')
        resumed = action_click(case, row + ' button[data-action="resume"]', 'resume')
        case.assertEqual(resumed['state'], 'queued')
        case.assertEqual(len(resumed['attempts']), 1)
        case.assertFalse(resumed['pause_requested'])
        cancelled_before_call = action_click(case, row + ' button[data-action="cancel"]', 'cancel')
        case.assertEqual(cancelled_before_call['state'], 'cancelled')
        case.assertEqual(len(cancelled_before_call['attempts']), 1)
        case.assertEqual(usage_totals(case.root)['calls'], before_calls + 1)
        case.assertEqual(len(list(runtime.control.glob('started-*.json'))), 1)
        case.page.screenshot(path=str(case.case_output / 'native-paused-resumed-cancelled.png'), full_page=True)

        runtime.control = case.root / 'B15-synthetic-cancel-control'
        runtime.control.mkdir()
        cancel_batch = 'B15-Cancel-SYNTHETIC'
        cancel_id = _new_batch(case, runtime, cancel_batch)
        execution = _start_observed_worker(case, runtime, cancel_id)
        active.append(execution['process'])
        case.go_to_view('queue', batch=cancel_batch)
        requested_cancel = action_click(case, f'.job[data-job-id="{cancel_id}"] button[data-action="cancel"]', 'cancel')
        case.assertEqual(requested_cancel['state'], 'running')
        case.assertTrue(requested_cancel['cancel_requested'])
        case.assertEqual(requested_cancel['lease']['child_pid'], execution['initial_job']['lease']['child_pid'])
        cancelled = _finish_controlled_worker(case, execution, 'cancelled', 'native-cancelled')
        case.go_to_view('queue', batch=cancel_batch)
        case.page.select_option('#job-filter', 'all')
        case.assertEqual(case.page.locator(f'.job[data-job-id="{cancel_id}"] .job-title .badge').text_content(), 'Cancelled')
        after_calls = usage_totals(case.root)['calls']
        case.assertEqual(after_calls, before_calls + 2)
        case.assertEqual(len(list(runtime.control.glob('started-*.json'))), 1)
        case.page.screenshot(path=str(case.case_output / 'native-running-cancelled.png'), full_page=True)
        evidence = {'paused': paused, 'pause_request': requested, 'resumed': resumed,
                    'cancelled_before_new_call': cancelled_before_call,
                    'running_cancel_request': requested_cancel, 'cancelled': cancelled,
                    'usage_calls_before': before_calls, 'usage_calls_after': after_calls,
                    'new_model_calls': after_calls - before_calls,
                    'boundary': 'SYNTHETIC ONLY deterministic native subprocess; zero live provider calls'}
        (case.case_output / 'native-worker-controls.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
        return evidence
    finally:
        for process in active:
            runtime.stop_worker(process)
        runtime.doCleanups()
