"""
Reuse instead of regeneration (no network; model calls are mocked):
A. Judge verdict cache: an identical Judge input is answered from the project's cache.
B. PRD section cache: unchanged sections are reused across runs; a run continues from the last Judge findings.
C. Compact discovery context: one line per turn, answers in full, no timestamps.
D. BA rolling window: the last turns keep their whole question, earlier ones are shortened.
"""

import os
import sys
import json
import shutil
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))

import judge
import pm
import requirements_parser as rp

VERDICT = json.dumps({"scores": [{"criterion": "fr_coverage", "score": 3, "max": 3, "evidence": "e", "fix": ""}],
                      "unsupported_claims": []})


class JudgeVerdictCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "proj"))
        self.dir_patch = mock.patch.object(judge, "_PROJECTS_DIR", self.tmp)
        self.dir_patch.start()

    def tearDown(self):
        self.dir_patch.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_identical_input_is_answered_from_the_cache(self):
        with mock.patch.object(judge, "query_llm_with_meta", return_value=(VERDICT, {"provider": "groq", "model": "m"})) as q:
            first, meta1 = judge.judge_chunk("prompt A", "sys", "judge_prd_chunk_1", "proj", "pm")
            second, meta2 = judge.judge_chunk("prompt A", "sys", "judge_prd_chunk_1", "proj", "pm")
            judge.judge_chunk("prompt B (a section changed)", "sys", "judge_prd_chunk_1", "proj", "pm")
        self.assertEqual(q.call_count, 2)
        self.assertEqual(first, second)
        self.assertFalse(meta1.get("from_cache"))
        self.assertTrue(meta2["from_cache"])

    def test_weak_or_failed_answers_are_never_reused(self):
        cases = [(VERDICT, {"provider": "groq", "model": "m", "is_degraded": True}),
                 (VERDICT, {"provider": "groq", "model": "m", "is_fallback": True}),
                 (VERDICT, {"provider": "fake", "model": "fake-model"}),
                 ("not json", {"provider": "groq", "model": "m"})]
        for reply in cases:
            with mock.patch.object(judge, "query_llm_with_meta", return_value=reply) as q:
                judge.judge_chunk(f"p {reply[1]} {reply[0][:3]}", "sys", "t", "proj", "pm")
                judge.judge_chunk(f"p {reply[1]} {reply[0][:3]}", "sys", "t", "proj", "pm")
            self.assertEqual(q.call_count, 2, reply[1])

    def test_no_project_folder_means_no_cache(self):
        with mock.patch.object(judge, "query_llm_with_meta", return_value=(VERDICT, {"provider": "groq"})) as q:
            judge.judge_chunk("p", "sys", "t", "missing-project", "pm")
            judge.judge_chunk("p", "sys", "t", "missing-project", "pm")
        self.assertEqual(q.call_count, 2)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "missing-project")))

    def test_each_part_gets_only_its_own_code_findings(self):
        findings = [{"section": "6", "text": "Latency ≤ 5 s"}, {"section": "3", "text": "Workspace Administrator"}]
        chunk = "| NFR-01 | Latency ≤ 5 s | [Q-003] |"
        self.assertEqual(judge.findings_for_chunk(findings, chunk), [findings[0]])
        self.assertEqual(judge.findings_for_chunk(findings, "nothing here"), [])


PARSED = {"app_name": "TaskNest", "first_qid": "Q-001", "qa_map": {}, "personas": [{"id": "P-01", "persona": "Staff"}],
          "non_functional_reqs": [{"id": "NFR-01", "nfr": "Latency", "target": "< 1 s", "source": "[Q-002]"}],
          "discovered_features": [{"id": "FR-001", "feature": "Sign in"}, {"id": "FR-002", "feature": "Sign out"}],
          "discovered_goals": [], "discovered_non_goals": [], "discovered_metrics": [], "assumptions": [],
          "open_questions": []}
SECTIONS = ("generate_section_1_overview_llm", "generate_section_2_problem_llm", "generate_section_3_users_llm",
            "generate_section_4_goals_metrics_llm", "generate_section_6_nfr_summary_llm", "generate_section_7_risks_llm",
            "generate_section_8_assumptions_llm", "generate_section_9_scope_changes_llm")


class PrdSectionCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.dir_patch = mock.patch.object(pm, "_pm_project_dir", return_value=self.tmp)
        self.dir_patch.start()

    def tearDown(self):
        self.dir_patch.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _build(self, parsed, redo=None):
        calls = []

        def section(name):
            return lambda *a, **k: (calls.append(name) or (f"## {name}", {"model": "m", "provider": "groq"}))

        def feature(**kw):
            calls.append(f"F-{kw['f_idx']:03d}")
            return f"### Feature F-{kw['f_idx']:03d}: x\n", [{"id": "AC-001", "text": "t"}], {"model": "m"}

        patches = [mock.patch.object(pm, n, side_effect=section(n)) for n in SECTIONS]
        patches += [mock.patch.object(pm, "generate_single_feature_spec_llm", side_effect=feature),
                    mock.patch.object(pm, "validate_prd_pre_judge", return_value=(True, []))]
        for p in patches:
            p.start()
        try:
            pm.build_handbook_compliant_prd_section_by_section(parsed, session_id="proj", state={}, redo=redo)
        finally:
            for p in patches:
                p.stop()
        return [c.replace("generate_section_", "").replace("_llm", "") for c in calls]

    def test_second_run_with_the_same_inputs_writes_nothing_again(self):
        first = self._build(json.loads(json.dumps(PARSED)))
        self.assertEqual(len(first), 10)  # 8 sections + 2 features
        second = self._build(json.loads(json.dumps(PARSED)))
        self.assertEqual(second, ["1_overview"])  # section 1 is written by code, at no token cost

    def test_only_sections_whose_inputs_changed_are_rewritten(self):
        self._build(json.loads(json.dumps(PARSED)))
        changed = json.loads(json.dumps(PARSED))
        changed["personas"] = [{"id": "P-01", "persona": "Office staff member"}]
        rewritten = self._build(changed)
        # Users, risks and every feature use the personas; the problem, NFR, assumptions and scope sections do not.
        self.assertEqual(sorted(rewritten), sorted(["1_overview", "3_users", "7_risks", "F-001", "F-002"]))

    def test_redo_names_sections_to_rewrite_even_when_unchanged(self):
        self._build(json.loads(json.dumps(PARSED)))
        again = self._build(json.loads(json.dumps(PARSED)), redo=["prd_sec_6_nfr", "prd_sec_5_F-002"])
        self.assertEqual(sorted(again), sorted(["1_overview", "6_nfr_summary", "F-002"]))

    def test_next_run_continues_from_the_last_judge_findings(self):
        pm.save_section_cache("proj", {"sections": {}, "features": {}, "fps": {}},
                              pending_feedback={"prd_sec_6_nfr": ["NFR-01 cites a turn that does not say it"]})
        seen = {}

        def build(**kw):
            seen["redo"] = kw.get("redo")
            seen["feedback"] = dict(pm._SECTION_FEEDBACK)
            return "PRD", []

        with mock.patch.object(pm, "build_handbook_compliant_prd_section_by_section", side_effect=build), \
                mock.patch.object(pm, "evaluate_prd_with_judge",
                                  return_value={"pass": True, "total": 23, "unsupported_claims": []}):
            pm.produce_prd_with_judge(json.loads(json.dumps(PARSED)), "proj", "")
        self.assertEqual(seen["redo"], ["prd_sec_6_nfr"])
        self.assertIn("prd_sec_6_nfr", seen["feedback"])
        self.assertEqual(pm.load_section_cache("proj")["pending_feedback"], {})  # it passed: nothing left to fix


QA = [
    {"id": "Q-001", "question": "Hello! " + "Tell me about the problem you want to solve and who has it. " * 12,
     "answer": "Our 20 staff track their tasks on paper and sticky notes, and tasks get lost every single week",
     "round": 1, "timestamp": "2026-11-16T06:20:00"},
    {"id": "Q-002", "question": "So you want each person to have a private list? " + "More context here. " * 30
                                + "Should tasks have due dates?", "answer": "YESS", "round": 2,
     "timestamp": "2026-11-16T06:21:00"},
    {"id": "Q-003", "question": "Last question: " + "details " * 60 + "How many users at once?",
     "answer": "At most 10 at the same time", "round": 3, "timestamp": "2026-11-16T06:22:00"},
    {"id": "Q-004", "question": "Gate 1 review: what should change in the PRD?", "answer": "Add sign out",
     "source": "gate1"},
]


class CompactDiscoveryContextTest(unittest.TestCase):
    def test_answers_in_full_questions_shortened_no_metadata(self):
        text = rp.discovery_lines(QA)
        for e in QA:
            self.assertIn(e["answer"], text)
        self.assertNotIn("timestamp", text)
        self.assertNotIn("2026-11-16", text)
        self.assertLess(len(text), len(json.dumps(QA, indent=2)) * 0.75)
        first = text.splitlines()[0]
        self.assertLess(len(first), 300 + 140)  # a long answer's question is cut to about 300 characters
        line2 = text.splitlines()[1]
        self.assertIn("…", line2)
        self.assertIn("private list", line2)          # the opening of the question is kept
        self.assertIn("Should tasks have due dates?", line2)  # and its closing ask, which "YESS" answers
        self.assertIn("[Q-004] Gate 1 review: what should change in the PRD? Client: Add sign out", text)

    def test_ba_window_keeps_the_last_questions_whole(self):
        text = rp.discovery_lines(QA[:3], question_chars=200, short_question_chars=400, full_recent=2)
        first, second, third = text.splitlines()
        self.assertIn("…", first)
        self.assertNotIn("…", second)
        self.assertNotIn("…", third)

    def test_extraction_prompt_uses_the_compact_log(self):
        prompts = []

        def fake(prompt, **kw):
            prompts.append(prompt)
            raise RuntimeError("stop after capturing the prompt")

        with mock.patch.object(rp, "query_llm_with_meta", side_effect=fake):
            with self.assertRaises(Exception):
                rp.extract_requirements_with_llm({"project_name": "x", "created_at": "2026-11-16"}, QA)
        self.assertTrue(prompts)
        self.assertIn(QA[0]["answer"], prompts[0])
        self.assertNotIn("timestamp", prompts[0])
        self.assertNotIn("created_at", prompts[0])


if __name__ == "__main__":
    unittest.main()
