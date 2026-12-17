"""Independent local HTTP security and genuine synthetic stage-decision checks."""
import os
import unittest
from pathlib import Path

import stage5_support
import stage6_support as support


class LocalReviewHTTPTests(unittest.TestCase):
    def setUp(self):
        self.f = support.AutomationFixture()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.cli("prepare", support.BATCH)
        self.http = support.ReviewHTTP(self.f.root)
        self.addCleanup(self.http.close)

    def test_http_security_boundaries_reject_cross_origin_and_unregistered_files(self):
        for headers in ({"Host": "attacker.example"}, {"Origin": "https://attacker.example"}, {"Sec-Fetch-Site": "cross-site"}):
            with self.subTest(headers=headers):
                status, _, response = self.http.request("GET", "/api/session", headers=headers)
                self.assertEqual(status, 403)
                self.assertFalse(response["ok"])
        for headers in ({"X-Framzia-Token": ""}, {"X-Framzia-Token": "wrong"},
                        {"X-Framzia-Token": "é"}, {"Content-Type": "text/plain"}):
            with self.subTest(headers=headers):
                status, _, response = self.http.request("POST", "/api/action", {"action": "complete", "batch": support.BATCH}, headers)
                self.assertIn(status, (400, 403))
                self.assertFalse(response["ok"])
        for path in ("/workflow_config.json", "/../workflow_config.json", "/assets/../../workflow.py",
                     "/artifacts/../../workflow.py", "/artifacts/%2e%2e%2fworkflow.py", "/api/status?batch=../../outside"):
            with self.subTest(path=path):
                status, _, _ = self.http.request("GET", path)
                self.assertIn(status, (400, 404))
        status, headers, body = self.http.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn(b"Framzia", body)
        self.assertFalse(self.f.automation("status", support.BATCH)["batches"][0]["marked_complete"])

    def test_invalid_encoding_nonfinite_deep_and_oversized_requests_cannot_change_intake(self):
        for encoded in (b"\xff", b'{"action": NaN}', b"[" * 2000 + b"0" + b"]" * 2000, b" " * 65537):
            with self.subTest(bytes=len(encoded)):
                status, _, response = self.http.raw_request("POST", "/api/action", encoded)
                self.assertEqual(status, 400)
                self.assertFalse(response["ok"])
        self.assertFalse(self.f.automation("status", support.BATCH)["batches"][0]["marked_complete"])

    def test_registered_image_replacement_or_hardlink_is_refused_before_reading_artifact(self):
        _, _, inbox = self.http.request("GET", "/api/reviews?batch=" + support.BATCH)
        selection = next(entry["selection"] for entry in inbox["reviews"] if entry["stage"] == "source")
        status, _, review = self.http.review(selection)
        self.assertEqual(status, 200, review)
        artifact = next(entry for entry in review["artifacts"] if entry["role"] == "source")
        reference = next(entry for entry in review["details"]["images"].values() if Path(entry["snapshot"]).name == artifact["name"])
        path = self.f.root / reference["snapshot"]
        original = path.read_bytes()
        alias = self.f.root / "SYNTHETIC-ONLY-hardlink.png"
        for changed in ("oversized", "hardlink"):
            with self.subTest(changed=changed):
                try:
                    if changed == "oversized":
                        with path.open("r+b") as stream:
                            stream.truncate(128 * 1024 * 1024 + 1)
                    else:
                        os.link(path, alias)
                    status, _, response = self.http.request("GET", artifact["url"])
                    self.assertEqual(status, 409, response)
                    self.assertFalse(response["ok"])
                finally:
                    if alias.exists():
                        alias.unlink()
                    path.write_bytes(original)
        status, _, body = self.http.request("GET", artifact["url"])
        self.assertEqual(status, 200)
        self.assertEqual(body, original)

    def test_malformed_api_shapes_return_errors_without_mutating_intake(self):
        for endpoint, payload in (("/api/action", {"action": []}), ("/api/action", {"action": "complete", "batch": []}),
                                  ("/api/review", {"selection": {"stage": []}}), ("/api/action", {"action": "plan", "extra": 1}),
                                  ("/api/action", []), ("/api/decision", {"decision": "approve"})):
            with self.subTest(payload=payload):
                status, _, response = self.http.request("POST", endpoint, payload)
                self.assertIn(status, (400, 409))
                self.assertFalse(response["ok"])
        self.assertFalse(self.f.automation("status", support.BATCH)["batches"][0]["marked_complete"])

    def test_local_complete_plan_and_queue_actions_keep_status_consistent(self):
        for action in ("complete", "plan"):
            status, _, response = self.http.request("POST", "/api/action", {"action": action, "batch": support.BATCH})
            self.assertEqual(status, 200)
            self.assertTrue(response["ok"])
        status, _, overview = self.http.request("GET", "/api/status?batch=" + support.BATCH)
        self.assertEqual(status, 200)
        self.assertTrue(overview["batches"][0]["input_current"])
        job_id = overview["jobs"][0]["job_id"]
        for action, state in (("pause", "paused"), ("resume", "queued"), ("cancel", "cancelled")):
            status, _, response = self.http.request("POST", "/api/action", {"action": action, "job_id": job_id})
            self.assertEqual(status, 200)
            self.assertEqual(response["result"]["state"], state)


