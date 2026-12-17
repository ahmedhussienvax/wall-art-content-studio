"""Negative sensitivity verification for authentic browser matrix harness (N02, D05)."""
import json
import base64
import copy
import hashlib
import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from tests.v2_browser_smoke import AssertionTracker, validate_results_against_registry
from framzia.v2.automation_server import LocalReviewServer

REPO = Path(__file__).resolve().parents[1]
REGISTRY_PATH = REPO / "tests" / "v2_scenario_registry.json"


class BrowserSensitivityNegativeTests(unittest.TestCase):
    def test_failed_artifact_writer_does_not_discard_other_raw_evidence(self):
        from tests.v2_browser_smoke import V2BrowserAuthenticMatrixTests
        with tempfile.TemporaryDirectory(prefix='framzia-retained-evidence-') as temporary:
            case = V2BrowserAuthenticMatrixTests('test_b01_boot_navigate_and_switch_batches')
            case.root = Path(temporary) / 'workspace'
            case.evidence_errors = []
            source = case.root / 'work/v2/malformed-record.json'
            source.parent.mkdir(parents=True)
            original = b'{"SYNTHETIC ONLY incomplete record":'
            source.write_bytes(original)
            output = Path(temporary) / 'evidence'
            output.mkdir()
            case.case_output = output
            case.preview_frame_ids, case.frame_detachments, case.inline_image_proofs = {}, {}, {}
            case.failed_requests, case.preview_capture_errors = [], []
            def interrupted_screenshot():
                raise OSError('SYNTHETIC ONLY screenshot write interruption')
            case.capture_evidence('final.png', interrupted_screenshot)
            case.capture_evidence('disk-records.json', lambda: (output / 'disk-records.json').write_text(json.dumps(case.retained_records()), encoding='utf-8'))
            (output / 'preview-lifecycle.json').write_bytes(b'SYNTHETIC ONLY malformed retained preview capsule')
            case.verify_retained_preview()
            case.capture_evidence('responses.json', lambda: (output / 'responses.json').write_text('[]', encoding='utf-8'))
            record = json.loads((output / 'disk-records.json').read_text(encoding='utf-8'))[str(source.relative_to(case.root))]
            self.assertEqual(base64.b64decode(record['bytes_base64']), original)
            self.assertEqual(record['sha256'], hashlib.sha256(original).hexdigest())
            self.assertIsNone(record['document'])
            self.assertTrue(record['document_error'])
            self.assertEqual({row['operation'] for row in case.evidence_errors},
                             {'final.png', 'decode-retained-record', 'preview-lifecycle-integrity'})
            self.assertEqual((output / 'responses.json').read_text(encoding='utf-8'), '[]')
            self.assertEqual(source.read_bytes(), original)

    def test_duplicate_case_cannot_replace_prior_execution_evidence(self):
        tracker = AssertionTracker(REGISTRY_PATH)
        tracker.start('B01')
        for check in tracker.registry['B01']['required_checks']:
            tracker.record(check, True, evidence={'synthetic_only': 'duplicate reporter regression', 'check': check})
        tracker.finish('B01', viewports=['375x667', '768x1024', '1440x900'], languages=['ltr', 'rtl'])
        retained = copy.deepcopy(tracker.results)
        with self.assertRaisesRegex(ValueError, 'already executed'):
            tracker.start('B01')
        self.assertEqual(tracker.results, retained)

    def test_completed_coverage_rejects_missing_corrupt_or_reused_case_evidence(self):
        """A green case-name registry cannot substitute for independent retained evidence."""
        registry = json.loads(REGISTRY_PATH.read_text(encoding='utf-8'))['scenarios']
        with tempfile.TemporaryDirectory(prefix='framzia-report-evidence-') as temporary:
            root = Path(temporary)
            results = {}
            encoded_image = io.BytesIO()
            Image.new('RGB', (7, 9), '#146890').save(encoded_image, format='PNG')
            image_bytes = encoded_image.getvalue()
            image_sha = hashlib.sha256(image_bytes).hexdigest()
            proof = {'frame_id': 1, 'frame_url': 'http://127.0.0.1:8765/artifacts/SYNTHETIC-ONLY-document',
                     'parent_artifact_id': 'SYNTHETIC-ONLY-document', 'parent_sha256': '1' * 64,
                     'artifact_id': 'SYNTHETIC-ONLY-image', 'artifact_url': 'http://127.0.0.1:8765/artifacts/SYNTHETIC-ONLY-image',
                     'review_token': 'SYNTHETIC ONLY reporter fixture', 'media_type': 'image/png',
                     'sha256': image_sha, 'registered_sha256': image_sha, 'width': 7, 'height': 9,
                     'current_source_sha256': image_sha,
                     'source_selection': {'data_url_density': 1, 'sizes': '', 'picture_sources': []},
                     'bytes_base64': base64.b64encode(image_bytes).decode('ascii'), 'captured_at': 2}
            detached = {'frame_id': 1, 'frame_url': proof['frame_url'], 'detached_at': 3}
            accepted = {**{key: value for key, value in proof.items() if key != 'bytes_base64'},
                        'proof_file': 'preview-lifecycle.json', 'request_started_at': 1, 'frame_detached': detached}
            for sid, definition in registry.items():
                artifacts = {}
                lifecycle = {'schema_version': 1, 'kind': 'owned-preview-lifecycle', 'capture_errors': [],
                             'frames': [{'frame_id': 1, 'detached': detached, 'images': [proof]}] if sid == 'B11' else [],
                             'accepted_cancellations': [accepted] if sid == 'B11' else []}
                for filename in ('final.png', 'trace.zip', 'disk-records.json', 'responses.json', 'preview-lifecycle.json'):
                    path = root / sid / filename
                    path.parent.mkdir(exist_ok=True)
                    if filename == 'disk-records.json':
                        raw_record = json.dumps({'synthetic_only': sid}).encode()
                        path.write_text(json.dumps({'synthetic-record.json': {
                            'document': json.loads(raw_record), 'sha256': hashlib.sha256(raw_record).hexdigest(),
                            'bytes_base64': base64.b64encode(raw_record).decode('ascii')}}), encoding='utf-8')
                    elif filename == 'preview-lifecycle.json':
                        path.write_text(json.dumps(lifecycle), encoding='utf-8')
                    else:
                        path.write_bytes(('SYNTHETIC ONLY ' + sid + filename).encode())
                    artifacts[filename] = {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
                results[sid] = {'id': sid, 'status': 'PASS', 'checks_passed': definition['required_checks'],
                    'executed_checks': {name: {'passed': True, 'evidence': {'synthetic_only': sid}} for name in definition['required_checks']},
                    'viewports_tested': definition['viewports'], 'languages_tested': definition['languages'], 'artifacts': artifacts,
                    'verified_inline_cancellation_count': len(lifecycle['accepted_cancellations'])}
            validate_results_against_registry(REGISTRY_PATH, results)
            for kind in ('missing-check-evidence', 'missing-viewport', 'wrong-id', 'reused-artifact', 'wrong-digest'):
                with self.subTest(kind=kind):
                    changed = copy.deepcopy(results)
                    if kind == 'missing-check-evidence':
                        changed['B06']['executed_checks'].pop(registry['B06']['required_checks'][0])
                    elif kind == 'missing-viewport':
                        changed['B06']['viewports_tested'] = ['1440x900']
                    elif kind == 'wrong-id':
                        changed['B06']['id'] = 'B07'
                    elif kind == 'reused-artifact':
                        changed['B06']['artifacts']['final.png'] = changed['B01']['artifacts']['final.png']
                    else:
                        changed['B06']['artifacts']['final.png']['sha256'] = '0' * 64
                    with self.assertRaises(AssertionError):
                        validate_results_against_registry(REGISTRY_PATH, changed)
            lifecycle_path = Path(results['B11']['artifacts']['preview-lifecycle.json']['path'])
            intact_lifecycle = lifecycle_path.read_bytes()
            for kind in ('missing-proof-bytes', 'wrong-image-bytes', 'wrong-natural-dimensions', 'proof-after-detachment',
                         'wrong-owned-frame', 'missing-owned-image-proof', 'non-finite-capture-time',
                         'non-finite-request-time', 'non-finite-detach-time', 'wrong-detach-record',
                         'wrong-current-source', 'wrong-candidate-density', 'non-numeric-candidate-density',
                         'residual-picture-selector'):
                with self.subTest(kind=kind):
                    altered = json.loads(intact_lifecycle)
                    image = altered['frames'][0]['images'][0]
                    if kind == 'missing-proof-bytes':
                        image.pop('bytes_base64')
                    elif kind == 'wrong-image-bytes':
                        image['bytes_base64'] = base64.b64encode(b'SYNTHETIC ONLY corrupt image bytes').decode('ascii')
                    elif kind == 'wrong-natural-dimensions':
                        image['width'] = 8
                    elif kind == 'proof-after-detachment':
                        image['captured_at'] = 4
                    elif kind == 'wrong-owned-frame':
                        image['frame_id'] = 2
                    elif kind == 'missing-owned-image-proof':
                        altered['frames'][0]['images'] = []
                    elif kind == 'non-finite-capture-time':
                        image['captured_at'] = float('nan')
                        altered['accepted_cancellations'][0]['captured_at'] = float('nan')
                    elif kind == 'non-finite-request-time':
                        altered['accepted_cancellations'][0]['request_started_at'] = float('nan')
                    elif kind == 'non-finite-detach-time':
                        altered['frames'][0]['detached']['detached_at'] = float('nan')
                        altered['accepted_cancellations'][0]['frame_detached']['detached_at'] = float('nan')
                    elif kind == 'wrong-detach-record':
                        altered['accepted_cancellations'][0]['frame_detached']['detached_at'] = 9
                    elif kind == 'wrong-current-source':
                        image['current_source_sha256'] = '0' * 64
                    elif kind == 'wrong-candidate-density':
                        image['source_selection']['data_url_density'] = 2
                    elif kind == 'non-numeric-candidate-density':
                        image['source_selection']['data_url_density'] = True
                    else:
                        image['source_selection']['picture_sources'] = [{'srcset': 'SYNTHETIC ONLY wrong source 2x', 'sizes': '800px'}]
                    lifecycle_path.write_text(json.dumps(altered), encoding='utf-8')
                    changed = copy.deepcopy(results)
                    changed['B11']['artifacts']['preview-lifecycle.json']['sha256'] = hashlib.sha256(lifecycle_path.read_bytes()).hexdigest()
                    with self.assertRaises(AssertionError):
                        validate_results_against_registry(REGISTRY_PATH, changed)
                    lifecycle_path.write_bytes(intact_lifecycle)
            record_path = Path(results['B06']['artifacts']['disk-records.json']['path'])
            intact_record_bytes = record_path.read_bytes()
            incomplete_record = json.loads(intact_record_bytes)
            incomplete_record['synthetic-record.json'].pop('sha256')
            record_path.write_text(json.dumps(incomplete_record), encoding='utf-8')
            changed = copy.deepcopy(results)
            changed['B06']['artifacts']['disk-records.json']['sha256'] = hashlib.sha256(record_path.read_bytes()).hexdigest()
            with self.assertRaisesRegex(AssertionError, 'missing retained record'):
                validate_results_against_registry(REGISTRY_PATH, changed)
            record_path.write_bytes(intact_record_bytes)
            for invalid_kind in ('malformed-json', 'invalid-base64'):
                with self.subTest(invalid_kind=invalid_kind):
                    invalid = json.loads(intact_record_bytes)
                    invalid['synthetic-record.json']['bytes_base64'] = '!not-base64!'
                    record_path.write_bytes(b'not-json' if invalid_kind == 'malformed-json' else json.dumps(invalid).encode())
                    changed = copy.deepcopy(results)
                    changed['B06']['artifacts']['disk-records.json']['sha256'] = hashlib.sha256(record_path.read_bytes()).hexdigest()
                    with self.assertRaisesRegex(AssertionError, 'could not be decoded|invalid retained record byte encoding'):
                        validate_results_against_registry(REGISTRY_PATH, changed)
                    record_path.write_bytes(intact_record_bytes)
            path = Path(results['B06']['artifacts']['final.png']['path'])
            path.unlink()
            with self.assertRaises(AssertionError):
                validate_results_against_registry(REGISTRY_PATH, results)
    def test_tracker_fails_scenario_if_required_assertion_omitted(self):
        """Tracker refuses PASS if a required assertion was not executed."""
        tracker = AssertionTracker(REGISTRY_PATH)
        tracker.start("B01")
        # Record only 4 out of 5 required checks (omit 'no_unexpected_errors')
        tracker.record("assets_loaded", True, evidence="title ok")
        tracker.record("csrf_session", True, evidence="token ok")
        tracker.record("batch_switch", True, evidence="switch ok")
        tracker.record("no_cross_batch_leak", True, evidence="empty ok")

        with self.assertRaises(AssertionError) as ctx:
            tracker.finish("B01", viewports=["375x667", "768x1024", "1440x900"], languages=["ltr", "rtl"])
        self.assertIn("missing required executed assertions", str(ctx.exception))
        self.assertIn("no_unexpected_errors", str(ctx.exception))

    def test_tracker_fails_scenario_if_check_marked_failed(self):
        """Tracker marks scenario as FAIL if any check passed=False."""
        tracker = AssertionTracker(REGISTRY_PATH)
        tracker.start("B02")
        tracker.record("independent_reread", True, evidence="reread ok")
        tracker.record("hidden_limits_preserved", True, evidence="limits ok")
        tracker.record("invalid_blocked", False, evidence="invalid input accepted unexpectedly")
        tracker.record("execution_disabled_by_default", True, evidence="disabled ok")
        tracker.record("stale_preview_apply_refused", True, evidence="stale refused")

        with self.assertRaises(AssertionError) as ctx:
            tracker.finish("B02", viewports=["1440x900"], languages=["ltr"])
        self.assertIn("invalid_blocked", str(ctx.exception))

    def test_tracker_refuses_generic_assertion_passed_string(self):
        """Tracker rejects generic default evidence string."""
        tracker = AssertionTracker(REGISTRY_PATH)
        tracker.start("B03")
        with self.assertRaises(ValueError) as ctx:
            tracker.record("source_product_ids_match", True, evidence="ASSERTION_PASSED")
        self.assertIn("must provide authentic non-generic evidence", str(ctx.exception))

    def test_tracker_fails_if_required_viewport_omitted(self):
        """Tracker fails if required viewport is omitted from execution."""
        tracker = AssertionTracker(REGISTRY_PATH)
        tracker.start("B01")
        for check in ("assets_loaded", "csrf_session", "batch_switch", "no_cross_batch_leak", "no_unexpected_errors"):
            tracker.record(check, True, evidence=f"ok: {check}")

        with self.assertRaises(AssertionError) as ctx:
            # Omit 375x667 and 768x1024
            tracker.finish("B01", viewports=["1440x900"], languages=["ltr", "rtl"])
        self.assertIn("missing required tested viewports", str(ctx.exception))

    def test_tracker_fails_if_required_language_omitted(self):
        """Tracker fails if required language is omitted from execution."""
        tracker = AssertionTracker(REGISTRY_PATH)
        tracker.start("B01")
        for check in ("assets_loaded", "csrf_session", "batch_switch", "no_cross_batch_leak", "no_unexpected_errors"):
            tracker.record(check, True, evidence=f"ok: {check}")

        with self.assertRaises(AssertionError) as ctx:
            # Omit rtl
            tracker.finish("B01", viewports=["375x667", "768x1024", "1440x900"], languages=["ltr"])
        self.assertIn("missing required tested languages", str(ctx.exception))

    def test_b06_real_server_save_refusal_returns_409_and_prevents_persistence(self):
        """B06: Server route fault/refusal returns HTTP 409, does not persist title, and test fails."""
        import threading
        import urllib.request
        import urllib.error
        with tempfile.TemporaryDirectory(prefix="framzia-sens-") as tmp:
            root = Path(tmp)
            batch = "Batch_001"
            (root / "work" / "v2" / batch).mkdir(parents=True)
            server = LocalReviewServer(root, 0)
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
            thread.start()
            try:
                origin = server.origin
                csrf_token = server.csrf_token

                # Attempt save-article-draft with stale revision
                req_data = {
                    "action": "save-article-draft",
                    "batch": batch,
                    "candidate_id": "cand_01",
                    "template_id": "tmpl_01",
                    "language": "ar",
                    "expected_revision": "deadbeef" * 8,
                    "article": "# Refused Title\n\nBody",
                    "metadata": {"seo_title": "Refused Title", "language": "ar"},
                }
                req = urllib.request.Request(
                    f"{origin}/api/action",
                    data=json.dumps(req_data).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": origin, "X-Framzia-Token": csrf_token},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req)
                self.assertEqual(ctx.exception.code, 409)
                error_body = json.loads(ctx.exception.read().decode("utf-8"))
                self.assertFalse(error_body.get("ok"))
                self.assertEqual(error_body.get("diagnostic_code"), "STALE_REVISION")

                # Verify refused title is NOT on disk
                meta_file = root / "work" / "v2" / batch / "articles" / "cand_01" / "tmpl_01" / "drafts" / "ar" / "metadata.json"
                self.assertFalse(meta_file.exists())
            finally:
                server.shutdown()
                server.server_close()

    def test_b11_all_409_mutation_fault_fails_and_records_no_approval(self):
        """B11: Real HTTP 409 mutation fault on /api/decision refuses and records zero decisions."""
        import threading
        import urllib.request
        import urllib.error
        with tempfile.TemporaryDirectory(prefix="framzia-sens-") as tmp:
            root = Path(tmp)
            batch = "Batch_001"
            (root / "work" / "v2" / batch).mkdir(parents=True)
            server = LocalReviewServer(root, 0)
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
            thread.start()
            try:
                origin = server.origin
                csrf_token = server.csrf_token

                # Send decision with stale / non-existent review token
                req_data = {
                    "selection": {"batch": batch, "stage": "creative", "candidate_id": "cand_01"},
                    "expected_hash": "a" * 64,
                    "review_token": "stale-token-409",
                    "decision": "approve",
                    "reviewer": "Operator",
                    "evidence": "SYNTHETIC TEST",
                }
                req = urllib.request.Request(
                    f"{origin}/api/decision",
                    data=json.dumps(req_data).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": origin, "X-Framzia-Token": csrf_token},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req)
                self.assertEqual(ctx.exception.code, 409)

                # Verify no decision record exists on disk
                v2_work = root / "work" / "v2" / batch
                decision_files = list(v2_work.rglob("*.json"))
                self.assertEqual(len([p for p in decision_files if "decisions" in p.parts]), 0)

                # Verify tracker cannot record approval success under 409 fault
                tracker = AssertionTracker(REGISTRY_PATH)
                tracker.start("B11")
                tracker.record("real_approve_persisted", False, evidence="HTTP 409 Stale review token")
                tracker.record("real_reject_persisted", False, evidence="HTTP 409 Stale review token")
                tracker.record("real_request_changes_persisted", False, evidence="HTTP 409 Stale review token")
                tracker.record("independent_backend_reread", False, evidence="0 decision records on disk")
                tracker.record("stale_tokens_refused", True, evidence="HTTP 409 Conflict verified")

                with self.assertRaises(AssertionError) as tracker_err:
                    tracker.finish("B11", viewports=["1440x900"], languages=["rtl", "ltr"])
                self.assertIn("real_approve_persisted", str(tracker_err.exception))
            finally:
                server.shutdown()
                server.server_close()

    def test_registry_validator_rejects_missing_scenario(self):
        """Registry validation rejects results missing an entire scenario."""
        results = {}
        with self.assertRaises(AssertionError) as ctx:
            validate_results_against_registry(REGISTRY_PATH, results)
        self.assertIn("Missing required scenario", str(ctx.exception))

    def test_registry_validator_rejects_missing_constituent_check(self):
        """Registry validation rejects scenario with incomplete check list."""
        reg = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        results = {}
        for sid, defn in reg["scenarios"].items():
            checks = defn["required_checks"][:]
            if sid == "B11":
                # Omit 'real_approve_persisted' (e.g. simulate approval fallback to reject)
                checks = [c for c in checks if c != "real_approve_persisted"]
            results[sid] = {"status": "PASS", "checks_passed": checks}

        with self.assertRaises(AssertionError) as ctx:
            validate_results_against_registry(REGISTRY_PATH, results)
        self.assertIn("B11", str(ctx.exception))
        self.assertIn("real_approve_persisted", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
