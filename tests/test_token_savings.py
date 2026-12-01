"""
Token savings in the BA -> PM -> Architect stages:
1. Grounding by code before the Judge (facts the client never gave are filed as assumptions; the overview table
   is written by code; the Judge sees the question behind a short answer).
2. The Judge loop stops at the round limit or when a round does not improve, and keeps the best round.
3. An interrupted Architect run continues from its finished parts.
No network: model calls are mocked or blocked.
"""

import os
import sys
import json
import shutil
import tempfile
import unittest
from unittest import mock

import yaml

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))

import requirements_parser as rp
import judge
import pm
import architect

QA_LOG = [
    {"id": "Q-001", "question": "What do you want the app to do?",
     "answer": "I want to track my payments and pull transactions from my Paytm app, with alerts"},
    {"id": "Q-002", "question": "When should it alert you?",
     "answer": "When total spending in a category hits a limit. I use it from my phone, hundreds of payments"},
    {"id": "Q-003", "question": "So the app should let you set a monthly budget limit for each category, right?",
     "answer": "YESS FULL"},
    {"id": "Q-004", "question": "Gate 1 review: what should change in the PRD?",
     "answer": "NFR-03 Android 13 or newer is ungrounded", "source": "gate1"},
]
INTAKE = {"project_name": "payment app", "description": "an app that tracks my expenses", "target_users": "me only",
          "timeline": "1 week", "budget": "$1000"}
EXTRACTION = {
    "app_overview": {"app_name": "payment app", "description": "Tracks expenses from Paytm payments",
                     "category": "Expense tracking", "platforms": "Android", "source_qid": "Q-001"},
    "problem": {"today": "Manual logging", "today_source_qid": "Q-001", "core_problem": "No automatic import",
                "core_problem_source_qid": "Q-001", "shortcomings": "Paytm has no export",
                "shortcomings_source_qid": "Q-001"},
    "personas": [{"name": "Individual tracker", "context": "Pays with Paytm", "goal": "See spending per category",
                  "pain_point": "Manual logging", "source_qid": "Q-001"}],
    "functional_requirements": [{"title": "Import payments", "description": "Reads Paytm payments", "priority": "Must",
                                 "source_qid": "Q-001"}],
    "non_functional_requirements": [
        {"category": "Latency", "target": "An alert appears within 5 seconds", "source_qid": "Q-002"},
        {"category": "Volume", "target": "Handles 1000 payments a month", "source_qid": "Q-002"},
    ],
    "entities": [],
    "goals": [{"goal": "Alert when a category limit is hit", "source_qid": "Q-002"}],
    "non_goals": [],
    "success_metrics": [{"metric": "Alert reliability", "target": "100% of limit breaches alert",
                         "how_measured": "test", "source_qid": "Q-002"}],
    "assumptions": [{"text": "The phone receives an SMS for every payment.", "status": "awaiting client at Gate 1"}],
    "open_questions": [],
}


def _parsed():
    with mock.patch.object(rp, "load_or_extract_requirements", return_value=json.loads(json.dumps(EXTRACTION))):
        return rp.parse_ba_data(dict(INTAKE), [dict(q) for q in QA_LOG], "")


