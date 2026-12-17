"""Native ACP boundary tests use a labelled subprocess, not a real model."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import stage6_support as support
from PIL import Image

from framzia.storage import digest_bytes, digest_json
from framzia.v2.automation_config import (
    config_fingerprint,
    default_config,
    native_executable,
    validated_config,
)
from framzia.v2.automation_runtime import RuntimeFailure, execute_runtime
from framzia.v2.automation_store import process_exists
from framzia.v2.owner_setup import (
    apply_setup,
    default_setup_draft,
    preview_setup,
    save_setup_draft,
)


class NativeConfigurationTests(unittest.TestCase):
    def test_old_configs_keep_identity_and_native_model_requires_explicit_backend(self):
        legacy = default_config()
        legacy["model"] = "provider/model"
        self.assertEqual(config_fingerprint(validated_config(legacy)), digest_json(legacy))
        native = {**legacy, "backend": "antigravity", "model": "gemini-4-hydrogen-high"}
        self.assertIs(validated_config(native), native)
        self.assertNotEqual(config_fingerprint(native), config_fingerprint(legacy))
        for configuration in ({**native, "model": "provider/model"}, {**native, "backend": []}, {**native, "backend": "unknown"}):
            with self.subTest(configuration=configuration), self.assertRaises(ValueError):
                validated_config(configuration)

    def test_backend_rejects_other_native_names_and_shell_shims(self):
        with tempfile.TemporaryDirectory() as directory:
            for filename in ("opencode.exe", "agy.cmd", "python.exe"):
                candidate = Path(directory) / filename
                candidate.write_bytes(b"SYNTHETIC ONLY not executed")
                with self.subTest(filename=filename), self.assertRaises(ValueError):
                    native_executable({**default_config(), "backend": "antigravity", "executable": str(candidate)})

    def test_owner_setup_preserves_backend_and_hidden_limits_without_enabling_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            draft = default_setup_draft()
            draft["runtime"].update(backend="antigravity", model="gemini-4-hydrogen-high", usage_policy="calls-only")
            draft["runtime"]["limits"]["max_calls_per_run"] = 3
            save_setup_draft(root, "Batch_001", draft)
            preview = preview_setup(root, "Batch_001")
            self.assertEqual(preview["runtime_changes"]["backend"]["proposed"], "antigravity")
            apply_setup(root, "Batch_001", preview_authority=preview["preview_authority"])
            applied = json.loads((root / "work/v2/automation/config.json").read_bytes())
            self.assertEqual(applied["backend"], "antigravity")
            self.assertEqual(applied["limits"]["max_calls_per_run"], 3)
            self.assertFalse(applied["enabled"])


class NativeTransportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="framzia-native-acp-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.control = self.root / "synthetic-control"
        self.control.mkdir()
        image = Image.new("RGB", (24, 16), "magenta")
        image.paste("lime", (12, 0, 24, 16))
        image.save(self.root / "image.png")
        reference = {"path": "image.png", "media_type": "image/png", "sha256": digest_bytes((self.root / "image.png").read_bytes())}
        inputs = {"attachments": [reference], "context": {"synthetic_only": True}}
        spec = {"task": "visual-check", "batch": "synthetic-native", "inputs": inputs, "input_fingerprint": digest_json(inputs)}
        self.job = {"job_id": digest_json(spec), "spec": spec}
        self.config = {**default_config(), "backend": "antigravity", "model": "synthetic-model", "usage_policy": "calls-only"}
        self.config["limits"].update(timeout_seconds=3)

    def execute(self, mode="success", control=None):
        environment = {"FRAMZIA_SYNTHETIC_MODE": mode, "FRAMZIA_SYNTHETIC_CONTROL": str(self.control),
                       "FRAMZIA_SYNTHETIC_OUTSIDE": str(self.root / "private-sentinel.txt")}
        command = [sys.executable, "-B", str(Path(__file__).with_name("stage6_acp_fixture.py"))]
        with patch.dict(os.environ, environment), patch("framzia.v2.automation_runtime.native_command", return_value=command):
            return execute_runtime(self.root, self.job, {"config": self.config, "folder": self.root / ("runtime-" + mode),
                "control": control or (lambda process: None)})

    def test_full_image_bytes_and_fragmented_json_return_only_the_validated_envelope(self):
        completed = self.execute()
        self.assertEqual(completed["draft"]["job_id"], self.job["job_id"])
        self.assertEqual(completed["draft"]["input_fingerprint"], self.job["spec"]["input_fingerprint"])
        self.assertAlmostEqual(completed["usage"]["cost_usd"], 0.004)
        invoked = json.loads(next(self.control.glob("started-*.json")).read_bytes())
        self.assertEqual(invoked["images"][0]["sha256"], self.job["spec"]["inputs"]["attachments"][0]["sha256"])
        self.assertEqual(invoked["images"][0]["size"], [24, 16])
        self.assertIn("--include-default-customizations=false", invoked["argv"])
        self.assertNotIn("--dangerously-skip-permissions", invoked["argv"])
        self.assertFalse((self.root / "runtime-success/synthetic-native-output.txt").exists())
        self.assertFalse(process_exists(invoked["pid"]))

    def test_missing_image_capability_or_model_never_reaches_generation(self):
        for mode in ("no-image", "unavailable-model"):
            with self.subTest(mode=mode), self.assertRaises(RuntimeFailure) as failure:
                self.execute(mode)
            self.assertEqual(failure.exception.category, "input")
        self.assertFalse(any(self.control.glob("started-*.json")))

    def test_tool_and_host_requests_cannot_read_or_replace_private_files(self):
        private = self.root / "private-sentinel.txt"
        authored = b"SYNTHETIC private content must never reach the runtime"
        private.write_bytes(authored)
        for mode in ("host-read", "host-write", "terminal", "permission", "tool-call"):
            with self.subTest(mode=mode), self.assertRaises(RuntimeFailure) as failure:
                self.execute(mode)
            self.assertEqual(failure.exception.category, "input")
            self.assertEqual(private.read_bytes(), authored)
            self.assertNotIn(authored, (self.root / ("runtime-" + mode) / "stdout.jsonl").read_bytes())

    def test_malformed_and_excessive_outputs_keep_bounded_failure_evidence(self):
        self.config["limits"].update(max_output_bytes=8192, max_log_bytes=1024)
        for mode in ("malformed", "oversized", "oversized-log", "native-log"):
            with self.subTest(mode=mode), self.assertRaises(RuntimeFailure) as failure:
                self.execute(mode)
            self.assertEqual(failure.exception.category, "validation")
            folder = self.root / ("runtime-" + mode)
            self.assertLessEqual((folder / "stdout.jsonl").stat().st_size, 8192)
            self.assertLessEqual((folder / "stderr.log").stat().st_size, 1024)

    def test_timeout_and_cancel_stop_the_owned_peer_and_descendant(self):
        self.config["limits"]["timeout_seconds"] = 1
        with self.assertRaises(RuntimeFailure) as failure:
            self.execute("timeout")
        self.assertEqual(failure.exception.category, "retryable")
        self.config["limits"]["timeout_seconds"] = 5
        marker = self.control / "descendant-pid.txt"
        with self.assertRaises(RuntimeFailure) as failure:
            self.execute("child", control=lambda process: "cancelled" if marker.exists() else None)
        self.assertEqual(failure.exception.category, "cancelled")
        self.assertFalse(process_exists(int(marker.read_text())))
        for started in self.control.glob("started-*.json"):
            self.assertFalse(process_exists(json.loads(started.read_bytes())["pid"]))

    def test_stalled_peer_cannot_block_timeout_while_sending_a_large_image(self):
        source = self.root / "large.png"
        Image.effect_noise((1024, 1024), 100).convert("RGB").save(source)
        attachment = self.job["spec"]["inputs"]["attachments"][0]
        attachment.update(path="large.png", sha256=digest_bytes(source.read_bytes()))
        self.config["limits"]["timeout_seconds"] = 1
        with self.assertRaises(RuntimeFailure) as failure:
            self.execute("blocked-input")
        self.assertEqual(failure.exception.category, "retryable")


class NativeWorkerTests(unittest.TestCase):
    def setUp(self):
        self.f = support.AutomationFixture()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.configure(timeout_seconds=10)
        configuration = self.f.read_json(self.f.config_path)
        configuration.update(backend="antigravity", model="synthetic-model")
        self.f.write_json(self.f.config_path, configuration)
        self.f.automation("configure", self.f.config_path.name, synthetic=True)

    def admit(self, **limits):
        config = self.f.read_json(self.f.config_path)
        config["limits"].update(limits)
        self.f.write_json(self.f.config_path, config)
        self.f.automation("configure", self.f.config_path.name, synthetic=True)
        self.assertTrue(self.f.automation("probe", synthetic=True)["passed"])
        for started in self.f.control.glob("started-*.json"):
            started.unlink()

    def test_unproven_runtime_is_blocked_then_probe_and_budget_govern_real_import(self):
        planned = self.f.planned()
        rejected = self.f.automation("run-once", synthetic=True)
        self.assertEqual(rejected["jobs"][0]["state"], "needs-input")
        self.assertFalse(any(self.f.control.glob("started-*.json")))
        self.admit(max_total_calls=2)
        refreshed = self.f.planned()
        self.assertNotEqual(refreshed["jobs"][0]["job_id"], planned["jobs"][0]["job_id"])
        finished = self.f.automation("run-once", synthetic=True)
        self.assertEqual(finished["jobs"][0]["state"], "completed")
        states = self.f.cli("observations", "context", support.BATCH)
        self.assertEqual({entry["observation_status"] for entry in states["items"]}, {"recorded"})
        self.assertFalse(any((self.f.root / "work/v2").glob("**/decisions/**/versions/*.json")))
        Image.new("RGB", (96, 128), "orange").save(self.f.batch / "synthetic-0.png")
        self.f.planned()
        exhausted = self.f.automation("run-once", synthetic=True)
        self.assertEqual(exhausted["jobs"][0]["state"], "needs-input")
        self.assertEqual(exhausted["jobs"][0]["attempts"], [])
        self.assertEqual(self.f.automation("status", support.BATCH, synthetic=True)["runtime"]["usage"]["calls"], 2)

    def test_retained_candidate_reconciliation_preserves_edits_without_a_new_call(self):
        self.admit()
        self.f.planned()
        self.f.automation("run-once", synthetic=True)
        for started in self.f.control.glob("started-*.json"):
            started.unlink()
        job, payload = self.f.candidate_job()
        draft = self.f.root / "work/v2" / support.BATCH / "candidates.automation.draft.json"
        original = draft.read_bytes() if draft.exists() else None
        worker = self.f.start_worker(payload=payload)
        self.f.started()
        authored = b'{"SYNTHETIC editor version":"keep this exact content"}'
        draft.write_bytes(authored)
        (self.f.control / "release").write_text("continue", encoding="utf-8")
        stdout, stderr = worker.communicate(timeout=20)
        self.assertEqual(worker.returncode, 0, stdout + stderr)
        self.assertEqual(draft.read_bytes(), authored)
        latest = next(entry for entry in self.f.automation("status", support.BATCH, synthetic=True)["jobs"] if entry["job_id"] == job["job_id"])
        self.assertEqual(latest["state"], "needs-input")
        attempts = len(latest["attempts"])
        if original is None:
            draft.unlink()
        else:
            draft.write_bytes(original)
        self.f.automation("job", job["job_id"], "resume")
        retried = self.f.automation("run-once", synthetic=True)
        self.assertEqual(retried["jobs"][0]["state"], "needs-review", retried)
        self.assertEqual(len(retried["jobs"][0]["attempts"]), attempts)


if __name__ == "__main__":
    unittest.main()
