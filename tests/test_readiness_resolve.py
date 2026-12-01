"""
Readiness gaps: read from the Tech Lead's review, routed to the stage that owns them, and resolved by re-running
those stages (model stages are mocked). Also the fixes behind the cricket project's two gaps: the Designer reading
"### Feature F-001:" headings, and the Architect linking endpoints to tables named like tbl_match.
"""

import os
import sys
import shutil
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))

import readiness
import architect
import designer

REVIEW = """## 1. Summary
- builds a cricket app

## 2. Gaps
| Gap # | Missing item | What story(s) it blocks |
|------|--------------|--------------------------|
| 1 | **Journey definitions (J-###)** for each Must-have feature. | ST-001 to ST-004 |
| 2 | **Table definitions (TBL-###)**: the `tables` arrays in every story are empty. | ST-002, ST-003 |

## 3. Contradictions
None
"""


class GapReadingAndRoutingTest(unittest.TestCase):
    def test_gaps_are_read_from_the_review_table(self):
        gaps = readiness._gaps_from_markdown(REVIEW)
        self.assertEqual(len(gaps), 2)
        self.assertTrue(gaps[0].startswith("Journey definitions (J-###)"))
        self.assertIn("Blocks: ST-002, ST-003", gaps[1])
        self.assertEqual(readiness._gaps_from_markdown("## 2. Gaps\n| # | Missing item | Blocks |\n|---|---|---|\n| 1 | None | - |\n"), [])

    def test_each_gap_goes_to_its_owner(self):
        routed = readiness.route_gaps(readiness._gaps_from_markdown(REVIEW) +
                                      ["AC-004 has no measurable outcome in the PRD; the client must decide it."])
        self.assertIn("Journey", routed["designer"][0])
        self.assertTrue(any("Table definitions" in g for g in routed["architect"]))
        self.assertTrue(any("Table definitions" in g for g in routed["scrum"]))
        self.assertEqual(len(routed["client"]), 1)


class FeatureHeadingAndTableLinkTest(unittest.TestCase):
    def test_designer_reads_feature_x_headings(self):
        prd = ("| P-01 | Cricket fan | Fan |\n### Feature F-001: Live scores\n- **Priority**: Must Have\n"
               "| AC-001 | Given a match, when a ball is bowled, then the score updates |\n"
               "### Feature F-002: Leagues\n- **Priority**: Must Have\n")
        ctx = designer.extract_prd_context(prd, {"app_name": "Cricket"}, "")
        self.assertEqual([f["id"] for f in ctx["features"]], ["F-001", "F-002"])
        self.assertEqual(ctx["features"][0]["acs"][0]["id"], "AC-001")

    def test_tables_named_with_a_prefix_and_plural_paths_are_linked(self):
        schema = ("| **tbl_league** (TBL-01) | Leagues |\n| **tbl_match** (TBL-04) | Matches |\n"
                  "-- TBL-06: Ball ----\nCREATE TABLE tbl_ball (ball_id TEXT PRIMARY KEY);\n"
                  "CREATE TABLE tbl_league (league_id TEXT);\nCREATE TABLE tbl_match (match_id TEXT);\n")
        tables = architect._schema_tables(schema)
        self.assertEqual((tables["tbl_league"], tables["tbl_match"], tables["tbl_ball"]), ("TBL-01", "TBL-04", "TBL-06"))
        self.assertEqual(architect._tables_for_path("/leagues/{id}/matches", list(tables)), ["tbl_league", "tbl_match"])
        self.assertEqual(architect._tables_for_path("/categories", ["category"]), ["category"])
        self.assertEqual(architect._tables_for_path("/android/launch", list(tables)), [])


APP_FLOW = ("## 2. Journeys\n### J-1: Follow a live match ([P-01]) — covers [F-001 / FR-001], [AC-001]\n1. step\n"
            "### J-2: Pick a league ([P-01]) — covers [F-002 / FR-002]\n1. step\n## 3. Screen states\n")
PRD = "### Feature F-001: Live scores\n- **Priority**: Must Have\n### Feature F-002: Leagues\n- **Priority**: Must Have\n"


