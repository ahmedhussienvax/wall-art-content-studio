"""Authentic Playwright browser test matrix (B01–B20) against live LocalReviewServer (Finding F05, N02)."""
import argparse
import base64
import binascii
import copy
from contextlib import contextmanager
import hashlib
from importlib.metadata import version as package_version
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageOps
from playwright.sync_api import Error as BrowserError, sync_playwright

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).parent))

import stage5_support
from framzia.v2.automation_config import default_config
from framzia.v2.automation_server import LocalReviewServer
from framzia.v2.automation_store import enqueue, transition
from framzia.storage import digest_json


OUTPUT_DIR = Path(os.environ.get('FRAMZIA_BROWSER_OUTPUT', '.tmp/browser-report'))


class AssertionTracker:
    def __init__(self, registry_path):
        self.registry = json.loads(Path(registry_path).read_text(encoding="utf-8"))["scenarios"]
        self.results = {}
        self.active_scenario = None
        self.active_checks = {}
        self.started_scenarios = set()

    def start(self, scenario_id):
        if scenario_id not in self.registry:
            raise ValueError(f"Unknown scenario_id: {scenario_id}")
        if scenario_id in self.started_scenarios:
            raise ValueError(f"Scenario {scenario_id} was already executed; repeated cases cannot replace retained evidence.")
        if self.active_scenario is not None:
            raise ValueError(f"Scenario {self.active_scenario} is still active.")
        self.started_scenarios.add(scenario_id)
        self.active_scenario = scenario_id
        self.active_checks = {}

    def record(self, check_name, passed, evidence=None):
        if not self.active_scenario:
            raise RuntimeError("Cannot record check when no scenario is active.")
        if evidence is None or str(evidence).strip() in ("", "ASSERTION_PASSED"):
            raise ValueError(f"Assertion '{check_name}' must provide authentic non-generic evidence.")
        self.active_checks[check_name] = {
            "passed": bool(passed),
            "evidence": str(evidence),
            "timestamp": time.time(),
        }

    def finish(self, scenario_id, viewports=None, languages=None, details=None):
        if scenario_id != self.active_scenario:
            raise ValueError(f"Active scenario was {self.active_scenario}, cannot finish {scenario_id}")
        reqs = self.registry[scenario_id]["required_checks"]
        missing = [c for c in reqs if c not in self.active_checks or not self.active_checks[c]["passed"]]
        if missing:
            self.results[scenario_id] = {
                "id": scenario_id,
                "title": self.registry[scenario_id]["title"],
                "status": "FAIL",
                "missing_checks": missing,
                "executed_checks": self.active_checks,
                "viewports_tested": viewports or [],
                "languages_tested": languages or [],
                "details": details or {},
            }
            raise AssertionError(f"Scenario {scenario_id} missing required executed assertions: {missing}")

        req_vps = self.registry[scenario_id].get("viewports", [])
        missing_vps = [v for v in req_vps if v not in (viewports or [])]
        if missing_vps:
            raise AssertionError(f"Scenario {scenario_id} missing required tested viewports: {missing_vps}")
        req_langs = self.registry[scenario_id].get("languages", [])
        missing_langs = [l for l in req_langs if l not in (languages or [])]
        if missing_langs:
            raise AssertionError(f"Scenario {scenario_id} missing required tested languages: {missing_langs}")

        self.results[scenario_id] = {
            "id": scenario_id,
            "title": self.registry[scenario_id]["title"],
            "status": "PASS",
            "checks_passed": [c for c in reqs],
            "executed_checks": self.active_checks,
            "viewports_tested": viewports or [],
            "languages_tested": languages or [],
            "details": details or {},
        }
        self.active_scenario = None
        self.active_checks = {}


TRACKER = AssertionTracker(REPO / "tests" / "v2_scenario_registry.json")


class V2BrowserAuthenticMatrixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = stage5_support.EditorialFixture()
        cls.fixture.setUp()
        cls.root = cls.fixture.root
        cls.batch = cls.fixture.batch.name
        cls.fixture.prepare_editorial(count=6, prepare_drafts=True)

        cand_a = cls.fixture.candidates[0]
        cand_b = copy.deepcopy(cand_a)
        cand_b["candidate_id"] = "stage4-6-alt"
        cand_b["proposal"]["proposal_id"] = "stage4-6-alt"
        cand_b["proposal"]["name"] = "Alternative Living Room Study"
        cand_b["proposal"]["rationale"] = "Dynamic secondary curation with vertical emphasis; uncertain lighting temperature across masters; low contrast study excluded from focal placement"
        original_assignments = copy.deepcopy(cand_b['proposal']['assignments'])
        for assignment, alternative in zip(cand_b['proposal']['assignments'], reversed(original_assignments)):
            assignment['source_sha256'] = alternative['source_sha256']
            assignment['product_id'] = alternative['product_id']
        cls.fixture.candidates = [cand_a, cand_b]
        cls.fixture.submit_candidates()
        cls.fixture.article_command("brief", "--refresh")
        for language in ('ar', 'en'):
            metadata_path = cls.fixture.draft(language, 'metadata.json')
            metadata = cls.fixture.read_json(metadata_path)
            metadata.update({'author': 'SYNTHETIC ONLY existing author', 'robots': 'index, follow',
                             'internal_links': [{'url': 'https://framzia.com/product/synthetic-stage3-0',
                               'anchor': 'لوحة تجريبية 1' if language == 'ar' else 'SYNTHETIC ONLY artwork 1'}]})
            cls.fixture.write_json(metadata_path, metadata)
        cls.fixture.submit_articles()

        b2_dir = cls.root / "inbox" / "Batch_002"
        b2_dir.mkdir(parents=True, exist_ok=True)
        for i in range(3):
            im = Image.new("RGB", (120 + i * 10, 140), (40 + i * 30, 80, 120))
            draw = ImageDraw.Draw(im)
            draw.rectangle((0, 0, 10, 139), fill="cyan")
            im.save(b2_dir / f"synthetic-{i}.png")
        cls.fixture.cli("prepare", "Batch_002")

        q_limits = default_config()["limits"]
        cls.spec_sample = {
            "schema_version": 2,
            "kind": "automation-job-spec",
            "batch": cls.batch,
            "task": "candidates",
            "inputs": {"context": {}},
            "limits": {"timeout_seconds": 60, "max_total_calls": 10},
        }
        cls.job_paused = enqueue(cls.root, {**cls.spec_sample, "task": "article"}, q_limits)
        cls.job_paused = transition(cls.root, cls.job_paused, "paused", {"message": "Paused for operator input."})

        cls.job_running = enqueue(cls.root, {**cls.spec_sample, "task": "candidates"}, q_limits)
        cls.job_running = transition(cls.root, cls.job_running, "running", {"message": "Working on candidates."})

        cls.job_retryable = enqueue(cls.root, {**cls.spec_sample, "task": "observations"}, q_limits)
        cls.job_retryable = transition(cls.root, cls.job_retryable, "running", {"message": "Running."})
        cls.job_retryable = transition(cls.root, cls.job_retryable, "retryable-failure", {"message": "Interrupted; retry ready."})

        cls.job_failed = enqueue(cls.root, {**cls.spec_sample, "task": "visual-check"}, q_limits)
        cls.job_failed = transition(cls.root, cls.job_failed, "failed", {"message": "Fatal validation error."})

        cls.server = LocalReviewServer(cls.root, 0)
        cls.server_thread = threading.Thread(
            target=cls.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        cls.server_thread.start()
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"

        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True)
        cls.server.shutdown()
        cls.server.server_close()
        cls.server_thread.join(timeout=5)
        cls.fixture_source = cls.root
        cls.fixture_identity = digest_json({path.relative_to(cls.root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                                           for path in cls.root.rglob('*') if path.is_file()})

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
        except Exception:
            pass
        try:
            cls.playwright.stop()
        except Exception:
            pass
        try:
            cls.server.shutdown()
            cls.server.server_close()
            cls.server_thread.join(timeout=5)
        except Exception:
            pass
        try:
            cls.fixture.doCleanups()
        except Exception:
            pass

    def setUp(self):
        self.case_id = re.search(r'b(\d\d)', self._testMethodName).group(1)
        self.case_id = 'B' + self.case_id
        self.case_output = OUTPUT_DIR / self.case_id
        self.case_output.mkdir(parents=True, exist_ok=False)
        self.fixture_container = Path(tempfile.mkdtemp(prefix=f'framzia-{self.case_id}-')).resolve()
        self.evidence_errors = []
        self.root = self.fixture_container / 'workspace'
        shutil.copytree(self.fixture_source, self.root)
        original = self.__class__.fixture
        self.fixture = copy.copy(original)
        def remap(value):
            if isinstance(value, Path) and value.is_relative_to(self.fixture_source):
                return self.root / value.relative_to(self.fixture_source)
            if isinstance(value, dict):
                return {k: remap(v) for k, v in value.items()}
            if isinstance(value, list):
                return [remap(v) for v in value]
            if isinstance(value, tuple):
                return tuple(remap(v) for v in value)
            return copy.deepcopy(value)
        for key, value in original.__dict__.items():
            if not key.startswith('_'):
                setattr(self.fixture, key, remap(value))
        self.fixture.root = self.root
        self.fixture.batch = self.root / 'inbox' / self.batch
        self.server = LocalReviewServer(self.root, 0)
        self.server_thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': .02}, daemon=True)
        self.server_thread.start()
        self.origin = self.server.origin
        self.context = self.browser.new_context(viewport={"width": 1440, "height": 900})
        self.context.tracing.start(screenshots=True, snapshots=True, sources=True)
        self.response_handlers = []
        self.response_handler_sequence = 0
        self.route_dispatch_events = []
        def route_request(route):
            request = route.request
            if not request.url.startswith(('http://127.0.0.1:', 'data:', 'about:')):
                route.abort()
                return
            fault = os.environ.get('FRAMZIA_BROWSER_FAULT')
            if fault == 'app-js' and request.url.endswith('/assets/app.js'):
                route.abort('failed')
            elif fault in ('media', 'b20-media') and ('/artifacts/' in request.url or '/provisional/' in request.url):
                route.fulfill(status=200, content_type='image/png', body=b'SYNTHETIC ONLY corrupt raster')
            elif fault == 'decision' and request.url.endswith('/api/decision'):
                route.fulfill(status=409, json={'ok': False, 'error': 'SYNTHETIC ONLY all-decision refusal'})
            elif fault in ('save', 'audit', 'submit') and request.method == 'POST' and request.url.endswith('/api/action'):
                action = request.post_data_json.get('action', '')
                targets = {'save': 'save-article-draft', 'audit': 'audit-article-edition', 'submit': 'submit-article-edition'}
                if action == targets[fault]:
                    route.fulfill(status=409, json={'ok': False, 'error': f'SYNTHETIC ONLY {fault} refusal'})
                else:
                    self.dispatch_guarded_route(route)
            else:
                self.dispatch_guarded_route(route)
        self.context.route('**/*', route_request)
        self.page = self.context.new_page()
        self.errors = []
        self.console_errors = []
        self.expected_http_statuses = set()
        self.expected_failed_requests = set()
        self.failed_requests = []
        self.active_requests = set()
        self.navigation_cancellations = set()
        self.transition_scopes = []
        self.transition_history = []
        self.superseded_artifact_ids = set()
        self.inline_request_frames = {}
        self.inline_image_proofs = {}
        self.preview_frame_ids = {}
        self.frame_detachments = {}
        self.pending_inline_cancellations = []
        self.preview_capture_errors = []
        self.context.on('request', self.capture_request_start)
        self.context.on('requestfinished', lambda request: self.active_requests.discard(request))
        self.context.on('requestfailed', self.capture_request_failure)
        self.page.on('framenavigated', self.navigation_committed)
        self.page.on('framedetached', self.capture_frame_detachment)
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.on('console', lambda message: self.console_errors.append({'text': message.text, 'location': message.location}) if message.type == 'error' else None)
        self.responses = []
        self.page.on('response', self.capture_response)
        self.initial_decision_records = {path.relative_to(self.root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                                         for path in (self.root / 'work/v2').rglob('*.json') if 'decisions' in path.parts}

    def register_response_handler(self, owner, matches, handler):
        # Retiring a Playwright page interceptor can resume an in-flight route.
        # Keep browser interception permanent and change only this Python registry.
        self.response_handler_sequence += 1
        registration = {'id': self.response_handler_sequence, 'owner': owner,
                        'matches': matches, 'handler': handler}
        self.response_handlers.append(registration)
        return registration

    def remove_response_handler(self, registration):
        self.response_handlers.remove(registration)

    def dispatch_guarded_route(self, route):
        request = route.request
        registration = next((item for item in reversed(self.response_handlers)
            if request.url.startswith(self.origin + '/') and item['matches'](request)), None)
        identity = route._impl_obj._guid
        self.assertFalse(any(event['route_guid'] == identity for event in self.route_dispatch_events),
                         'One interception cannot have two response owners.')
        self.assertFalse(any(event['request_guid'] == request._impl_obj._guid for event in self.route_dispatch_events),
                         'One request cannot have two interception owners.')
        self.route_dispatch_events.append({'route_guid': identity, 'request_guid': request._impl_obj._guid,
            'url': request.url, 'method': request.method,
            'owner': registration['owner'] if registration else 'network-policy',
            'registration_id': registration['id'] if registration else None, 'claimed_at': time.time()})
        if registration:
            registration['handler'](route)
        else:
            route.continue_()

    def capture_response(self, response):
        request = response.request
        item = {'url': response.url, 'status': response.status, 'method': request.method}
        if request.method == 'POST' and '/api/' in request.url:
            item['request_body'] = request.post_data_json
        if 'application/json' in response.headers.get('content-type', ''):
            try:
                item['body'] = response.json()
            except (BrowserError, json.JSONDecodeError) as error:
                item['unreadable_body'] = str(error)
                if request not in self.navigation_cancellations:
                    self.errors.append(f'JSON response at {response.url} could not be read: {error}')
        if request in self.navigation_cancellations and request.url.endswith('/api/review') and item.get('body'):
            self.superseded_artifact_ids.update(artifact['id'] for artifact in item['body'].get('artifacts', []))
        self.responses.append(item)

    def known_read_request(self, request):
        if not request.url.startswith(self.origin + '/'):
            return False
        path = urlsplit(request.url).path
        if request.method == 'GET':
            if path in ('/api/status', '/api/overview', '/api/reviews', '/api/session', '/api/diagnostics'):
                return True
            return path.startswith('/artifacts/') and path.rsplit('/', 1)[-1] in self.superseded_artifact_ids
        if path == '/api/review':
            return True
        return path == '/api/action' and request.post_data_json.get('action') in {
            'get-article-draft', 'get-source-draft', 'get-product-facts', 'get-template-authoring', 'acquire-draft-lease'}

    def capture_request_start(self, request):
        self.active_requests.add(request)
        if request.resource_type == 'image' and request.url.startswith(self.origin + '/artifacts/'):
            frame = request.frame
            self.inline_request_frames[request] = {'frame': frame, 'frame_url': frame.url, 'started_at': time.time()}
        if any(scope['older_document'] for scope in self.transition_scopes) and self.known_read_request(request):
            self.navigation_cancellations.add(request)

    def navigation_committed(self, frame):
        if frame == self.page.main_frame:
            for scope in self.transition_scopes:
                if scope['kind'] == 'navigation':
                    scope['older_document'] = False

    @contextmanager
    def read_transition(self, kind):
        scope = {'kind': kind, 'older_document': True, 'started_at': time.time(), 'document_url': self.page.url,
                 'registered_artifact_ids': list(self.server.review_session.artifacts)}
        self.superseded_artifact_ids.update(self.server.review_session.artifacts)
        self.transition_scopes.append(scope)
        if kind == 'context-close':
            self.declare_read_cancellations()
        else:
            self.prepare_navigation()
        try:
            yield
        finally:
            self.transition_history.append({**scope, 'ended_at': time.time()})
            self.transition_scopes.remove(scope)

    def capture_request_failure(self, request):
        self.active_requests.discard(request)
        expected_navigation = request in self.navigation_cancellations and request.failure == 'net::ERR_ABORTED'
        token = request.url.rsplit('/', 1)[-1]
        expected_superseded = (request.failure == 'net::ERR_ABORTED' and request.method == 'GET' and
                               request.url.startswith(self.origin + '/artifacts/') and token in self.superseded_artifact_ids)
        reference = self.server.review_session.artifacts.get(token)
        item = {'url': request.url, 'failure': request.failure,
                                     'declared_navigation_cancellation': expected_navigation or expected_superseded,
                                     'explicitly_superseded_artifact': expected_superseded,
                                     'verified_inline_image_replacement': False}
        context = self.inline_request_frames.get(request)
        if context:
            item.update(request_frame_id=self.preview_frame_id(context['frame']), request_frame_url=context['frame_url'],
                        request_started_at=context['started_at'], failure_observed_at=time.time())
        parent_reference = self.server.review_session.artifacts.get(context['frame_url'].rsplit('/', 1)[-1]) if context else None
        if (not (expected_navigation or expected_superseded) and request.failure == 'net::ERR_ABORTED' and request.method == 'GET' and
                request.url.startswith(self.origin + '/artifacts/') and reference is not None and
                request.resource_type == 'image' and reference['media_type'].startswith('image/') and parent_reference is not None and
                parent_reference['media_type'] == 'text/html' and parent_reference['review_token'] == reference['review_token']):
            item['inline_replacement_not_verified'] = 'No exact decoded replacement has been retained from this owned frame.'
            self.pending_inline_cancellations.append({**context, 'request_url': request.url,
                                                       'reference': reference, 'record': item})
        self.failed_requests.append(item)
        self.resolve_inline_cancellations()

    def preview_frame_id(self, frame):
        if frame not in self.preview_frame_ids:
            self.preview_frame_ids[frame] = len(self.preview_frame_ids) + 1
        return self.preview_frame_ids[frame]

    def capture_frame_detachment(self, frame):
        self.frame_detachments[frame] = {'frame_id': self.preview_frame_id(frame),
                                       'frame_url': frame.url, 'detached_at': time.time()}

    def retain_inline_image_proof(self, frame, document_url, image):
        reference = self.server.review_session.artifacts[image['artifact_url'].rsplit('/', 1)[-1]]
        parent = self.server.review_session.artifacts[document_url.rsplit('/', 1)[-1]]
        self.assertTrue(image.pop('complete'))
        self.assertGreater(image['width'], 0)
        self.assertGreater(image['height'], 0)
        header, encoded = image.pop('source').split(',', 1)
        current_header, current_encoded = image.pop('current_source').split(',', 1)
        self.assertEqual((current_header, current_encoded), (header, encoded))
        content = base64.b64decode(encoded, validate=True)
        fingerprint = hashlib.sha256(content).hexdigest()
        self.assertEqual(header, 'data:' + reference['media_type'] + ';base64')
        self.assertEqual(fingerprint, reference['sha256'])
        self.assertEqual(parent['review_token'], reference['review_token'])
        proof = {**image, 'bytes_base64': encoded, 'sha256': fingerprint, 'registered_sha256': reference['sha256'],
                 'current_source_sha256': hashlib.sha256(base64.b64decode(current_encoded, validate=True)).hexdigest(),
                 'media_type': reference['media_type'], 'artifact_id': reference['id'],
                 'frame_id': self.preview_frame_id(frame), 'frame_url': document_url,
                 'parent_artifact_id': parent['id'], 'parent_sha256': parent['sha256'],
                 'review_token': reference['review_token']}
        self.inline_image_proofs.setdefault(frame, {})[(document_url, image['artifact_url'])] = proof

    def capture_preview_image_replacements(self):
        for frame in self.page.frames:
            parent = self.server.review_session.artifacts.get(frame.url.rsplit('/', 1)[-1])
            if frame.parent_frame != self.page.main_frame or frame.is_detached() or not parent or parent['media_type'] != 'text/html':
                continue
            try:
                snapshot = frame.evaluate('''() => {
                  const owner = window.frameElement;
                  const review = window.parent.__framzia?.state.review;
                  const id = owner?.dataset.artifactUrl?.split('/').pop();
                  const ready = owner?.isConnected && owner.parentElement?.id === 'artifact-panel' &&
                    owner.parentElement.getAttribute('aria-busy') === 'false' && review && !review.stale &&
                    !review.loadingArtifact && review.loaded.has(id);
                  const captured_at = Date.now() / 1000;
                  return {document_url: document.URL, ready: Boolean(ready), review_token: review?.review_token,
                    images: ready ? [...document.images].filter(image => image.dataset.artifactUrl)
                      .map(image => ({source: image.src, current_source: image.currentSrc, complete: image.complete,
                        artifact_url: image.dataset.artifactUrl, captured_at, width: image.naturalWidth,
                        height: image.naturalHeight, source_selection: {
                          data_url_density: image.srcset === image.src + ' 1x' ? 1 : null, sizes: image.sizes,
                          picture_sources: [...(image.closest('picture')?.querySelectorAll('source') || [])]
                            .map(source => ({srcset: source.srcset, sizes: source.sizes}))}})) : []};
                }''')
            except BrowserError as error:
                if not frame.is_detached():
                    raise
                self.preview_capture_errors.append({'frame_id': self.preview_frame_id(frame), 'frame_url': frame.url,
                                                    'detached': frame.is_detached(), 'error': str(error)})
                continue
            self.assertEqual(snapshot['document_url'], frame.url)
            if snapshot['ready']:
                self.assertEqual(snapshot['review_token'], parent['review_token'])
            for image in snapshot['images']:
                self.retain_inline_image_proof(frame, snapshot['document_url'], image)
        self.resolve_inline_cancellations()

    def resolve_inline_cancellations(self):
        for cancellation in self.pending_inline_cancellations:
            proof = self.inline_image_proofs.get(cancellation['frame'], {}).get((cancellation['frame_url'], cancellation['request_url']))
            if not proof or proof['captured_at'] < cancellation['started_at']:
                continue
            self.assertEqual(proof['registered_sha256'], cancellation['reference']['sha256'])
            self.assertEqual(proof['review_token'], cancellation['reference']['review_token'])
            cancellation['record'].pop('inline_replacement_not_verified', None)
            cancellation['record']['verified_inline_image_replacement'] = {
                **{key: value for key, value in proof.items() if key != 'bytes_base64'},
                'proof_file': 'preview-lifecycle.json', 'request_started_at': cancellation['started_at'],
                'frame_detached': self.frame_detachments.get(cancellation['frame'])}

    def preview_lifecycle(self):
        return {'schema_version': 1, 'kind': 'owned-preview-lifecycle',
                'frames': [{'frame_id': identity, 'detached': self.frame_detachments.get(frame),
                            'images': list(self.inline_image_proofs.get(frame, {}).values())}
                           for frame, identity in self.preview_frame_ids.items()],
                'accepted_cancellations': [request['verified_inline_image_replacement'] for request in self.failed_requests
                                           if request['verified_inline_image_replacement']],
                'capture_errors': self.preview_capture_errors}

    def verify_retained_preview(self):
        try:
            validate_preview_lifecycle(self.case_output / 'preview-lifecycle.json',
                                       len(self.preview_lifecycle()['accepted_cancellations']))
        except AssertionError as error:
            self.evidence_errors.append({'operation': 'preview-lifecycle-integrity', 'error': str(error),
                                         'fixture': str(self.root)})

    def prepare_navigation(self):
        # Chromium can deliver the native-image abort after the owning iframe has been removed.
        self.capture_preview_image_replacements()
        self.declare_read_cancellations()

    def declare_read_cancellations(self):
        read_actions = {'get-article-draft', 'get-source-draft', 'get-product-facts', 'get-template-authoring', 'acquire-draft-lease'}
        for request in self.active_requests:
            if request.method == 'GET' and request.url.startswith((self.origin + '/api/', self.origin + '/artifacts/', self.origin + '/provisional/')):
                self.navigation_cancellations.add(request)
            elif request.url.endswith('/api/review') or (request.url.endswith('/api/action') and
                    request.post_data_json.get('action') in read_actions):
                self.navigation_cancellations.add(request)

    def retained_records(self):
        from framzia.v2.store import mutation_lock
        records = {}
        with mutation_lock(self.root):
            for path in (self.root / 'work/v2').rglob('*.json'):
                if not path.is_file():
                    continue
                content = path.read_bytes()
                record = {'sha256': hashlib.sha256(content).hexdigest(), 'bytes_base64': base64.b64encode(content).decode('ascii')}
                try:
                    record['document'] = json.loads(content)
                except (json.JSONDecodeError, UnicodeError) as error:
                    record.update(document=None, document_error=str(error))
                    self.evidence_errors.append({'operation': 'decode-retained-record', 'path': str(path), 'error': str(error)})
                records[str(path.relative_to(self.root))] = record
        return records

    def capture_evidence(self, operation, writer):
        try:
            writer()
        except (OSError, ValueError, BrowserError, AssertionError) as error:
            self.evidence_errors.append({'operation': operation, 'error': str(error), 'fixture': str(self.root)})

    def stop_case_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.server_thread.join(timeout=5)
        if self.server_thread.is_alive():
            raise OSError('The owned local review server thread did not stop.')

    def tearDown(self):
        try:
            result = self._outcome.result if self._outcome else None
            current_errors = [error for test, error in result.failures + result.errors if test is self] if result else []
            self.capture_evidence('failure.json', lambda: (self.case_output / 'failure.json').write_text(json.dumps(current_errors, indent=2), encoding='utf-8'))
            self.capture_evidence('preview-image-proof', self.capture_preview_image_replacements)
            self.capture_evidence('final.png', lambda: self.page.screenshot(path=str(self.case_output / 'final.png'), full_page=True))
            self.capture_evidence('trace.zip', lambda: self.context.tracing.stop(path=str(self.case_output / 'trace.zip')))
            with self.read_transition('context-close'):
                self.capture_evidence('context-close', self.context.close)
            self.resolve_inline_cancellations()
            self.capture_evidence('preview-lifecycle.json', lambda: (self.case_output / 'preview-lifecycle.json').write_text(
                json.dumps(self.preview_lifecycle(), indent=2), encoding='utf-8'))
            self.verify_retained_preview()
            self.capture_evidence('server-shutdown', self.stop_case_server)
            self.capture_evidence('disk-records.json', lambda: (self.case_output / 'disk-records.json').write_text(json.dumps(self.retained_records(), indent=2), encoding='utf-8'))
            self.capture_evidence('responses.json', lambda: (self.case_output / 'responses.json').write_text(json.dumps(self.responses, indent=2), encoding='utf-8'))
            self.capture_evidence('failed-requests.json', lambda: (self.case_output / 'failed-requests.json').write_text(json.dumps(self.failed_requests, indent=2), encoding='utf-8'))
            self.capture_evidence('read-transitions.json', lambda: (self.case_output / 'read-transitions.json').write_text(json.dumps(self.transition_history, indent=2), encoding='utf-8'))
            self.capture_evidence('route-ownership.json', lambda: (self.case_output / 'route-ownership.json').write_text(
                json.dumps(self.route_dispatch_events, indent=2), encoding='utf-8'))
            unexpected_requests = [request for request in self.failed_requests
                                   if not request['declared_navigation_cancellation'] and not request['verified_inline_image_replacement'] and
                                   (request['url'], request['failure']) not in self.expected_failed_requests]
            unexpected_console = []
            for message in self.console_errors:
                match = re.search(r'status of (\d+)', message['text'])
                expected_http = match and (message['location'].get('url', ''), int(match[1])) in self.expected_http_statuses
                location = message['location'].get('url', '')
                expected_sandbox = (location.startswith(self.origin + '/artifacts/') and
                    message['text'].startswith('Blocked script execution in ') and
                    "the document's frame is sandboxed and the 'allow-scripts' permission is not set" in message['text'])
                expected_failed = ('Failed to load resource' in message['text'] and
                                   any(location == url and failure in message['text'] for url, failure in self.expected_failed_requests))
                if not (expected_http or expected_failed or expected_sandbox):
                    unexpected_console.append(message)
            self.capture_evidence('console-errors.json', lambda: (self.case_output / 'console-errors.json').write_text(json.dumps(self.console_errors, indent=2), encoding='utf-8'))
            artifacts = {}
            for name in ('final.png', 'trace.zip', 'disk-records.json', 'responses.json', 'preview-lifecycle.json', 'route-ownership.json'):
                try:
                    path = self.case_output / name
                    artifacts[name] = {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
                except OSError as error:
                    self.evidence_errors.append({'operation': 'retain-artifact-hash', 'path': str(path), 'error': str(error)})
            self.capture_evidence('evidence-errors.json', lambda: (self.case_output / 'evidence-errors.json').write_text(json.dumps({
                'errors': self.evidence_errors, 'retained_fixture': str(self.root) if self.evidence_errors else None}, indent=2), encoding='utf-8'))
            if TRACKER.active_scenario:
                TRACKER.results[self.case_id] = {'id': self.case_id, 'status': 'FAIL',
                    'executed_checks': TRACKER.active_checks, 'error': 'Scenario aborted before all acceptance checks completed.'}
                TRACKER.active_scenario = None
            if self.case_id in TRACKER.results:
                TRACKER.results[self.case_id]['fixture_sha256'] = self.fixture_identity
                TRACKER.results[self.case_id]['artifacts'] = artifacts
                TRACKER.results[self.case_id]['verified_inline_cancellation_count'] = len(self.preview_lifecycle()['accepted_cancellations'])
                if self.errors or unexpected_console or unexpected_requests or self.evidence_errors:
                    TRACKER.results[self.case_id]['status'] = 'FAIL'
                    TRACKER.results[self.case_id]['page_errors'] = self.errors
                    TRACKER.results[self.case_id]['unexpected_console_errors'] = unexpected_console
                    TRACKER.results[self.case_id]['unexpected_failed_requests'] = unexpected_requests
                    TRACKER.results[self.case_id]['evidence_errors'] = self.evidence_errors
                    TRACKER.results[self.case_id]['retained_fixture'] = str(self.root) if self.evidence_errors else None
            self.assertFalse(self.errors, f'Unexpected application errors: {self.errors}')
            self.assertFalse(unexpected_console, f'Unexpected browser console errors: {unexpected_console}')
            self.assertFalse(unexpected_requests, f'Unexpected failed local requests: {unexpected_requests}')
            self.assertFalse(self.evidence_errors, f'Evidence failed; original fixture retained at {self.root}: {self.evidence_errors}')
        finally:
            if not self.evidence_errors:
                try:
                    if self.fixture_container.resolve() != self.fixture_container or self.root.parent != self.fixture_container:
                        raise AssertionError('Fixture cleanup refused an aliased or changed target path.')
                    shutil.rmtree(self.fixture_container)
                except (OSError, AssertionError) as error:
                    self.evidence_errors.append({'operation': 'fixture-cleanup', 'error': str(error), 'retained_fixture': str(self.root)})
                    if self.case_id in TRACKER.results:
                        TRACKER.results[self.case_id].update(status='FAIL', evidence_errors=self.evidence_errors, retained_fixture=str(self.root))
                    (self.case_output / 'evidence-errors.json').write_text(json.dumps({'errors': self.evidence_errors,
                        'retained_fixture': str(self.root)}, indent=2), encoding='utf-8')
                    raise

    def go_to_view(self, view_name, batch=None):
        with self.read_transition('navigation'):
            self.page.goto(self.origin, wait_until="networkidle")
        target_batch = batch or self.batch

        self.page.wait_for_function("() => window.__framzia && !window.__framzia.state.refreshing", timeout=30000)

        batch_select = self.page.locator("#batch-select")
        batch_select.wait_for(state="visible", timeout=15000)
        self.page.wait_for_selector(f"#batch-select option[value='{target_batch}']", state="attached", timeout=15000)

        if batch_select.input_value() != target_batch:
            batch_select.select_option(target_batch)
            self.page.wait_for_function(
                f"() => window.__framzia && window.__framzia.state.batch === '{target_batch}' && !window.__framzia.state.refreshing",
                timeout=30000
            )

        if view_name != "overview":
            self.page.locator(f"a[data-view='{view_name}']").click()
            self.page.wait_for_selector(f"#view-{view_name}:not([hidden])", timeout=15000)
            if view_name == "setup":
                self.page.wait_for_selector("#cfg-model:not([disabled])", timeout=20000)
            elif view_name == "reviews":
                self.page.wait_for_function("() => window.__framzia && !window.__framzia.state.refreshing", timeout=20000)

    def capture_screenshot(self, name):
        p = OUTPUT_DIR / f"{name}.png"
        p.parent.mkdir(parents=True, exist_ok=True)
        self.page.screenshot(path=str(p), full_page=True)

    def ensure_review_artifacts_viewed(self):
        self.page.wait_for_selector('#preview-tabs button')
        artifacts = self.page.locator('#preview-tabs button').evaluate_all('(els) => els.map(el => el.dataset.artifactId)')
        self.assertGreater(len(artifacts), 0)
        for artifact_id in artifacts:
            self.prepare_navigation()
            button = self.page.locator(f'#preview-tabs button[data-artifact-id="{artifact_id}"]')
            self.assertEqual(button.count(), 1, 'Review changed during inspection; reopen its exact version.')
            if 'viewed' not in (button.get_attribute('class') or '').split():
                if button.get_attribute('aria-pressed') != 'true':
                    button.click()
                try:
                    self.page.wait_for_function('''id => {
                        const review = window.__framzia.state.review;
                        return review?.stale || review?.loaded.has(id);
                    }''', arg=artifact_id, timeout=20000)
                    self.assertFalse(self.page.evaluate('() => window.__framzia.state.review?.stale'), self.page.locator('#notice').text_content())
                    self.assertTrue(self.page.evaluate('id => window.__framzia.state.review?.loaded.has(id)', artifact_id))
                except Exception:
                    (self.case_output / 'artifact-failure.json').write_text(json.dumps(self.page.evaluate('''() => ({
                        selection: window.__framzia.state.review?.selection,
                        artifacts: window.__framzia.state.review?.artifacts,
                        loaded: [...(window.__framzia.state.review?.loaded || [])],
                        stale: window.__framzia.state.review?.stale,
                        notice: document.getElementById('notice').textContent
                    })'''), indent=2), encoding='utf-8')
                    raise
            self.capture_preview_image_replacements()

    def open_and_ready_review(self, choice_index=0):
        self.page.wait_for_function("() => window.__framzia && window.__framzia.state.pending === 0 && (!window.__framzia.state.review || !window.__framzia.state.review.pending)", timeout=15000)
        choices = self.page.locator(".review-choice")
        target = choices.nth(choice_index)
        target.click()
        self.page.wait_for_selector(".review-choice[aria-pressed='true']", timeout=15000)
        self.page.wait_for_function("() => window.__framzia?.state?.review && !window.__framzia.state.review.pending", timeout=15000)
        self.page.wait_for_selector("#artifact-panel:not([aria-busy='true'])", timeout=15000)
        self.ensure_review_artifacts_viewed()
        self.page.wait_for_selector("#review-ack:not([disabled])", timeout=15000)

    # -------------------------------------------------------------------------
    # B01: Boot real app, navigate views and switch two batches
    # -------------------------------------------------------------------------
    def test_b01_boot_navigate_and_switch_batches(self):
        from v2_browser_contracts import navigation_grid
        navigation_grid(self, TRACKER)

    # -------------------------------------------------------------------------
    # B02: Setup draft editing, diff preview, and exact-version apply
    # -------------------------------------------------------------------------
    def test_b02_setup_draft_preview_and_apply(self):
        from v2_browser_contracts import setup_workflow
        setup_workflow(self, TRACKER)

    # -------------------------------------------------------------------------
    # B03: Search and combined stage/status filters over real records
    # -------------------------------------------------------------------------
    def test_b03_search_and_filters(self):
        from v2_browser_contracts import canonical_editors
        canonical_editors(self, TRACKER)

    # -------------------------------------------------------------------------
    # B04: Compare whole candidates and inspect originals/details
    # -------------------------------------------------------------------------
    def test_b04_compare_candidates(self):
        from v2_browser_contracts import candidate_comparison
        candidate_comparison(self, TRACKER)

    # -------------------------------------------------------------------------
    # B05: Template draft geometry validation and provisional render
    # -------------------------------------------------------------------------
    def test_b05_template_geometry_and_provisional_render(self):
        from v2_browser_render_contracts import b05
        b05(self, TRACKER)

    def test_b06_arabic_article_edit_and_submit(self):
        from v2_browser_contracts import article_grid
        article_grid(self, TRACKER, 'ar')

    def test_b07_english_article_edit_and_bilingual_pages(self):
        from v2_browser_contracts import article_grid
        article_grid(self, TRACKER, 'en')

    # -------------------------------------------------------------------------
    # B08: Change shared facts/source/render; explicit refresh
    # -------------------------------------------------------------------------
    def test_b08_shared_facts_change_and_refresh(self):
        from v2_browser_media_contracts import b08
        b08(self, TRACKER)

    # -------------------------------------------------------------------------
    # B09: Delay required image/decode while HTML is loaded
    # -------------------------------------------------------------------------
    def test_b09_delayed_image_blocks_consent(self):
        from v2_browser_media_contracts import b09
        b09(self, TRACKER)

    # -------------------------------------------------------------------------
    # B10: Missing/broken/wrong-version registered media
    # -------------------------------------------------------------------------
    def test_b10_broken_media_blocks_consent(self):
        from v2_browser_media_contracts import b10
        b10(self, TRACKER)

    # -------------------------------------------------------------------------
    # B11: Eligible approve, explicit reject and request-changes through UI
    # -------------------------------------------------------------------------
    def test_b11_real_approve_reject_and_request_changes(self):
        from v2_browser_contracts import all_stage_decisions
        all_stage_decisions(self, TRACKER)

    # -------------------------------------------------------------------------
    # B12: Two browser editors plus external edit during worker apply
    # -------------------------------------------------------------------------
    def test_b12_concurrent_editors_and_external_edit(self):
        from v2_browser_conflict_contracts import b12
        b12(self, TRACKER)

    # -------------------------------------------------------------------------
    # B13: Delay older responses while switching and editing
    # -------------------------------------------------------------------------
    def test_b13_dirty_editor_preserved_on_poll(self):
        from v2_browser_conflict_contracts import b13
        b13(self, TRACKER)

    # -------------------------------------------------------------------------
    # B14: Server restart during open review invalidates stale tokens
    # -------------------------------------------------------------------------
    def test_b14_server_restart_invalidates_stale_session(self):
        from v2_browser_conflict_contracts import b14
        b14(self, TRACKER)

    # -------------------------------------------------------------------------
    # B15: Queue actions against actual deterministic synthetic job records
    # -------------------------------------------------------------------------
    def test_b15_queue_actions_against_jobs(self):
        from v2_browser_contracts import queue_transitions
        queue_transitions(self, TRACKER)

    # -------------------------------------------------------------------------
    # B16: Keyboard-only navigation and responsive ar/en editing/review
    # -------------------------------------------------------------------------
    def test_b16_keyboard_navigation_and_accessibility(self):
        from v2_browser_contracts import keyboard_workflows
        keyboard_workflows(self, TRACKER)

    # -------------------------------------------------------------------------
    # B17: Overview ticks and selected-detail refresh after mutations
    # -------------------------------------------------------------------------
    def test_b17_lightweight_overview_ticks(self):
        from v2_browser_contracts import polling_mutations
        polling_mutations(self, TRACKER)

    # -------------------------------------------------------------------------
    # B18: Protected V2 preview and approved bilingual export
    # -------------------------------------------------------------------------
    def test_b18_protected_preview_and_bilingual_export(self):
        from v2_browser_contracts import bilingual_export
        bilingual_export(self, TRACKER)

    # -------------------------------------------------------------------------
    # B19: Disabled runtime, missing probe, exhausted policy diagnostics
    # -------------------------------------------------------------------------
    def test_b19_diagnostics_display(self):
        from v2_browser_policy_contracts import b19
        b19(self, TRACKER)

    # -------------------------------------------------------------------------
    # B20: Render and inspect 6-12 piece matrix with deliberate fault injection
    # -------------------------------------------------------------------------
    def test_b20_rendered_matrix_and_fault_injection(self):
        from v2_browser_render_contracts import b20
        b20(self, TRACKER)



def validate_retained_preview_image(proof, frame):
    required = {'bytes_base64', 'sha256', 'registered_sha256', 'media_type', 'width', 'height', 'artifact_id', 'artifact_url',
                'frame_id', 'frame_url', 'parent_artifact_id', 'parent_sha256', 'review_token', 'captured_at',
                'current_source_sha256', 'source_selection'}
    if set(proof) != required or not re.fullmatch('[0-9a-f]{64}', proof['parent_sha256']):
        raise AssertionError('Retained preview proof is missing an exact image/document binding.')
    if not math.isfinite(proof['captured_at']):
        raise AssertionError('Preview proof has no finite browser capture timestamp.')
    content = base64.b64decode(proof['bytes_base64'], validate=True)
    fingerprint = hashlib.sha256(content).hexdigest()
    if fingerprint != proof['sha256'] or fingerprint != proof['registered_sha256'] or fingerprint != proof['current_source_sha256']:
        raise AssertionError('Retained preview bytes do not match the displayed and registered SHA-256.')
    selection = proof['source_selection']
    if (set(selection) != {'data_url_density', 'sizes', 'picture_sources'} or
            type(selection['data_url_density']) is not int or selection['data_url_density'] != 1 or
            selection['sizes'] or any(source != {'srcset': '', 'sizes': ''} for source in selection['picture_sources'])):
        raise AssertionError('Retained preview does not select the exact verified data URL at pixel density 1.')
    with Image.open(BytesIO(content)) as image:
        if Image.MIME[image.format] != proof['media_type'] or ImageOps.exif_transpose(image).size != (proof['width'], proof['height']):
            raise AssertionError('Retained preview media type or natural dimensions do not match decoded bytes.')
    if proof['frame_id'] != frame['frame_id'] or not proof['review_token']:
        raise AssertionError('Retained preview image does not belong to its exact owned frame/review.')
    if proof['artifact_url'].rsplit('/', 1)[-1] != proof['artifact_id'] or proof['frame_url'].rsplit('/', 1)[-1] != proof['parent_artifact_id']:
        raise AssertionError('Retained preview image/document artifact identity is inconsistent.')
    if frame['detached'] and proof['captured_at'] > frame['detached']['detached_at']:
        raise AssertionError('Preview proof was captured after its frame was destroyed.')


def validate_preview_lifecycle(path, expected_cancellations):
    try:
        lifecycle = json.loads(path.read_text(encoding='utf-8'))
        if lifecycle['schema_version'] != 1 or lifecycle['kind'] != 'owned-preview-lifecycle':
            raise AssertionError('Wrong preview lifecycle identity.')
        proofs, frames = {}, {}
        for frame in lifecycle['frames']:
            if frame['frame_id'] in frames:
                raise AssertionError('Duplicate owned preview frame identity.')
            frames[frame['frame_id']] = frame
            if frame['detached'] and frame['detached']['frame_id'] != frame['frame_id']:
                raise AssertionError('Preview detach event belongs to another frame.')
            if frame['detached'] and not math.isfinite(frame['detached']['detached_at']):
                raise AssertionError('Preview detach event has no finite timestamp.')
            for proof in frame['images']:
                validate_retained_preview_image(proof, frame)
                identity = (proof['frame_id'], proof['frame_url'], proof['artifact_url'])
                if identity in proofs:
                    raise AssertionError('Duplicate owned preview image proof.')
                proofs[identity] = proof
        if len(lifecycle['accepted_cancellations']) != expected_cancellations:
            raise AssertionError('Accepted native-image cancellation count has no matching retained proof.')
        for cancellation in lifecycle['accepted_cancellations']:
            proof = proofs[(cancellation['frame_id'], cancellation['frame_url'], cancellation['artifact_url'])]
            expected_keys = (set(proof) - {'bytes_base64'}) | {'proof_file', 'request_started_at', 'frame_detached'}
            if set(cancellation) != expected_keys or any(cancellation[key] != value for key, value in proof.items() if key != 'bytes_base64'):
                raise AssertionError('Accepted native-image cancellation differs from the exact retained proof.')
            if (cancellation['proof_file'] != 'preview-lifecycle.json' or
                    not math.isfinite(cancellation['request_started_at']) or cancellation['request_started_at'] > proof['captured_at']):
                raise AssertionError('Native-image cancellation has no proof captured after its own request began.')
            if cancellation['frame_detached'] != frames[cancellation['frame_id']]['detached']:
                raise AssertionError('Accepted native-image cancellation has no exact frame detach event.')
    except (OSError, ValueError, TypeError, KeyError, binascii.Error) as error:
        raise AssertionError(f'Preview lifecycle evidence could not be decoded or verified: {error}') from error


def validate_results_against_registry(registry_path, results):
    reg = json.loads(Path(registry_path).read_text(encoding="utf-8"))
    scenarios = reg["scenarios"]
    for sid, defn in scenarios.items():
        if sid not in results:
            raise AssertionError(f"Missing required scenario {sid} from test results!")
        res = results[sid]
        if res["status"] != "PASS":
            raise AssertionError(f"Scenario {sid} failed: {res}")
        reqs = defn["required_checks"]
        for c in reqs:
            if c not in res.get("checks_passed", []):
                raise AssertionError(f"Scenario {sid} missing required check '{c}'!")
    if set(results) != set(scenarios):
        raise AssertionError('Unknown or duplicate-renamed scenarios cannot establish complete coverage.')
    used_artifacts = set()
    for sid, defn in scenarios.items():
        res = results[sid]
        if res.get('id') != sid:
            raise AssertionError(f'{sid}: mismatched scenario identity')
        for check in defn['required_checks']:
            executed = res.get('executed_checks', {}).get(check, {})
            if executed.get('passed') is not True or not executed.get('evidence'):
                raise AssertionError(f'{sid}/{check}: missing executed evidence')
        for field, expected in (('viewports_tested', defn['viewports']), ('languages_tested', defn['languages'])):
            if not set(expected) <= set(res.get(field, [])):
                raise AssertionError(f'{sid}: incomplete observed {field}')
        artifacts = res.get('artifacts', {})
        for name in ('final.png', 'trace.zip', 'disk-records.json', 'responses.json', 'preview-lifecycle.json'):
            ref = artifacts.get(name, {})
            path = Path(ref.get('path', ''))
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != ref.get('sha256'):
                raise AssertionError(f'{sid}: missing or corrupted evidence artifact {name}')
            identity = str(path.resolve())
            if identity in used_artifacts:
                raise AssertionError(f'{sid}: evidence artifact reused across cases: {name}')
            used_artifacts.add(identity)
        if 'verified_inline_cancellation_count' not in res:
            raise AssertionError(f'{sid}: missing observed owned-preview cancellation count')
        validate_preview_lifecycle(Path(artifacts['preview-lifecycle.json']['path']), res['verified_inline_cancellation_count'])
        try:
            snapshot = json.loads(Path(artifacts['disk-records.json']['path']).read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError, UnicodeError) as error:
            raise AssertionError(f'{sid}: retained disk evidence could not be decoded: {error}') from error
        if not isinstance(snapshot, dict) or not snapshot:
            raise AssertionError(f'{sid}: retained disk records are empty or invalid')
        for name, record in snapshot.items():
            if not isinstance(record, dict) or not all(field in record for field in ('sha256', 'document', 'bytes_base64')):
                raise AssertionError(f'{sid}: missing retained record bytes/hash/document for {name}')
            try:
                content = base64.b64decode(record['bytes_base64'], validate=True)
                document = json.loads(content)
            except (binascii.Error, ValueError, TypeError) as error:
                raise AssertionError(f'{sid}: invalid retained record byte encoding for {name}: {error}') from error
            if hashlib.sha256(content).hexdigest() != record['sha256'] or document != record['document']:
                raise AssertionError(f'{sid}: retained record bytes/hash/document mismatch for {name}')


def run_v2_browser_smoke(output_dir):
    out = Path(output_dir)
    try:
        out.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise SystemExit('Browser evidence destination already exists; choose a new unique --output directory.')
    global OUTPUT_DIR, TRACKER
    OUTPUT_DIR = out
    TRACKER = AssertionTracker(REPO / 'tests/v2_scenario_registry.json')
    from framzia.v2.release import scan_release_files
    def implementation_members():
        inventory = scan_release_files(REPO)
        return {name: meta for name, meta in inventory.items()
                if name.startswith(('framzia/', 'tests/', 'tools/')) or
                name in ('workflow.py', 'workflow_config.json', 'requirements.txt', 'requirements-dev.txt')}
    before = implementation_members()
    (out / 'implementation-before.json').write_text(json.dumps(before, indent=2), encoding='utf-8')
    started = time.monotonic()

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(V2BrowserAuthenticMatrixTests)
    runner = unittest.TextTestRunner(verbosity=2)
    test_result = runner.run(suite)
    elapsed = time.monotonic() - started
    after = implementation_members()
    (out / 'implementation-after.json').write_text(json.dumps(after, indent=2), encoding='utf-8')

    report_file = out / "browser_smoke_report.json"
    coverage_error = None
    try:
        validate_results_against_registry(REPO / "tests" / "v2_scenario_registry.json", TRACKER.results)
    except AssertionError as error:
        coverage_error = str(error)
    report = {
        "schema_version": 2,
        "kind": "browser-smoke-report",
        "total_scenarios": len(TRACKER.results),
        "passed": test_result.wasSuccessful() and not test_result.skipped and coverage_error is None and before == after,
        'source_stable': before == after,
        'implementation_before_sha256': digest_json(before),
        'elapsed_seconds': elapsed,
        'tests_run': test_result.testsRun,
        'environment': {'python_executable': sys.executable, 'python_version': sys.version,
                        'pillow_version': package_version('Pillow'), 'playwright_version': package_version('playwright'),
                        'chromium_version': getattr(getattr(V2BrowserAuthenticMatrixTests, 'browser', None), 'version', None)},
        "coverage_error": coverage_error,
        "failures": [(str(test), error) for test, error in test_result.failures],
        "errors": [(str(test), error) for test, error in test_result.errors],
        "skipped": [(str(test), reason) for test, reason in test_result.skipped],
        "scenarios": TRACKER.results,
    }
    report['tested_implementation_sha256'] = digest_json(after)
    report_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Authentic V2 browser smoke report written to {report_file}")
    if not report['passed']:
        sys.exit(1)
    return report


def run_fault_sensitivity(output_dir):
    """Run the actual normal cases under refused resources/actions.

    Each normal case must fail on the injected condition; checking a reporter
    dictionary alone cannot establish sensitivity to broken production behavior.
    """
    global OUTPUT_DIR, TRACKER
    original_output = OUTPUT_DIR
    original_tracker = TRACKER
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=False)
    conditions = [
        ('app-js', 'test_b01_boot_navigate_and_switch_batches'),
        ('save', 'test_b06_arabic_article_edit_and_submit'),
        ('audit', 'test_b06_arabic_article_edit_and_submit'),
        ('submit', 'test_b06_arabic_article_edit_and_submit'),
        ('decision', 'test_b11_real_approve_reject_and_request_changes'),
        ('media', 'test_b05_template_geometry_and_provisional_render'),
        ('b20-media', 'test_b20_rendered_matrix_and_fault_injection'),
    ]
    results = []
    V2BrowserAuthenticMatrixTests.setUpClass()
    try:
        for fault, method in conditions:
            OUTPUT_DIR = out / fault
            OUTPUT_DIR.mkdir()
            TRACKER = AssertionTracker(REPO / 'tests/v2_scenario_registry.json')
            os.environ['FRAMZIA_BROWSER_FAULT'] = fault
            case = V2BrowserAuthenticMatrixTests(method)
            result = unittest.TestResult()
            case.run(result)
            failures = [(str(test), error) for test, error in result.failures + result.errors]
            expected = ('Timeout' in str(failures) or 'not greater' in str(failures)) if fault == 'app-js' else (
                '409' in str(failures) if fault in ('save', 'audit', 'submit', 'decision') else
                any(term in str(failures) for term in ('image', 'Image', 'render', 'decode', 'preview', 'Timeout')))
            changed_decisions = []
            disk = OUTPUT_DIR / case.case_id / 'disk-records.json'
            if disk.is_file():
                after = json.loads(disk.read_text(encoding='utf-8'))
                after_decisions = {Path(name).as_posix(): record['sha256'] for name, record in after.items() if 'decisions' in Path(name).parts}
                changed_decisions = [name for name in set(after_decisions) | set(case.initial_decision_records)
                                     if after_decisions.get(name) != case.initial_decision_records.get(name)]
            else:
                expected = False
            passed = bool(failures) and expected and not changed_decisions and not result.skipped
            item = {'fault': fault, 'normal_case': method, 'passed': passed, 'expected_failure_observed': bool(failures),
                    'failures': failures, 'changed_decision_records': changed_decisions,
                    'scenario': TRACKER.results.get(case.case_id)}
            results.append(item)
            (OUTPUT_DIR / 'expected-failure.json').write_text(json.dumps(item, indent=2), encoding='utf-8')
            print(f'Sensitivity {fault}: {"PASS" if passed else "FAIL"}', flush=True)
    finally:
        os.environ.pop('FRAMZIA_BROWSER_FAULT', None)
        V2BrowserAuthenticMatrixTests.tearDownClass()
        OUTPUT_DIR, TRACKER = original_output, original_tracker
    report = {'kind': 'real-app-fault-sensitivity', 'passed': all(item['passed'] for item in results), 'attempts': results}
    (out / 'sensitivity-report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run authentic V2 browser smoke matrix")
    parser.add_argument("--output", default=".tmp/browser-report", help="Output directory for reports/screenshots")
    parser.add_argument('--sensitivity', action='store_true', help='Require actual normal UI cases to fail under resource/action faults')
    args = parser.parse_args()
    if args.sensitivity:
        rep = run_fault_sensitivity(args.output)
        sys.exit(0 if rep['passed'] else 1)
    rep = run_v2_browser_smoke(args.output)
