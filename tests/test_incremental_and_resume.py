"""
1. Incremental requirements update: when the discovery log only grew, one small call updates the saved extraction
   instead of a full re-extraction, and unchanged sections keep their exact text.
3. Short Judge answers: the Judge is told to keep evidence and fixes for lost points only.
6. Automatic resume: a PM or Architect stage cut off by an engine stop starts again at the next engine start.
No network: model calls are mocked.
"""

import os
import sys
import json
import shutil
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))

import requirements_parser as rp
import judge
import jobs

QA = [
    {"id": "Q-001", "question": "What problem do you want to solve?",
     "answer": "Our twenty office staff track their daily tasks on paper and sticky notes, and tasks get lost."},
    {"id": "Q-002", "question": "What must the app do?",
     "answer": "Each person signs up, signs in, adds a task with a title, marks it done and deletes it."},
    {"id": "Q-003", "question": "Gate 1 review: what should change in the PRD?",
     "answer": "Please also let people edit a task title after adding it.", "source": "gate1"},
]
INTAKE = {"project_name": "TaskNest", "description": "A private to-do list for office staff",
          "target_users": "Office staff", "timeline": "4 weeks", "budget": "$2,000"}
EXTRACTION = {
    "app_overview": {"app_name": "TaskNest", "description": "A private to-do list for office staff",
                     "category": "Productivity", "platforms": "Desktop web browser", "source_qid": "Q-001"},
    "problem": {"today": "Office staff track their daily tasks on paper and sticky notes.",
                "today_source_qid": "Q-001",
                "core_problem": "Tasks written on paper get lost, so work is forgotten.",
                "core_problem_source_qid": "Q-001",
                "shortcomings": "Paper notes cannot be searched, shared or kept private per person.",
                "shortcomings_source_qid": "Q-001"},
    "personas": [{"name": "Office staff member", "context": "Works at a twenty-person accounting firm",
                  "goal": "Keep a private list of daily tasks", "pain_point": "Paper task notes get lost every week.",
                  "source_qid": "Q-001"}],
    "functional_requirements": [
        {"title": "Sign up and sign in", "description": "Each person creates an account and signs in.",
         "priority": "Must", "source_qid": "Q-002"},
        {"title": "Manage tasks", "description": "Add a task with a title, mark it done and delete it.",
         "priority": "Must", "source_qid": "Q-002"}],
    "non_functional_requirements": [{"category": "Privacy", "target": "A user sees only their own tasks",
                                     "source_qid": "Q-002"},
                                    {"category": "Platform", "target": "Runs in a desktop web browser",
                                     "source_qid": "Q-001"}],
    "entities": [{"name": "Task", "description": "A to-do item with a title", "source_qid": "Q-002"}],
    "goals": [{"goal": "Every staff member keeps tasks in the app instead of on paper", "source_qid": "Q-001"}],
    "non_goals": [{"non_goal": "Shared team task lists", "why": "Each person needs a private list",
                   "source_qid": "Q-002"}],
    "success_metrics": [{"metric": "Adoption", "target": "All staff use the app daily",
                         "how_measured": "Count of daily active users", "source_qid": "Q-001"}],
    "assumptions": [{"text": "Every staff member has a desktop browser at work.", "status": "awaiting client at Gate 1"}],
    "open_questions": [{"text": "Should completed tasks be kept or removed after a week?", "to": "client"}],
}
EDIT_FR = {"title": "Edit a task title", "description": "Change the title of a task after adding it.",
           "priority": "Must", "source_qid": "Q-003"}


class IncrementalExtractionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "proj"))
        self.dir_patch = mock.patch.object(rp, "PROJECTS_DIR", self.tmp)
        self.dir_patch.start()
        # The extraction saved after the BA chat (turns Q-001 and Q-002).
        with open(os.path.join(self.tmp, "proj", "requirements_extraction.json"), "w") as f:
            json.dump({"source_sha256": rp._source_digest(INTAKE, QA[:2]), "extraction": EXTRACTION}, f)

    def tearDown(self):
        self.dir_patch.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_fixture_is_a_valid_extraction(self):
        qa_map = {q["id"]: q for q in QA}
        self.assertEqual(rp.validate_extracted_requirements_json(json.loads(json.dumps(EXTRACTION)), qa_map), (True, []))

    def test_a_grown_log_is_updated_with_one_call_and_keeps_unchanged_text(self):
        patch = {"functional_requirements": EXTRACTION["functional_requirements"] + [EDIT_FR]}
        prompts = []

        def fake(prompt, **kw):
            prompts.append((kw.get("task_id"), prompt))
            return json.dumps(patch), {"model": "m", "stop": "end"}

        with mock.patch.object(rp, "query_llm_with_meta", side_effect=fake), \
                mock.patch.object(rp, "extract_requirements_with_llm", side_effect=AssertionError("no full extraction")):
            out = rp.load_or_extract_requirements(INTAKE, QA, "proj")
        self.assertEqual([t for t, _ in prompts], ["update_requirements_json"])
        self.assertIn("NEW TURNS SINCE THEN: Q-003", prompts[0][1])
        self.assertEqual(out["functional_requirements"][-1]["title"], "Edit a task title")
        for key in EXTRACTION:
            if key != "functional_requirements":
                self.assertEqual(out[key], EXTRACTION[key], key)  # word for word, so their PRD sections are reused
        saved = json.load(open(os.path.join(self.tmp, "proj", "requirements_extraction.json")))
        self.assertEqual(saved["source_sha256"], rp._source_digest(INTAKE, QA))
        # A second call with the same log is answered from the saved file.
        with mock.patch.object(rp, "query_llm_with_meta", side_effect=AssertionError("no call")):
            self.assertEqual(rp.load_or_extract_requirements(INTAKE, QA, "proj"), out)

    def test_an_invalid_update_falls_back_to_a_full_extraction(self):
        broken = {"functional_requirements": [{"title": "x"}]}
        with mock.patch.object(rp, "query_llm_with_meta", return_value=(json.dumps(broken), {"model": "m"})) as q, \
                mock.patch.object(rp, "extract_requirements_with_llm", return_value=EXTRACTION) as full:
            out = rp.load_or_extract_requirements(INTAKE, QA, "proj")
        self.assertEqual(q.call_count, 2)  # first try and one retry with the validator's errors
        full.assert_called_once()
        self.assertEqual(out, EXTRACTION)

    def test_a_changed_intake_extracts_in_full(self):
        with mock.patch.object(rp, "update_requirements_with_llm", side_effect=AssertionError("not a grown log")), \
                mock.patch.object(rp, "extract_requirements_with_llm", return_value=EXTRACTION) as full:
            rp.load_or_extract_requirements(dict(INTAKE, timeline="6 weeks"), QA, "proj")
        full.assert_called_once()


class ShortJudgeAnswerTest(unittest.TestCase):
    def test_both_judge_prompts_ask_for_short_answers(self):
        for prompt in (judge.JUDGE_SYSTEM_PROMPT, judge.JUDGE_GENERIC_SYSTEM_PROMPT):
            self.assertIn("KEEP THE ANSWER SHORT", prompt)
            self.assertIn('"fix" is ""', prompt)
        self.assertNotIn("verdict_summary", judge.JUDGE_SYSTEM_PROMPT)  # code writes the summary


