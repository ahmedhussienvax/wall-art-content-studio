"""Native-runtime article imports reuse exact reviewed 6/12-piece V2 inputs."""
import unittest

import stage5_support
import stage6_support as support


class EditorialAutomationTests(unittest.TestCase):
    def test_bilingual_runtime_drafts_preserve_all_products_destinations_and_require_separate_consent(self):
        for count in (6, 12):
            with self.subTest(count=count):
                fixture = stage5_support.EditorialFixture()
                fixture.setUp()
                try:
                    fixture.prepare_editorial(count)
                    fixture.inspect()
                    articles = {language: {"article": fixture.draft(language).read_text(encoding="utf-8"),
                                           "metadata": fixture.read_json(fixture.draft(language, "metadata.json")),
                                           "concept": support.EVIDENCE, "research_sources": [support.EVIDENCE]}
                                for language in ("ar", "en")}
                    for language in articles:
                        fixture.draft(language).unlink()
                    runtime = support.AutomationFixture()
                    runtime.root, runtime.batch = fixture.root, fixture.batch
                    runtime.control = fixture.root / "synthetic-control"
                    runtime.control.mkdir()
                    runtime.admit(timeout_seconds=15)
                    fixture.write_json(fixture.root / "runtime-layout.json", fixture.template["layout"])
                    fixture.write_json(fixture.root / "runtime-selection.json", {"layout_path": "runtime-layout.json",
                                       "candidate_ids": [fixture.candidates[0]["candidate_id"]],
                                       "template_id": fixture.template["template_id"], "identities": None})
                    runtime.automation("select", stage5_support.BATCH, "runtime-selection.json")
                    runtime.automation("complete", stage5_support.BATCH)
                    planned = runtime.automation("plan", stage5_support.BATCH)
                    self.assertEqual([job["kind"] for job in planned["jobs"]], ["article", "article"], planned)
                    for job in planned["jobs"]:
                        spec = fixture.read_json(fixture.root / "work/v2/automation/jobs" / job["job_id"] / "spec.json")
                        language = spec["inputs"]["selection"]["language"]
                        payload = fixture.root / ("synthetic-output-" + language + ".json")
                        fixture.write_json(payload, articles[language])
                        finished = runtime.automation("run-once", synthetic=True, payload=payload)
                        self.assertEqual(finished["jobs"][0]["state"], "needs-review", finished)
                        self.assertEqual(fixture.read_json(fixture.draft(language, "metadata.json")), articles[language]["metadata"])
                        self.assertTrue(fixture.article_command("audit", language=language)["passed"])
                    status = fixture.article_command("status")
                    self.assertEqual({entry["decision_status"] for entry in status["articles"].values()}, {"unreviewed"})
                    self.assertFalse(status["bilingual_export_ready"])
                    self.assertFalse(status["production_ready"])
                    self.assertEqual(runtime.automation("run-once", synthetic=True)["jobs"], [])
                    for language in ("ar", "en"):
                        fixture.article_decide(language)
                    self.assertEqual(runtime.automation("plan", stage5_support.BATCH)["jobs"], [])
                    completed = runtime.automation("status", stage5_support.BATCH)["jobs"]
                    self.assertTrue(all(job["state"] == "completed" for job in completed if job["kind"] == "article"))
                    if count == 6:
                        fixture.article_decide("ar", outcome="request-changes", evidence=support.EVIDENCE + " revise spacing advice")
                        revision = runtime.automation("plan", stage5_support.BATCH)["jobs"]
                        self.assertEqual(len(revision), 1)
                        repeated = runtime.automation("plan", stage5_support.BATCH)["jobs"]
                        self.assertEqual(repeated[0]["job_id"], revision[0]["job_id"])
                        fixture.append_text("ar", support.EVIDENCE + " actual concurrent owner wording")
                        authored = fixture.draft("ar").read_bytes()
                        conflict = runtime.automation("run-once", synthetic=True, payload=fixture.root / "synthetic-output-ar.json")
                        self.assertEqual(conflict["jobs"][0]["state"], "needs-input")
                        self.assertEqual(fixture.draft("ar").read_bytes(), authored)
                        runtime.automation("plan", stage5_support.BATCH)
                        self.assertEqual(fixture.draft("ar").read_bytes(), authored)
                        self.assert_mockup_feedback_creates_new_visual_work(fixture, runtime)
                finally:
                    fixture.doCleanups()

    def assert_mockup_feedback_creates_new_visual_work(self, fixture, runtime):
        first_feedback = support.EVIDENCE + " first specific synthetic spacing change"
        fixture.wall_decide("mockups", fixture.wall_review("mockups"), decision="request-changes", evidence=first_feedback)
        planned = runtime.automation("plan", stage5_support.BATCH)
        visual = [job for job in planned["jobs"] if job["kind"] == "visual-check"]
        self.assertEqual(len(visual), 1, planned)
        payload = fixture.root / "SYNTHETIC-visual-check.json"
        fixture.write_json(payload, {"summary": support.EVIDENCE, "issues": [first_feedback], "refinement": support.EVIDENCE})
        completed = runtime.automation("run-once", synthetic=True, payload=payload)
        self.assertEqual(completed["jobs"][0]["state"], "needs-review", completed)
        self.assertEqual(runtime.automation("plan", stage5_support.BATCH)["jobs"], [])
        first = next(job for job in runtime.automation("status", stage5_support.BATCH)["jobs"] if job["job_id"] == visual[0]["job_id"])
        self.assertEqual(first["state"], "needs-review", "Existing feedback cannot approve the newly generated visual-check result")
        second_feedback = support.EVIDENCE + " second distinct synthetic focal balance change"
        fixture.wall_decide("mockups", fixture.wall_review("mockups"), decision="request-changes", evidence=second_feedback)
        current = runtime.automation("plan", stage5_support.BATCH)
        revised = [job for job in current["jobs"] if job["kind"] == "visual-check"]
        self.assertEqual(len(revised), 1, current)
        self.assertNotEqual(revised[0]["job_id"], visual[0]["job_id"])
        self.assertTrue(any(action["kind"] == "needs-input" and action.get("selection", {}).get("stage") == "mockup"
                            for action in current["next_actions"]))


if __name__ == "__main__":
    unittest.main()