class JourneyDetectionTest(unittest.TestCase):
    def test_single_digit_journeys_are_found_and_linked(self):
        self.assertEqual(readiness.journey_feature_map(APP_FLOW), {"J-1": ["F-001"], "J-2": ["F-002"]})
        self.assertTrue(readiness.journeys_cover_features(PRD, APP_FLOW))
        self.assertFalse(readiness.journeys_cover_features(PRD + "### Feature F-003: Alerts\n", APP_FLOW))
        m = readiness.compute_traceability_matrix(session_id="x", prd_text=PRD, app_flow_text=APP_FLOW, arch_text="",
                                                  schema_text="", openapi_text="", backlog_data={"stories": []})
        self.assertEqual([r["journeys"] for r in m["features"]], [["J-1"], ["J-2"]])


class ResolveEndpointTest(unittest.TestCase):
    def setUp(self):
        import main
        self.main = main
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "proj", "docs"))
        with open(os.path.join(self.tmp, "proj", "docs", "readiness.md"), "w") as f:
            f.write(REVIEW)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, state):
        ran = []
        with mock.patch.object(self.main, "DATA_PROJECTS_DIR", self.tmp), \
                mock.patch.object(self.main, "enforce_gate2_server_side"), \
                mock.patch.object(self.main, "get_readiness_state", side_effect=state), \
                mock.patch.object(self.main.office_jobs, "run_stage_now", side_effect=lambda kind, sid: ran.append(kind)), \
                mock.patch.object(architect, "refresh_code_sections", return_value=True) as refresh:
            out = self.main.resolve_readiness_gaps_endpoint("proj")
        return out, ran, refresh

    def test_owning_stages_rerun_in_order_then_the_review(self):
        states = iter([{"gaps": ["The Tech Lead said not ready without naming a gap; see docs/readiness.md."]},
                       {"verdict": "ready", "gaps": []}])
        out, ran, refresh = self._run(lambda sid: next(states))
        refresh.assert_called_once()  # the architecture's links are rebuilt by code, without a model call
        self.assertEqual(ran, ["designer", "scrum", "readiness"])
        self.assertEqual(out["verdict"], "ready")
        self.assertEqual(out["needs_client"], [])

    def test_designer_is_skipped_when_journeys_already_cover_every_feature(self):
        docs = os.path.join(self.tmp, "proj", "docs")
        with open(os.path.join(docs, "prd.md"), "w") as f:
            f.write(PRD)
        with open(os.path.join(docs, "app-flow.md"), "w") as f:
            f.write(APP_FLOW)
        states = iter([{"gaps": ["Journey definition J-??? for Feature F-001 Blocks: ST-002"]}, {"verdict": "ready"}])
        out, ran, _ = self._run(lambda sid: next(states))
        self.assertEqual(ran, ["scrum", "readiness"])
        self.assertTrue(any("Skipped the Designer" in st["action"] for st in out["steps"]))

    def test_a_ready_review_needs_nothing(self):
        os.remove(os.path.join(self.tmp, "proj", "docs", "readiness.md"))
        out, ran, _ = self._run(lambda sid: {"verdict": "ready", "gaps": []})
        self.assertEqual(ran, [])
        self.assertEqual(out["verdict"], "ready")

    def test_nothing_to_resolve_is_reported(self):
        os.remove(os.path.join(self.tmp, "proj", "docs", "readiness.md"))
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            self._run(lambda sid: {"gaps": []})
        self.assertEqual(ctx.exception.status_code, 409)


class BuildRunTokenFloorTest(unittest.TestCase):
    def test_a_developer_run_is_never_capped_below_one_round(self):
        import build_loop
        with mock.patch("llm_client.load_router", return_value={}):
            self.assertEqual(build_loop.run_token_floor("devops"), 80_000)
            self.assertEqual(build_loop.run_token_floor("backend"), 80_000)
            self.assertEqual(build_loop.run_token_floor("qa"), 30_000)
        with mock.patch("llm_client.load_router", return_value={"agent_run_token_floor": {"dev": 50_000}}):
            self.assertEqual(build_loop.run_token_floor("frontend"), 50_000)


if __name__ == "__main__":
    unittest.main()