class PmRobustnessTest(unittest.TestCase):
    def test_story_opening_is_written_by_code(self):
        import pm
        norm = pm._normalize_story
        self.assertEqual(norm("As a Cricket Enthusiast, I want live scores so that I never miss a wicket.", "P-01",
                              "Cricket Enthusiast"),
                         "As a [P-01] Cricket Enthusiast, I want live scores so that I never miss a wicket.")
        self.assertEqual(norm("As a [P-01], I want to sign out so that my data is safe", "P-01", "Staff"),
                         "As a [P-01], I want to sign out so that my data is safe")  # already right: unchanged
        self.assertTrue(norm("I want to see the league table so that I can follow my team", "P-01", "Fan")
                        .startswith("As a [P-01] Fan, I want to see the league table"))
        self.assertEqual(norm("Live scores for all leagues.", "P-01", "Fan"), "")  # nothing to keep: retried

    def test_a_failed_rewrite_keeps_the_scored_round(self):
        import pm
        builds = iter([("PRD round 1", [{"id": "F-001"}]), ValueError("F-002 failed 3 times")])

        def build(**kw):
            item = next(builds)
            if isinstance(item, Exception):
                raise item
            return item

        with mock.patch.object(pm, "build_handbook_compliant_prd_section_by_section", side_effect=build), \
                mock.patch.object(pm, "evaluate_prd_with_judge",
                                  return_value={"pass": False, "total": 19, "unsupported_claims": [1]}), \
                mock.patch.object(pm, "map_judge_findings_to_sections", return_value={"prd_sec_5_F-002": ["fix"]}), \
                mock.patch.object(pm, "judge_round_limit", return_value=2):
            prd, _, verdict = pm.produce_prd_with_judge({"app_name": "x"}, "no-such-project", "")
        self.assertEqual(prd, "PRD round 1")
        self.assertEqual(verdict["total"], 19)
        self.assertIn("rewrite failed", verdict["judge_stop_reason"])


class ArchitectAssumptionDefinitionTest(unittest.TestCase):
    def test_definitions_in_any_written_form_count(self):
        import architect
        parsed = {"assumptions": [{"id": "ASM-01", "text": "a"}]}
        doc = ("## 2. Capacity estimate\n- **Assumption ASM-02**: 10,000 peak users. [ASM-02]\n"
               "| Ball records | **ASM-03**: 200 matches/year | 60,000 rows |\n- ASM-04 - 200 bytes per row\n"
               "Sources: [ASM-02], [ASM-03], [ASM-04], [ASM-01]\n## 3. Tech stack\n")
        self.assertEqual(architect.assumption_errors(doc, parsed), [])
        cited_only = "## 2. Capacity estimate\nUsers from [ASM-05].\n## 3. Tech stack\n"
        self.assertIn("ASM-05", architect.assumption_errors(cited_only, parsed)[0])


class AutoResumeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.dir_patch = mock.patch.object(jobs, "DATA_PROJECTS_DIR", self.tmp)
        self.dir_patch.start()
        self.ran = []
        self.done = threading.Event()

        def fake_stage(session_id):
            self.ran.append(session_id)
            self.done.set()
            return {"ok": True}

        jobs.register("test_stage", fake_stage)

    def tearDown(self):
        jobs._registry.pop("test_stage", None)
        self.dir_patch.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _record(self, project, status, hours_ago):
        os.makedirs(os.path.join(self.tmp, project, "jobs"), exist_ok=True)
        started = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()
        with open(os.path.join(self.tmp, project, "jobs", "test_stage.json"), "w") as f:
            json.dump({"kind": "test_stage", "session_id": project, "status": status, "started_at": started}, f)

    def test_only_recent_stages_cut_off_by_the_stop_are_restarted(self):
        self._record("cut-off", "running", 0.5)
        self._record("days-old", "running", 72)
        self._record("failed", "failed", 0.5)
        self._record("finished", "done", 0.5)
        resumed = jobs.resume_interrupted(["test_stage", "not_registered"], max_age_hours=24)
        self.assertEqual(resumed, ["cut-off:test_stage"])
        self.assertTrue(self.done.wait(5))
        self.assertEqual(self.ran, ["cut-off"])
        old = json.load(open(os.path.join(self.tmp, "days-old", "jobs", "test_stage.json")))
        self.assertEqual(old["status"], "running")  # left alone; reading it later shows "interrupted"


if __name__ == "__main__":
    unittest.main()
