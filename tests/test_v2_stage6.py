"""Independent Stage 6 behavior checks using real files and synthetic subprocesses."""
import os
import signal
import subprocess
import time
import unittest

import stage6_support as support
from PIL import Image


class AutomationTests(unittest.TestCase):
    def setUp(self):
        self.f = support.AutomationFixture()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def state(self, job_id):
        status = self.f.automation("status", support.BATCH, synthetic=True)
        return next(job for job in status["jobs"] if job["job_id"] == job_id)

    def test_completion_marker_prevents_partial_intake_and_repeated_plans_deduplicate(self):
        before = self.f.automation("plan", support.BATCH)
        self.assertEqual(before["jobs"], [])
        marked = self.f.automation("complete", support.BATCH)
        repeat = self.f.automation("complete", support.BATCH)
        self.assertEqual(marked, repeat)
        first = self.f.automation("plan", support.BATCH)
        second = self.f.automation("plan", support.BATCH)
        self.assertEqual([job["job_id"] for job in first["jobs"]], [job["job_id"] for job in second["jobs"]])
        (self.f.batch / "copy-still-in-progress.txt").write_text("SYNTHETIC ONLY incomplete addition", encoding="utf-8")
        changed = self.f.automation("plan", support.BATCH)
        self.assertEqual(changed["jobs"], [])
        self.assertTrue(any("complete" in entry["message"].lower() for entry in changed["next_actions"]))
        old = self.state(first["jobs"][0]["job_id"])
        self.assertNotEqual(old["state"], "queued")

    def test_disabled_or_unproven_runtime_cannot_fabricate_completed_inspections(self):
        planned = self.f.planned()
        refused = self.f.automation("run-once", synthetic=True)
        self.assertEqual(refused["jobs"][0]["state"], "needs-input")
        self.assertEqual(refused["jobs"][0]["attempts"], [])
        self.assertFalse(any(self.f.control.glob("started-*.json")))
        self.f.configure()
        failed_probe = self.f.automation("probe", expected=1, synthetic=True, mode="wrong-probe")
        self.assertIn('"passed": false', failed_probe)
        status = self.f.automation("status", support.BATCH, synthetic=True)
        self.assertFalse(status["runtime"]["ready"])
        self.assertFalse(status["production_ready"])
        self.assertEqual(self.state(planned["jobs"][0]["job_id"])["state"], "needs-input")

    def test_actual_image_attachments_and_structured_output_create_only_inspections(self):
        self.f.admit()
        planned = self.f.planned()
        job_id = planned["jobs"][0]["job_id"]
        completed = self.f.automation("run-once", synthetic=True)
        self.assertEqual(completed["jobs"][0]["state"], "completed", completed)
        self.assertEqual(len(completed["jobs"][0]["attempts"]), 1)
        invocation = self.f.read_json(self.f.started()[0])
        self.assertEqual(len(invocation["images"]), 6)
        self.assertEqual(invocation["permissions"]["permission"]["*"], "deny")
        self.assertEqual(invocation["permissions"]["plugin"], [])
        self.assertEqual(invocation["permissions"]["mcp"], {})
        self.assertIn("--pure", invocation["argv"])
        self.assertNotIn("--auto", invocation["argv"])
        context = self.f.cli("observations", "context", support.BATCH)
        self.assertEqual({entry["observation_status"] for entry in context["items"]}, {"recorded"})
        self.assertTrue(all("SYNTHETIC ONLY" in entry["observation"]["evidence"] for entry in context["items"]))
        self.assertEqual(self.f.automation("run-once", synthetic=True)["jobs"], [])
        self.assertEqual(len(self.state(job_id)["attempts"]), 1)
        self.assertFalse(any((self.f.root / "work/v2").glob("**/decisions/**/versions/*.json")))
        self.assertEqual(self.f.automation("plan", support.BATCH)["jobs"], [])

    def test_invalid_native_outputs_and_auth_failure_remain_visible_without_authority(self):
        for mode, expected_state in (("wrong-identity", "failed"), ("missing-image", "failed"),
                                     ("unknown-field", "failed"), ("malformed", "failed"),
                                     ("non-object-event", "failed"), ("non-object-text-part", "failed"),
                                     ("non-object-finish-part", "failed"),
                                     ("oversized", "failed"), ("oversized-log", "failed"), ("auth", "needs-input")):
            with self.subTest(mode=mode):
                fixture = support.AutomationFixture()
                fixture.setUp()
                try:
                    fixture.admit(max_output_bytes=8192, max_log_bytes=1024)
                    fixture.planned()
                    failed = fixture.automation("run-once", synthetic=True, mode=mode)
                    self.assertEqual(failed["jobs"][0]["state"], expected_state, failed)
                    context = fixture.cli("observations", "context", support.BATCH)
                    self.assertEqual({entry["observation_status"] for entry in context["items"]}, {"uninspected"})
                    self.assertFalse(any((fixture.root / "work/v2/automation/jobs").glob("*/applied.json")))
                    logs = list((fixture.root / "work/v2/automation/jobs").glob("*/attempts/*/runtime/stderr.log"))
                    self.assertTrue(logs, "Runtime failures must retain bounded diagnostic logs")
                    self.assertTrue(all(path.stat().st_size <= 1024 for path in logs))
                finally:
                    fixture.doCleanups()

    def test_retry_is_bounded_and_pause_resume_cancel_do_not_duplicate_jobs(self):
        self.f.admit(max_attempts=2)
        job_id = self.f.planned()["jobs"][0]["job_id"]
        self.f.automation("job", job_id, "pause")
        self.assertEqual(self.f.automation("run-once", synthetic=True)["jobs"], [])
        self.f.automation("job", job_id, "resume")
        first = self.f.automation("run-once", synthetic=True, mode="retryable")
        self.assertEqual(first["jobs"][0]["state"], "retryable-failure")
        self.f.automation("job", job_id, "retry")
        second = self.f.automation("run-once", synthetic=True, mode="retryable")
        self.assertEqual(second["jobs"][0]["state"], "failed")
        self.assertEqual(len(second["jobs"][0]["attempts"]), 2)
        self.f.automation("job", job_id, "retry", expected=1)
        self.assertEqual(self.f.automation("run-once", synthetic=True)["jobs"], [])
        self.assertEqual(self.state(job_id)["state"], "failed")

    def test_two_workers_and_recovery_cannot_steal_a_live_execution(self):
        self.f.admit(timeout_seconds=10)
        job_id = self.f.planned()["jobs"][0]["job_id"]
        worker = self.f.start_worker()
        self.f.started()
        self.f.automation("run-once", expected=1, synthetic=True)
        self.f.automation("job", job_id, "recover", expected=1)
        self.assertIsNone(worker.poll())
        (self.f.control / "release").write_text("continue", encoding="utf-8")
        stdout, stderr = worker.communicate(timeout=20)
        self.assertEqual(worker.returncode, 0, stdout + stderr)
        self.assertEqual(self.state(job_id)["state"], "completed")
        self.assertEqual(len(self.state(job_id)["attempts"]), 1)

    def test_timeout_stops_native_descendants_and_preserves_retry_state(self):
        self.f.admit(timeout_seconds=1)
        job_id = self.f.planned()["jobs"][0]["job_id"]
        completed = self.f.automation("run-once", synthetic=True, mode="child")
        self.assertEqual(completed["jobs"][0]["state"], "retryable-failure")
        descendant = int((self.f.control / "descendant-pid.txt").read_text())
        from framzia.v2.automation_store import process_exists
        deadline = time.monotonic() + 5
        while process_exists(descendant) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(process_exists(descendant), "Timed-out native descendant was left alive")
        self.assertEqual(self.state(job_id)["state"], "retryable-failure")

    def test_changed_inventory_during_runtime_keeps_result_stale(self):
        self.f.admit(timeout_seconds=10)
        job_id = self.f.planned()["jobs"][0]["job_id"]
        worker = self.f.start_worker()
        self.f.started()
        Image.new("RGB", (99, 128), "orange").save(self.f.batch / "synthetic-0.png")
        (self.f.control / "release").write_text("continue", encoding="utf-8")
        stdout, stderr = worker.communicate(timeout=20)
        self.assertEqual(worker.returncode, 0, stdout + stderr)
        self.assertIn(self.state(job_id)["state"], ("needs-input", "failed"))
        self.assertFalse(any((self.f.root / "work/v2" / support.BATCH / "observations").glob("*/versions/*.json")))

    def test_call_allowance_refuses_a_new_job_after_budget_exhaustion(self):
        self.f.admit(max_total_calls=2)
        self.f.planned()
        self.f.automation("run-once", synthetic=True)
        self.assertEqual(self.f.automation("status", support.BATCH, synthetic=True)["runtime"]["usage"]["calls"], 2)
        Image.new("RGB", (98, 128), "orange").save(self.f.batch / "synthetic-0.png")
        self.f.planned()
        blocked = self.f.automation("run-once", synthetic=True)
        self.assertEqual(blocked["jobs"][0]["state"], "needs-input")
        self.assertEqual(blocked["jobs"][0]["attempts"], [])
        self.assertEqual(self.f.automation("status", support.BATCH, synthetic=True)["runtime"]["usage"]["calls"], 2)

    def test_artistically_structured_candidate_output_waits_for_owner(self):
        self.f.admit(timeout_seconds=10)
        self.f.planned()
        self.f.automation("run-once", synthetic=True)
        _, payload = self.f.candidate_job()
        generated = self.f.automation("run-once", synthetic=True, payload=payload)
        self.assertEqual(generated["jobs"][0]["state"], "needs-review", generated)
        review = self.f.cli("creative", "review", support.BATCH, "synthetic-candidate")
        self.assertEqual(review["decision_status"], "unreviewed")
        self.assertFalse(review["production_ready"])
        self.assertEqual(self.f.automation("run-once", synthetic=True)["jobs"], [])

    def test_queue_capacity_rejects_excess_jobs_without_unbounded_partial_admission(self):
        self.f.configure(max_queued_jobs=2, observation_group_size=1)
        self.f.automation("complete", support.BATCH)
        self.f.automation("plan", support.BATCH, expected=1)
        status = self.f.automation("status", support.BATCH, synthetic=True)
        self.assertEqual(len(status["jobs"]), 2)
        self.assertTrue(all(job["state"] == "queued" for job in status["jobs"]))
        self.f.automation("plan", support.BATCH, expected=1)
        self.assertEqual(len(self.f.automation("status", support.BATCH, synthetic=True)["jobs"]), 2)

    def test_concurrent_candidate_editor_change_is_preserved_when_runtime_finishes(self):
        self.f.admit(timeout_seconds=10)
        self.f.planned()
        self.f.automation("run-once", synthetic=True)
        for path in self.f.control.glob("started-*.json"):
            path.unlink()
        job, payload = self.f.candidate_job()
        worker = self.f.start_worker(payload=payload)
        self.f.started()
        draft = self.f.root / "work/v2" / support.BATCH / "candidates.automation.draft.json"
        authored = b'{"SYNTHETIC ONLY concurrent editor":"must remain byte-identical"}'
        draft.write_bytes(authored)
        (self.f.control / "release").write_text("continue", encoding="utf-8")
        stdout, stderr = worker.communicate(timeout=20)
        self.assertEqual(worker.returncode, 0, stdout + stderr)
        self.assertEqual(draft.read_bytes(), authored)
        self.assertEqual(self.state(job["job_id"])["state"], "needs-input")

    def test_tampered_completion_marker_or_job_history_cannot_be_repaired_by_status(self):
        planned = self.f.planned()
        marker = self.f.root / "work/v2/automation/batches" / support.BATCH / "complete.json"
        original = marker.read_bytes()
        document = self.f.read_json(marker)
        document["recorded_at"] = "2000-01-01T00:00:00+00:00"
        self.f.write_json(marker, document)
        altered = marker.read_bytes()
        self.f.automation("status", support.BATCH, expected=1)
        self.assertEqual(marker.read_bytes(), altered)
        marker.write_bytes(original)
        head = self.f.root / "work/v2/automation/jobs" / planned["jobs"][0]["job_id"] / "events/current.json"
        head.unlink()
        self.f.automation("status", support.BATCH, expected=1)
        self.assertFalse(head.exists())

    def test_failed_probe_record_cannot_be_edited_into_runtime_admission(self):
        self.f.configure()
        self.f.automation("probe", expected=1, synthetic=True, mode="wrong-probe")
        path = self.f.root / "work/v2/automation/probe.json"
        probe = self.f.read_json(path)
        probe["passed"] = True
        self.f.write_json(path, probe)
        unchanged = path.read_bytes()
        completed = subprocess.run(self.f.argv(("automation", "status", support.BATCH), True), cwd=self.f.root,
                                   env=self.f.environment(), capture_output=True, text=True, encoding="utf-8", timeout=20, check=False)
        if completed.returncode == 0:
            import json
            self.assertFalse(json.loads(completed.stdout)["runtime"]["ready"])
        else:
            self.assertEqual(completed.returncode, 1)
        self.assertEqual(path.read_bytes(), unchanged)

    def test_crashed_worker_recovers_only_after_child_exit_without_duplicate_inspections(self):
        from framzia.v2.automation_store import process_exists
        self.f.admit(timeout_seconds=30)
        job_id = self.f.planned()["jobs"][0]["job_id"]
        worker = self.f.start_worker()
        child_pid = self.f.read_json(self.f.started()[0])["pid"]
        worker.kill()
        worker.communicate(timeout=10)
        if process_exists(child_pid):
            self.f.automation("job", job_id, "recover", expected=1)
            self.assertTrue(process_exists(child_pid), "Recovery liveness check terminated the native child")
            os.kill(child_pid, signal.SIGTERM)
        deadline = time.monotonic() + 5
        while process_exists(child_pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.f.automation("job", job_id, "recover")
        self.f.automation("job", job_id, "retry")
        finished = self.f.automation("run-once", synthetic=True)
        self.assertEqual(finished["jobs"][0]["state"], "completed", finished)
        self.assertEqual(len(finished["jobs"][0]["attempts"]), 2)
        context = self.f.cli("observations", "context", support.BATCH)
        self.assertTrue(all(entry["versions"] == 1 for entry in context["items"]))

    def test_interrupted_result_application_resumes_exact_retained_result_without_new_model_call(self):
        self.f.admit()
        job_id = self.f.planned()["jobs"][0]["job_id"]
        environment = self.f.environment()
        environment["FRAMZIA_SYNTHETIC_INTERRUPT_APPLY"] = "1"
        interrupted = subprocess.run(self.f.argv(("automation", "run-once"), True), cwd=self.f.root, env=environment,
                                     capture_output=True, text=True, encoding="utf-8", timeout=20, check=False)
        self.assertEqual(interrupted.returncode, 86, interrupted.stdout + interrupted.stderr)
        self.f.automation("job", job_id, "recover")
        self.f.automation("job", job_id, "retry")
        finished = self.f.automation("run-once", synthetic=True)
        self.assertEqual(finished["jobs"][0]["state"], "completed", finished)
        self.assertEqual(len(finished["jobs"][0]["attempts"]), 1)
        context = self.f.cli("observations", "context", support.BATCH)
        self.assertTrue(all(entry["versions"] == 1 for entry in context["items"]))

    def test_storage_admission_limit_blocks_new_work_without_running_native_process(self):
        self.f.configure(max_storage_bytes=4096)
        self.f.automation("complete", support.BATCH)
        self.f.automation("plan", support.BATCH, expected=1)
        self.assertEqual(self.f.automation("status", support.BATCH, synthetic=True)["jobs"], [])
        self.assertFalse(any(self.f.control.glob("started-*.json")))

    def test_model_change_during_execution_preserves_result_as_stale_until_new_probe_and_plan(self):
        self.f.admit(timeout_seconds=10)
        job_id = self.f.planned()["jobs"][0]["job_id"]
        worker = self.f.start_worker()
        self.f.started()
        changed = self.f.read_json(self.f.config_path)
        changed["model"] = "synthetic/changed-model"
        self.f.write_json(self.f.config_path, changed)
        status = self.f.automation("configure", self.f.config_path.name, synthetic=True)
        self.assertFalse(status["ready"])
        (self.f.control / "release").write_text("continue", encoding="utf-8")
        stdout, stderr = worker.communicate(timeout=20)
        self.assertEqual(worker.returncode, 0, stdout + stderr)
        self.assertEqual(self.state(job_id)["state"], "needs-input")
        context = self.f.cli("observations", "context", support.BATCH)
        self.assertEqual({entry["observation_status"] for entry in context["items"]}, {"uninspected"})
        self.assertTrue(self.f.automation("probe", synthetic=True)["passed"])
        current = self.f.automation("plan", support.BATCH)["jobs"]
        self.assertEqual(len(current), 1)
        self.assertNotEqual(current[0]["job_id"], job_id)
        completed = self.f.automation("run-once", synthetic=True)
        self.assertEqual(completed["jobs"][0]["state"], "completed", completed)
        context = self.f.cli("observations", "context", support.BATCH)
        self.assertTrue(all(entry["versions"] == 1 for entry in context["items"]))

    def test_failed_runtime_retains_reported_usage_and_bounded_diagnostic_evidence(self):
        self.f.admit(max_log_bytes=1024)
        self.f.planned()
        outcome = self.f.automation("run-once", synthetic=True, mode="retryable-usage")
        job = outcome["jobs"][0]
        self.assertEqual(job["state"], "retryable-failure", outcome)
        usage = self.f.automation("status", support.BATCH, synthetic=True)["runtime"]["usage"]
        self.assertEqual(usage["calls"], 2)
        self.assertEqual(usage["cost_unavailable_calls"], 0)
        self.assertAlmostEqual(usage["reported_cost_usd"], 0.004)
        logs = list((self.f.root / "work/v2/automation/jobs").glob("*/attempts/*/runtime/stderr.log"))
        self.assertEqual(len(logs), 1)
        self.assertLessEqual(logs[0].stat().st_size, 1024)
        self.assertIn("SYNTHETIC ONLY", logs[0].read_text(encoding="utf-8"))

    def test_unavailable_cost_blocks_further_calls_under_explicit_reported_cost_policy(self):
        self.f.configure(observation_group_size=3)
        config = self.f.read_json(self.f.config_path)
        config.update(usage_policy="reported-cost", max_reported_cost_usd=0.01)
        self.f.write_json(self.f.config_path, config)
        self.f.automation("configure", self.f.config_path.name, synthetic=True)
        self.assertTrue(self.f.automation("probe", synthetic=True)["passed"])
        self.f.planned()
        first = self.f.automation("run-once", synthetic=True, mode="no-usage")
        self.assertEqual(first["jobs"][0]["state"], "completed", first)
        blocked = self.f.automation("run-once", synthetic=True)
        self.assertEqual(blocked["jobs"][0]["state"], "needs-input", blocked)
        self.assertEqual(blocked["jobs"][0]["attempts"], [])
        usage = self.f.automation("status", support.BATCH, synthetic=True)["runtime"]["usage"]
        self.assertEqual(usage["calls"], 2)
        self.assertEqual(usage["cost_unavailable_calls"], 1)

    def test_interrupted_candidate_apply_preserves_new_editor_bytes_without_another_runtime_call(self):
        self.f.admit()
        self.f.planned()
        self.f.automation("run-once", synthetic=True)
        job, payload = self.f.candidate_job()
        environment = self.f.environment(payload=payload)
        environment["FRAMZIA_SYNTHETIC_INTERRUPT_APPLY"] = "1"
        interrupted = subprocess.run(self.f.argv(("automation", "run-once"), True), cwd=self.f.root, env=environment,
                                     capture_output=True, text=True, encoding="utf-8", timeout=20, check=False)
        self.assertEqual(interrupted.returncode, 86, interrupted.stdout + interrupted.stderr)
        draft = self.f.root / "work/v2" / support.BATCH / "candidates.automation.draft.json"
        authored = b'{"SYNTHETIC ONLY interrupted apply conflict":"preserve this later editor version"}'
        draft.write_bytes(authored)
        self.f.automation("job", job["job_id"], "recover")
        self.f.automation("job", job["job_id"], "retry")
        finished = self.f.automation("run-once", synthetic=True)
        self.assertEqual(finished["jobs"][0]["state"], "needs-input", finished)
        self.assertEqual(len(finished["jobs"][0]["attempts"]), 1)
        self.assertEqual(draft.read_bytes(), authored)

    def test_interrupted_queue_publication_needs_explicit_recovery_and_keeps_one_exact_job(self):
        for interruption in ("spec-only", "pending-head"):
            with self.subTest(interruption=interruption):
                fixture = support.AutomationFixture()
                fixture.setUp()
                try:
                    fixture.automation("complete", support.BATCH)
                    environment = fixture.environment()
                    environment["FRAMZIA_SYNTHETIC_INTERRUPT_JOB"] = interruption
                    interrupted = subprocess.run(fixture.argv(("automation", "plan", support.BATCH), True), cwd=fixture.root,
                                                 env=environment, capture_output=True, text=True, encoding="utf-8", timeout=20, check=False)
                    self.assertEqual(interrupted.returncode, 86, interrupted.stdout + interrupted.stderr)
                    specs = list((fixture.root / "work/v2/automation/jobs").glob("*/spec.json"))
                    self.assertEqual(len(specs), 1)
                    job_id = specs[0].parent.name
                    original = specs[0].read_bytes()
                    head = specs[0].parent / "events/current.json"
                    self.assertFalse(head.exists())
                    fixture.automation("status", support.BATCH, expected=1)
                    self.assertFalse(head.exists(), "Status must not repair a partially committed job")
                    recovered = fixture.automation("job", job_id, "recover")
                    self.assertEqual(recovered["state"], "queued")
                    self.assertEqual(recovered["attempts"], [])
                    self.assertEqual(specs[0].read_bytes(), original)
                    self.assertEqual([job["job_id"] for job in fixture.automation("plan", support.BATCH)["jobs"]], [job_id])
                    fixture.automation("job", job_id, "recover", expected=1)
                    self.assertFalse(any(fixture.control.glob("started-*.json")))
                finally:
                    fixture.doCleanups()

    def test_planning_after_partial_observation_apply_cannot_create_overlapping_inspection_jobs(self):
        self.f.admit()
        job_id = self.f.planned()["jobs"][0]["job_id"]
        environment = self.f.environment()
        environment["FRAMZIA_SYNTHETIC_INTERRUPT_OBSERVATION"] = "1"
        interrupted = subprocess.run(self.f.argv(("automation", "run-once"), True), cwd=self.f.root, env=environment,
                                     capture_output=True, text=True, encoding="utf-8", timeout=20, check=False)
        self.assertEqual(interrupted.returncode, 86, interrupted.stdout + interrupted.stderr)
        context = self.f.cli("observations", "context", support.BATCH)
        self.assertEqual(sum(entry["observation_status"] == "recorded" for entry in context["items"]), 1)
        self.f.automation("plan", support.BATCH, expected=1)
        self.assertEqual([job["job_id"] for job in self.f.automation("status", support.BATCH)["jobs"]], [job_id])
        lock = self.f.root / "work/v2/.lock"
        owned = lock.read_bytes()
        for unowned in (b"SYNTHETIC ambiguous lock", str(os.getpid()).encode("ascii")):
            with self.subTest(lock_owner=unowned):
                lock.write_bytes(unowned)
                self.f.automation("job", job_id, "recover", expected=1)
                self.assertEqual(lock.read_bytes(), unowned, "Recovery cannot erase an unrelated or ambiguous lock")
        lock.write_bytes(owned)
        recovered = self.f.automation("job", job_id, "recover")
        self.assertEqual(recovered["attempts"][-1]["status"], "interrupted")
        self.assertFalse(lock.exists())
        self.f.automation("plan", support.BATCH)
        self.assertEqual([job["job_id"] for job in self.f.automation("status", support.BATCH)["jobs"]], [job_id])
        self.f.automation("job", job_id, "retry")
        completed = self.f.automation("run-once", synthetic=True)
        self.assertEqual(completed["jobs"][0]["state"], "completed", completed)
        self.assertEqual(len(completed["jobs"][0]["attempts"]), 1)
        context = self.f.cli("observations", "context", support.BATCH)
        self.assertTrue(all(entry["versions"] == 1 for entry in context["items"]))

    def test_running_pause_and_cancel_stop_owned_children_before_recording_their_outcome(self):
        from framzia.v2.automation_store import process_exists
        for action, expected in (("pause", "paused"), ("cancel", "cancelled")):
            with self.subTest(action=action):
                fixture = support.AutomationFixture()
                fixture.setUp()
                try:
                    fixture.admit(timeout_seconds=10)
                    job_id = fixture.planned()["jobs"][0]["job_id"]
                    worker = fixture.start_worker(mode="child")
                    child = fixture.read_json(fixture.started()[0])["pid"]
                    descendant = fixture.control / "descendant-pid.txt"
                    deadline = time.monotonic() + 5
                    while not descendant.exists() and time.monotonic() < deadline:
                        time.sleep(0.025)
                    self.assertTrue(descendant.exists(), "Synthetic native child never started its owned descendant")
                    grandchild = int(descendant.read_text())
                    fixture.automation("job", job_id, action)
                    stdout, stderr = worker.communicate(timeout=20)
                    self.assertEqual(worker.returncode, 0, stdout + stderr)
                    job = fixture.automation("status", support.BATCH, synthetic=True)["jobs"][0]
                    self.assertEqual(job["state"], expected)
                    self.assertFalse(process_exists(child))
                    self.assertFalse(process_exists(grandchild))
                    context = fixture.cli("observations", "context", support.BATCH)
                    self.assertEqual({entry["observation_status"] for entry in context["items"]}, {"uninspected"})
                    if action == "pause":
                        fixture.automation("job", job_id, "resume")
                        completed = fixture.automation("run-once", synthetic=True)
                        self.assertEqual(completed["jobs"][0]["state"], "completed", completed)
                        self.assertEqual(len(completed["jobs"][0]["attempts"]), 2)
                    else:
                        fixture.automation("job", job_id, "resume", expected=1)
                finally:
                    fixture.doCleanups()

    def test_worker_survives_temporary_queue_contention_without_losing_running_attempt(self):
        from contextlib import ExitStack

        from framzia.v2.automation_store import exclusive_lock, process_exists

        self.f.admit(timeout_seconds=10)
        job_id = self.f.planned()["jobs"][0]["job_id"]
        worker = self.f.start_worker()
        child = self.f.read_json(self.f.started()[0])["pid"]
        with ExitStack() as held:
            deadline = time.monotonic() + 2
            while True:
                try:
                    held.enter_context(exclusive_lock(self.f.root, "queue"))
                    break
                except ValueError as error:
                    if "busy" not in str(error).lower() or time.monotonic() >= deadline:
                        raise
                    time.sleep(0.01)
            # Regression: a legitimate concurrent queue mutation must not turn
            # a live runtime attempt into failed or destroy its owned child.
            time.sleep(1)
            self.assertIsNone(worker.poll())
            self.assertTrue(process_exists(child))
        (self.f.control / "release").write_text("continue", encoding="utf-8")
        stdout, stderr = worker.communicate(timeout=20)
        self.assertEqual(worker.returncode, 0, stdout + stderr)
        completed = self.state(job_id)
        self.assertEqual(completed["state"], "completed", completed)
        self.assertEqual(len(completed["attempts"]), 1)


if __name__ == "__main__":
    unittest.main()