class StageDecisionHTTPTests(unittest.TestCase):
    def setUp(self):
        self.f = stage5_support.EditorialFixture()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.prepare_editorial(6)
        self.f.approve_articles()
        self.http = support.ReviewHTTP(self.f.root)
        self.addCleanup(self.http.close)

    def article_selection(self, language):
        return {"batch": stage5_support.BATCH, "stage": "article", "candidate_id": self.f.candidates[0]["candidate_id"],
                "template_id": self.f.template["template_id"], "language": language}

    def test_language_decisions_require_viewed_exact_artifacts_and_reject_stale_replay(self):
        status, _, view = self.http.review(self.article_selection("ar"))
        self.assertEqual(status, 200, view)
        status, _, refusal = self.http.decision(view, "request-changes")
        self.assertEqual(status, 400)
        self.assertFalse(refusal["ok"])
        self.http.expose_html(view)
        status, _, refusal = self.http.decision(view, "request-changes")
        self.assertEqual(status, 400, "Loading only HTML must not claim the required article images were viewed")
        self.assertFalse(refusal["ok"])
        self.http.expose(view)
        wrong = {**view["selection"], "language": "en"}
        self.assertIn(self.http.decision(view, "reject", selection=wrong)[0], (400, 409))
        status, _, rejected = self.http.decision(view, "request-changes")
        self.assertEqual(status, 200, rejected)
        self.assertEqual(self.f.article_command("status")["articles"]["ar"]["decision_status"], "changes_requested")
        self.assertEqual(self.f.article_command("status")["articles"]["en"]["decision_status"], "approved")
        self.assertEqual(self.http.decision(view, "approve")[0], 409)
        _, _, fresh = self.http.review(self.article_selection("ar"))
        self.http.expose(fresh)
        status, _, approved = self.http.decision(fresh, "approve")
        self.assertEqual(status, 200, approved)
        self.f.append_text("ar", support.EVIDENCE)
        self.assertEqual(self.http.decision(fresh, "reject")[0], 409)

    def test_http_reviews_cover_all_existing_stages_and_artifact_tampering_blocks_consent(self):
        batch = stage5_support.BATCH
        candidate = self.f.candidates[0]["candidate_id"]
        template = self.f.template["template_id"]
        status, _, inbox = self.http.request("GET", "/api/reviews?batch=" + batch)
        self.assertEqual(status, 200, inbox)
        self.assertEqual({entry["stage"] for entry in inbox["reviews"]}, {"source", "product", "creative", "template", "mockup", "article"})
        selections = [{"batch": batch, "stage": stage, "identity": self.f.identities[0]} for stage in ("source", "product")]
        selections.extend([{"batch": batch, "stage": "creative", "candidate_id": candidate},
                           {"batch": batch, "stage": "template", "template_id": template},
                           {"batch": batch, "stage": "mockup", "candidate_id": candidate, "template_id": template}])
        for selection in selections:
            with self.subTest(stage=selection["stage"]):
                status, _, view = self.http.review(selection)
                self.assertEqual(status, 200, view)
                self.assertTrue(any(artifact["media_type"].startswith("image/") for artifact in view["artifacts"]))
                self.http.expose_html(view)
                status, _, refusal = self.http.decision(view, "reject")
                self.assertEqual(status, 400, "Required images need actual GETs before consent for " + selection["stage"])
                self.assertFalse(refusal["ok"])
                self.http.expose(view)
                status, _, decision = self.http.decision(view, "reject")
                self.assertEqual(status, 200, decision)
        _, _, article = self.http.review(self.article_selection("en"))
        self.http.expose(article)
        path = self.f.root / article["details"]["preview_path"]
        original = path.read_bytes()
        path.write_bytes(original + b"\n<!-- SYNTHETIC tampering -->")
        try:
            status, _, refusal = self.http.decision(article, "reject")
            self.assertEqual(status, 409)
            self.assertFalse(refusal["ok"])
        finally:
            path.write_bytes(original)

    def test_opening_another_review_preserves_the_earlier_registered_html_and_images(self):
        status, _, first = self.http.review(self.article_selection("ar"))
        self.assertEqual(status, 200, first)
        html = next(artifact for artifact in first["artifacts"] if artifact["role"] == "article")
        status, _, shown = self.http.request("GET", html["url"])
        self.assertEqual(status, 200)
        status, _, second = self.http.review(self.article_selection("ar"))
        self.assertEqual(status, 200, second)
        self.assertNotEqual(first["review_token"], second["review_token"])
        status, _, repeated = self.http.request("GET", html["url"])
        self.assertEqual(status, 200)
        self.assertEqual(shown, repeated, "A later review must not rebind the exact earlier HTML to new image URLs")
        self.http.expose(second)
        self.assertEqual(self.http.decision(first, "reject")[0], 400,
                         "Fetching another review's artifacts cannot satisfy the original session consent")
        self.http.expose(first)
        status, _, decision = self.http.decision(first, "reject")
        self.assertEqual(status, 200, decision)

    def test_repeated_review_listing_rechecks_language_drafts_and_immutable_media(self):
        # The 2026-11-05 review-list timeout fix must retain live integrity checks.
        status, _, view = self.http.review(self.article_selection("en"))
        self.assertEqual(status, 200, view)
        self.http.expose(view)
        histories = {path: path.read_bytes() for path in (self.f.article_folder / "decisions").rglob("*.json")}
        query = "/api/reviews?batch=" + stage5_support.BATCH + "&stage=article"
        status, _, initial = self.http.request("GET", query)
        self.assertEqual(status, 200, initial)
        editions = {entry["selection"]["language"]: entry for entry in initial["reviews"]}
        self.assertEqual(set(editions), {"ar", "en"})
        self.assertTrue(all(entry["decision_status"] == "approved" and entry["can_approve"] for entry in editions.values()))

        draft = self.f.draft("ar")
        original_draft = draft.read_bytes()
        try:
            self.f.append_text("ar", support.EVIDENCE)
            status, _, changed = self.http.request("GET", query)
            self.assertEqual(status, 200, changed)
            changed_editions = {entry["selection"]["language"]: entry for entry in changed["reviews"]}
            self.assertEqual(changed_editions["ar"]["decision_status"], "stale")
            self.assertFalse(changed_editions["ar"]["can_approve"])
            self.assertEqual(changed_editions["en"], editions["en"])
        finally:
            draft.write_bytes(original_draft)

        preview = self.f.root / view["details"]["preview_path"]
        original_preview = preview.read_bytes()
        try:
            preview.write_bytes(original_preview + b"\n<!-- SYNTHETIC ONLY modified immutable media -->")
            status, _, broken = self.http.request("GET", query)
            self.assertEqual(status, 200, broken)
            self.assertEqual([entry["selection"]["language"] for entry in broken["reviews"]], ["ar"])
            self.assertIn("Article presentation was modified or is missing.", broken["issues"])
            self.assertEqual(broken["reviews"][0], editions["ar"])
            status, _, refusal = self.http.decision(view, "reject")
            self.assertEqual(status, 409, refusal)
            self.assertFalse(refusal["ok"])
        finally:
            preview.write_bytes(original_preview)

        status, _, restored = self.http.request("GET", query)
        self.assertEqual(status, 200, restored)
        self.assertEqual(restored, initial)
        self.assertEqual({path: path.read_bytes() for path in (self.f.article_folder / "decisions").rglob("*.json")}, histories)


if __name__ == "__main__":
    unittest.main()
