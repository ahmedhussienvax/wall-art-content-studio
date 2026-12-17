"""Unit tests for unified read-only setup and machine diagnostics."""
import json
from pathlib import Path
import tempfile
import unittest

from framzia.v2.diagnostics import (
    check_allowances,
    check_configuration_validity,
    check_interpreter,
    check_native_runtime,
    check_probe_and_restore,
    check_workspace_paths,
    discover_executable_candidates,
    format_diagnostic_summary,
    run_diagnostics,
)


class V2DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.repo = Path(__file__).resolve().parents[1]

    def test_check_interpreter(self):
        res = check_interpreter()
        self.assertTrue(res["supported"])
        self.assertTrue(res["pillow_installed"])
        self.assertTrue(res["ready"])
        self.assertEqual(res["issues"], [])

    def test_check_workspace_paths(self):
        with tempfile.TemporaryDirectory(prefix="framzia-diag-ws-") as temp_dir:
            ws = Path(temp_dir)
            (ws / "inbox").mkdir(parents=True)
            (ws / "work").mkdir(parents=True)
            res = check_workspace_paths(ws)
            self.assertTrue(res["ready"])
            self.assertTrue(res["paths"]["work"]["writable"])
            self.assertTrue(res["paths"]["inbox"]["writable"])

            # Test when inbox is missing
            (ws / "inbox").rmdir()
            res_missing = check_workspace_paths(ws)
            self.assertFalse(res_missing["ready"])
            self.assertFalse(res_missing["paths"]["inbox"]["exists"])

    def test_discover_executable_candidates_rejects_shims(self):
        candidates = discover_executable_candidates()
        # Any candidate with .cmd, .bat, .ps1 must have acceptable=False and is_shim=True
        for c in candidates:
            if c["path"].lower().endswith((".cmd", ".bat", ".ps1")):
                self.assertTrue(c["is_shim"])
                self.assertFalse(c["acceptable"])

    def test_synthetic_diagnostics_scenarios(self):
        with tempfile.TemporaryDirectory(prefix="framzia-diag-test-") as temp_dir:
            ws = Path(temp_dir)
            (ws / "inbox" / "Batch_001").mkdir(parents=True)
            (ws / "work" / "v2" / "automation").mkdir(parents=True)
            (ws / "exports").mkdir(parents=True)

            # Scenario 1: missing configuration
            diag_missing_cfg = run_diagnostics(ws, batch="Batch_001")
            self.assertFalse(diag_missing_cfg["ready"])
            self.assertFalse(diag_missing_cfg["configuration"]["exists"])
            self.assertTrue(any("missing" in i.lower() for i in diag_missing_cfg["all_issues"]))

            # Scenario 2: invalid configuration envelope
            config_file = ws / "work" / "v2" / "automation" / "config.json"
            config_file.write_text('{"invalid": true}', encoding="utf-8")
            diag_bad_cfg = run_diagnostics(ws)
            self.assertFalse(diag_bad_cfg["configuration"]["valid"])
            self.assertTrue(any("invalid" in i.lower() for i in diag_bad_cfg["all_issues"]))

            # Scenario 3: valid configuration but disabled admission and missing probe
            valid_cfg = {
                "schema_version": 2,
                "kind": "automation-config",
                "enabled": False,
                "model": "anthropic/claude-3-7-sonnet",
                "executable": None,
                "usage_policy": "calls-only",
                "max_reported_cost_usd": None,
                "limits": {
                    "max_queued_jobs": 100, "max_attempts": 2, "max_calls_per_run": 1, "max_total_calls": 20,
                    "concurrency": 1, "timeout_seconds": 180, "max_input_bytes": 32 * 1024 * 1024,
                    "max_output_bytes": 1024 * 1024, "max_log_bytes": 256 * 1024,
                    "max_storage_bytes": 512 * 1024 * 1024, "observation_group_size": 12, "retry_backoff_seconds": 15
                }
            }
            config_file.write_text(json.dumps(valid_cfg), encoding="utf-8")
            diag_disabled = run_diagnostics(ws)
            self.assertTrue(diag_disabled["configuration"]["valid"])
            self.assertFalse(diag_disabled["ready"])  # disabled runtime
            self.assertFalse(diag_disabled["probe_and_restore"]["probe"]["present"])

            # Formatter check: readable summary contains all key sections
            summary_text = format_diagnostic_summary(diag_disabled)
            self.assertIn("=== Framzia System Setup Diagnostics ===", summary_text)
            self.assertIn("1. Interpreter & Dependencies:", summary_text)
            self.assertIn("2. Workspace Paths & Writability:", summary_text)
            self.assertIn("3. Configuration & Runtime Admission:", summary_text)
            self.assertIn("4. OpenCode Native Executable:", summary_text)
            self.assertIn("Actionable Issues", summary_text)


if __name__ == "__main__":
    unittest.main()
