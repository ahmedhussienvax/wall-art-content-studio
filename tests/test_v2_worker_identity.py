"""Windows redirector identity and owned native-process cleanup checks."""
import os
import subprocess
import sys
import time
import unittest

from framzia.v2.automation_store import job_record, process_exists

from stage6_support import AutomationFixture
from worker_identity import descendant_tree_identity, worker_tree_identity


@unittest.skipUnless(os.name == 'nt', 'Windows redirector and kill-on-close native job ownership')
class WorkerIdentityTests(AutomationFixture):
    def _held_worker(self):
        self.admit(timeout_seconds=120)
        planned = self.planned()
        self.assertEqual(len(planned['jobs']), 1)
        job_id = planned['jobs'][0]['job_id']
        process = self.start_worker(mode='child')
        invocation = self.read_json(self.started()[0])
        descendant_file = self.control / 'descendant-pid.txt'
        deadline = time.monotonic() + 8
        while not descendant_file.exists():
            if time.monotonic() >= deadline:
                self.fail('Actual runtime did not record its owned descendant')
            time.sleep(.025)
        record = job_record(self.root, job_id)
        self.assertEqual(record['state'], 'running')
        descendant = int(descendant_file.read_text(encoding='utf-8'))
        ownership = descendant_tree_identity(worker_tree_identity(process, record['lease'], invocation), descendant)
        return process, record, invocation, ownership

    def test_worker_and_runtime_leases_reject_unrelated_same_executable_processes(self):
        process, record, invocation, ownership = self._held_worker()
        sibling = subprocess.Popen([sys.executable, '-c', 'import os,time; print(os.getpid(),flush=True); time.sleep(120)'],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding='utf-8')
        self.addCleanup(self.stop_worker, sibling)
        sibling_interpreter_pid = int(sibling.stdout.readline())
        invalid = [
            ({**record['lease'], 'worker_pid': sibling_interpreter_pid}, invocation),
            ({**record['lease'], 'child_pid': sibling.pid}, invocation),
            (record['lease'], {**invocation, 'pid': sibling_interpreter_pid}),
        ]
        for index, (lease, reported_invocation) in enumerate(invalid):
            with self.subTest(incorrect_binding=index), self.assertRaises(AssertionError):
                worker_tree_identity(process, lease, reported_invocation)
        with self.assertRaises(AssertionError):
            descendant_tree_identity(ownership, sibling.pid)
        self.assertEqual(job_record(self.root, record['job_id'])['lease'], record['lease'])
        self.assertTrue(all(process_exists(pid) for pid in ownership['owned_pids']))

    def test_interrupted_worker_launcher_cleanup_removes_its_interpreter_and_native_descendants(self):
        process, _, _, ownership = self._held_worker()
        self.stop_worker(process)
        deadline = time.monotonic() + 8
        while any(process_exists(pid) for pid in ownership['owned_pids']):
            if time.monotonic() >= deadline:
                self.fail(f'Interrupted owned process tree was not fully cleaned up: {ownership}')
            time.sleep(.025)
        self.assertIsNotNone(process.returncode)