class GroundingByCodeTest(unittest.TestCase):
    def test_numbers_the_client_never_gave_are_filed_as_assumptions(self):
        p = _parsed()
        nfr = {n["id"]: n for n in p["non_functional_reqs"]}
        # "5 seconds" is not in Q-002: the requirement stays, its citation moves to a new assumption.
        self.assertTrue(nfr["NFR-01"]["source"].startswith("[ASM-"))
        asm_id = nfr["NFR-01"]["source"].strip("[]")
        asm = next(a for a in p["assumptions"] if a["id"] == asm_id)
        self.assertIn("5", asm["text"])
        self.assertEqual(asm["status"], "awaiting client at Gate 1")
        # 1000 is in the intake form (budget $1000), so that citation stands.
        self.assertEqual(nfr["NFR-02"]["source"], "[Q-002]")
        self.assertTrue(p["discovered_metrics"][0]["source"].startswith("ASM-"))
        self.assertEqual(p["discovered_goals"][0]["source"], "Q-002")  # no number, untouched
        self.assertEqual(p["assumptions"][0]["id"], "ASM-01")  # the BA's own assumption keeps its id
        self.assertTrue(p["grounding_notes"])

    def test_overview_values_are_traced_and_review_feedback_is_not_a_source(self):
        p = _parsed()
        src = p["overview_sources"]
        self.assertEqual(src["app_name"], ["INTAKE"])
        self.assertEqual(src["category"], ["INTAKE"])
        # "Android" appears only in the Gate 1 feedback, which quotes the Judge: not a client fact.
        self.assertTrue(src["platforms"][0].startswith("ASM-"))

    def test_persona_permissions_point_to_a_real_open_question(self):
        p = _parsed()
        persona = p["personas"][0]
        self.assertEqual(persona["does"], "See spending per category")
        self.assertNotIn("Execute operational workflows", json.dumps(p))
        oq_ids = {o["id"] for o in p["open_questions"]}
        cited = persona["can"].split("[")[1].rstrip("]")
        self.assertIn(cited, oq_ids)

    def test_overview_table_is_written_by_code(self):
        p = _parsed()
        with mock.patch.object(pm, "_raw_query_llm_with_meta", side_effect=AssertionError("no model call")):
            text, meta = pm.generate_section_1_overview_llm(p)
        self.assertEqual(meta["provider"], "code")
        self.assertIn("| App name | payment app | [INTAKE] |", text)
        self.assertRegex(text, r"\| Platforms \| Android \| \[ASM-\d+\] \|")

    def test_judge_sees_the_question_behind_a_short_answer(self):
        p = _parsed()
        lines = judge.qa_source_lines(p["qa_map"])
        short = next(l for l in lines if l.startswith("[Q-003]"))
        self.assertIn("BA asked:", short)
        self.assertIn("monthly budget limit", short)
        self.assertIn("Client answered: YESS FULL", short)
        long_line = next(l for l in lines if l.startswith("[Q-001]"))
        self.assertNotIn("BA asked", long_line)


class JudgeRoundLimitTest(unittest.TestCase):
    def setUp(self):
        self.built = []

        def build(**kw):
            n = len(self.built) + 1
            self.built.append(kw.get("redo"))
            return f"PRD v{n}", [{"id": "F-001"}]

        self.build = build

    def _run(self, verdicts, limit=None):
        verdict_iter = iter(verdicts)
        patches = [mock.patch.object(pm, "build_handbook_compliant_prd_section_by_section", side_effect=self.build),
                   mock.patch.object(pm, "evaluate_prd_with_judge", side_effect=lambda **kw: dict(next(verdict_iter))),
                   mock.patch.object(pm, "map_judge_findings_to_sections",
                                     return_value={"prd_sec_6_nfr": ["fix the latency source"]})]
        if limit is not None:
            patches.append(mock.patch.object(pm, "judge_round_limit", return_value=limit))
        for p in patches:
            p.start()
        try:
            return pm.produce_prd_with_judge({"app_name": "x"}, "s", "")
        finally:
            for p in patches:
                p.stop()

    def test_default_limit_is_two_rounds(self):
        with mock.patch.object(judge, "_load_router", return_value={}):
            self.assertEqual(judge.judge_round_limit(), 2)
        with mock.patch.object(judge, "_load_router", return_value={"judge_max_rounds": 3}):
            self.assertEqual(judge.judge_round_limit(), 3)

    def test_stops_when_a_round_does_not_improve_and_keeps_the_best(self):
        prd, _, verdict = self._run([
            {"pass": False, "total": 20, "unsupported_claims": [1, 2]},
            {"pass": False, "total": 17, "unsupported_claims": [1, 2, 3]},
            {"pass": True, "total": 24, "unsupported_claims": []},  # never reached
        ], limit=3)
        self.assertEqual(len(self.built), 2)
        self.assertEqual(prd, "PRD v1")
        self.assertEqual(verdict["total"], 20)
        self.assertEqual([r["round"] for r in verdict["judge_rounds"]], [1, 2])
        self.assertIn("no better", verdict["judge_stop_reason"])

    def test_round_limit_and_pass_end_the_loop(self):
        prd, _, verdict = self._run([{"pass": False, "total": 18, "unsupported_claims": []},
                                     {"pass": False, "total": 21, "unsupported_claims": []}], limit=2)
        self.assertEqual(len(self.built), 2)
        self.assertEqual(prd, "PRD v2")
        self.assertIn("round limit", verdict["judge_stop_reason"])
        self.built.clear()
        prd, _, verdict = self._run([{"pass": True, "total": 23, "unsupported_claims": []}], limit=2)
        self.assertEqual(len(self.built), 1)
        self.assertIn("passed in round 1", verdict["judge_stop_reason"])


class ArchitectResumeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_progress_is_kept_for_the_same_inputs_only(self):
        p = architect.ArchitectProgress(self.tmp, "prd", [{"id": "Q-001"}], {"a": 1})
        p.set("adr:ADR-001")
        p.set("trd_parts", {"1": "## 1. Constraints"})
        again = architect.ArchitectProgress(self.tmp, "prd", [{"id": "Q-001"}], {"a": 1})
        self.assertTrue(again.get("adr:ADR-001"))
        self.assertEqual(sorted(again.resumed), ["adr:ADR-001", "trd_parts"])
        changed = architect.ArchitectProgress(self.tmp, "a different prd", [{"id": "Q-001"}], {"a": 1})
        self.assertEqual(changed.resumed, [])
        changed.clear()
        self.assertFalse(os.path.exists(os.path.join(self.tmp, architect.ArchitectProgress.FILE)))

    def test_openapi_continues_after_the_finished_features(self):
        features = [{"id": "F-001", "title": "Import payments", "priority": "Must"},
                    {"id": "F-002", "title": "Set a budget", "priority": "Must"}]

        def fragment(fid, path, api):
            return yaml.safe_dump({path: {"post": {
                "summary": f"Do it [{fid}] [{api}]", "operationId": fid.replace("-", ""), "security": [{"bearerAuth": []}],
                "responses": {"201": {"description": "ok"}, "400": {"$ref": "#/components/responses/Problem"}}}}})

        calls = []

        def fake(prompt, **kw):
            calls.append(kw["task_id"])
            fid = kw["task_id"].rsplit("_", 1)[1]
            return fragment(fid, f"/api/v1/{fid.lower()}", "API-002" if fid == "F-002" else "API-001"), {"model": "m"}

        saved = []
        # First run: stopped after F-001 (the second call raises, like an interrupted run).
        with mock.patch.object(architect, "query_llm_with_meta",
                               side_effect=lambda prompt, **kw: fake(prompt, **kw) if not calls
                               else (_ for _ in ()).throw(RuntimeError("engine stopped"))):
            with self.assertRaises(RuntimeError):
                architect.generate_openapi_spec({}, {"app_name": "x", "features": features}, self.tmp,
                                                progress={}, on_progress=saved.append)
        self.assertEqual(calls, ["architect_openapi_F-001"])
        self.assertEqual(saved[-1]["done"], ["F-001"])

        # Second run: only F-002 is written; F-001's endpoint comes from the saved progress.
        calls.clear()
        with mock.patch.object(architect, "query_llm_with_meta", side_effect=fake):
            path = architect.generate_openapi_spec({}, {"app_name": "x", "features": features}, self.tmp,
                                                   progress=saved[-1], on_progress=saved.append)
        self.assertEqual(calls, ["architect_openapi_F-002"])
        spec = yaml.safe_load(open(path).read().split("\n", 1)[1])
        self.assertIn("/api/v1/f-001", spec["paths"])
        self.assertIn("/api/v1/f-002", spec["paths"])

    def test_trd_reports_each_finished_part(self):
        seen = []
        with mock.patch.object(architect, "query_llm_with_meta", return_value=("## x", {"model": "m"})), \
                mock.patch.object(architect, "validate_architecture_pre_judge", return_value=(True, [])), \
                mock.patch.object(architect, "capacity_citation_errors", return_value=[]), \
                mock.patch.object(architect, "assumption_errors", return_value=[]), \
                mock.patch.object(architect, "_with_code_sections", side_effect=lambda doc, d: doc), \
                mock.patch.object(architect, "_normalize_openapi_file"):
            state = {"parts": {1: "## 1. Constraints (from an earlier run)"}}
            architect.generate_architecture_trd({}, {"app_name": "x", "features": []}, self.tmp, state=state,
                                                on_part=lambda part, text: seen.append(part))
        self.assertEqual(seen, [2, 3])  # part 1 was reused, not written again


if __name__ == "__main__":
    unittest.main()
