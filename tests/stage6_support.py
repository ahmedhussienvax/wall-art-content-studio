"""Real-file and local-HTTP helpers for independent synthetic Stage 6 checks."""
import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parents[1]
BATCH = "synthetic-stage6"
EVIDENCE = "SYNTHETIC ONLY Stage 6 QA; no real runtime, source inspection, product facts or owner consent."
REVIEWER = "SYNTHETIC ONLY Stage 6 independent QA"


def candidate_payload(spec):
    context = spec["inputs"]["context"]
    sources = context["sources"][:len(context["layout"]["slots"])]
    candidates = []
    for candidate_id in context["candidate_ids"]:
        proposal = {"schema_version": 2, "kind": "proposal", "proposal_id": candidate_id,
                    "name": EVIDENCE, "rationale": EVIDENCE, "room": "SYNTHETIC ONLY room", "layout": context["layout"],
                    "sources": {source["identity"]: {"sha256": source["identity"], "source_kind": "product_photo", "review_status": "unreviewed"} for source in sources},
                    "products": {}, "observations": {source["identity"]: source["observation"]["visual_description"] for source in sources},
                    "assignments": [{"slot_id": slot["slot_id"], "source_sha256": source["identity"], "product_id": None,
                                     "presentation": {"fit": "contain", "crop": None}} for source, slot in zip(sources, context["layout"]["slots"])]}
        curation = {field: EVIDENCE + " " + field for field in ("idea", "room_relationship", "hierarchy", "coherence", "tension", "distinctiveness")}
        curation["roles"] = {source["identity"]: {"role": EVIDENCE, "replacement_challenge": EVIDENCE} for source in sources}
        candidates.append({"candidate_id": candidate_id, "proposal": proposal, "curation": curation})
    return {"schema_version": 2, "kind": "creative-candidates-draft", "batch": spec["batch"], "candidates": candidates}


class AutomationFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="framzia-v2-stage6-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "workspace"
        self.batch = self.root / "inbox" / BATCH
        self.batch.mkdir(parents=True)
        self.control = self.root / "synthetic-control"
        self.control.mkdir()
        for index in range(6):
            image = Image.new("RGB", (96 + index, 128), (40 + index * 20, 120, 80))
            draw = ImageDraw.Draw(image)
            draw.rectangle((0, 0, 9, 127), fill="magenta")
            draw.rectangle((image.width - 10, 0, image.width - 1, 127), fill="lime")
            image.save(self.batch / f"synthetic-{index}.png")
        self.write_json(self.root / "workflow_config.json", {"article_languages": ["ar", "en"], "target_market": "Egypt",
                                                           "site_url": "https://framzia.com", "sales_mode": "individual_products"})

    @staticmethod
    def write_json(path, document):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def read_json(path):
        return json.loads(path.read_text(encoding="utf-8"))

    def argv(self, arguments, synthetic=False):
        entry = REPO / "tests" / "stage6_cli_fixture.py" if synthetic else REPO / "workflow.py"
        return [sys.executable, "-B", str(entry), "--root", str(self.root), "v2", *map(str, arguments)]

    def environment(self, mode="success", payload=None):
        environment = os.environ.copy()
        environment.update(FRAMZIA_SYNTHETIC_MODE=mode, FRAMZIA_SYNTHETIC_CONTROL=str(self.control))
        if payload:
            environment["FRAMZIA_SYNTHETIC_PAYLOAD"] = str(payload)
        return environment

    def cli(self, *arguments, expected=0, synthetic=False, mode="success", payload=None):
        completed = subprocess.run(self.argv(arguments, synthetic), cwd=self.root, env=self.environment(mode, payload),
                                   capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
        self.assertEqual(completed.returncode, expected, completed.stdout + completed.stderr)
        self.assertNotIn("Traceback", completed.stdout + completed.stderr)
        return json.loads(completed.stdout) if expected == 0 else completed.stdout + completed.stderr

    def automation(self, *arguments, **options):
        return self.cli("automation", *arguments, **options)

    def configure(self, **limits):
        from framzia.v2.automation_config import default_config
        configuration = default_config()
        configuration.update(enabled=True, model="synthetic/fixture", usage_policy="calls-only")
        configuration["limits"].update({"timeout_seconds": 3, "max_total_calls": 20, "retry_backoff_seconds": 0, **limits})
        self.config_path = self.root / "synthetic-config.json"
        self.write_json(self.config_path, configuration)
        return self.automation("configure", self.config_path.name, synthetic=True)

    def admit(self, **limits):
        self.configure(**limits)
        probe = self.automation("probe", synthetic=True)
        self.assertTrue(probe["passed"], probe)
        for path in self.control.glob("started-*.json"):
            path.unlink()
        return probe

    def planned(self):
        self.automation("complete", BATCH)
        return self.automation("plan", BATCH)

    def candidate_job(self):
        from test_v2_validation import synthetic_layout
        self.write_json(self.root / "synthetic-layout.json", synthetic_layout(6))
        self.write_json(self.root / "synthetic-selection.json", {"layout_path": "synthetic-layout.json",
                        "candidate_ids": ["synthetic-candidate"], "template_id": None, "identities": None})
        self.automation("select", BATCH, "synthetic-selection.json")
        job = self.automation("plan", BATCH)["jobs"][0]
        spec = self.read_json(self.root / "work/v2/automation/jobs" / job["job_id"] / "spec.json")
        payload = self.root / "synthetic-candidate-output.json"
        self.write_json(payload, candidate_payload(spec))
        return job, payload

    def started(self, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            paths = list(self.control.glob("started-*.json"))
            if paths:
                return paths
            time.sleep(0.025)
        raise AssertionError("Synthetic subprocess never reached its observed start barrier.")

    def start_worker(self, mode="barrier", payload=None):
        worker = subprocess.Popen(self.argv(("automation", "run-once"), True), cwd=self.root,
                                  env=self.environment(mode, payload), stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, encoding="utf-8")
        self.addCleanup(self.stop_worker, worker)
        return worker

    @staticmethod
    def stop_worker(worker):
        if worker.poll() is None:
            worker.terminate()
            worker.communicate(timeout=15)


class ReviewHTTP:
    """A real loopback server; session/token/artifact checks remain production code."""
    def __init__(self, root):
        from framzia.v2.automation_server import LocalReviewServer
        self.server = LocalReviewServer(root, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        self.port = self.server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"
        _, _, session = self.request("GET", "/api/session")
        self.token = session["csrf_token"]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def request(self, method, path, payload=None, headers=None):
        encoded = json.dumps(payload).encode("utf-8") if payload is not None else None
        return self.raw_request(method, path, encoded, headers)

    def raw_request(self, method, path, encoded=None, headers=None):
        supplied = {"Origin": self.origin}
        if method == "POST":
            supplied.update({"Content-Type": "application/json", "X-Framzia-Token": getattr(self, "token", "")})
        supplied.update(headers or {})
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            connection.request(method, path, body=encoded, headers=supplied)
            response = connection.getresponse()
            body = response.read()
            returned = json.loads(body) if response.getheader("Content-Type", "").startswith("application/json") else body
            return response.status, dict(response.getheaders()), returned
        finally:
            connection.close()

    def review(self, selection):
        return self.request("POST", "/api/review", {"selection": selection})

    def expose(self, review):
        for artifact in review["artifacts"]:
            if artifact.get("required"):
                status, _, _ = self.request("GET", artifact["url"])
                if status != 200:
                    raise AssertionError("Exact registered artifact failed to load")

    def expose_html(self, review):
        for artifact in review["artifacts"]:
            if artifact["media_type"] == "text/html":
                status, _, _ = self.request("GET", artifact["url"])
                if status != 200:
                    raise AssertionError("Exact registered HTML failed to load")

    def decision(self, view, outcome="reject", **changes):
        payload = {"selection": view["selection"], "expected_hash": view["review_hash"], "review_token": view["review_token"],
                   "decision": outcome, "reviewer": REVIEWER, "evidence": EVIDENCE}
        payload.update(changes)
        return self.request("POST", "/api/decision", payload)
