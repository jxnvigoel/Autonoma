"""
Changing an approved PRD (Gate 1 reopen): the client confirms, the stages after Gate 1 are moved to
superseded/plan-vN/ and start again from the new PRD, the BA's and PM's files stay, and the change is a new Q-.
Also: the Architect is told what the local build sandbox can build. No network: the PM job is mocked.
"""

import os
import sys
import json
import shutil
import sqlite3
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))

from fastapi import HTTPException

import architect
import jobs
import main


def _write(path, text="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class Gate1ReopenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.sid = "0a0a0a0a-test-4000-8000-reopen000001"
        self.dir = os.path.join(self.tmp, self.sid)
        for rel in ("docs/requirements.md", "docs/prd.md", "docs/estimate.json", "pm_state.json", "pm_sections.json",
                    "requirements_extraction.json", "docs/architecture.md", "docs/adr/ADR-001.md", "docs/schema.md",
                    "docs/app-flow.md", "docs/backlog.json", "docs/readiness.md", "architect_state.json",
                    "build_state.json", "command_allowlist.json", "repo/src/app.js", "reports/day-01.md"):
            _write(os.path.join(self.dir, rel))
        _write(os.path.join(self.dir, "qa_log.json"), json.dumps([{"id": "Q-001", "question": "q", "answer": "a",
                                                                    "round": 1}]))
        _write(os.path.join(self.dir, "session_state.json"), json.dumps(
            {"gate1_approved": True, "gate1_status": "approved", "gate1_known_issues_accepted": True,
             "gate1_approval_timestamp": "2026-11-19T13:06:52+00:00"}))
        for kind, st in (("pm", "done"), ("architect", "done"), ("readiness", "done")):
            _write(os.path.join(self.dir, "jobs", f"{kind}.json"),
                   json.dumps({"kind": kind, "session_id": self.sid, "status": st}))
        # The old plan's office.db rows: they must not survive into the new plan.
        self.db = os.path.join(self.tmp, "office.db")
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE approvals (id TEXT, project_id TEXT, gate INT, status TEXT)")
        conn.execute("CREATE TABLE agents (id TEXT, project_id TEXT, role TEXT)")
        conn.execute("CREATE TABLE llm_calls (id INT, project_id TEXT, input_tokens INT)")
        conn.executemany("INSERT INTO approvals VALUES (?, ?, 2, 'approved')", [("a1", self.sid), ("a2", "other")])
        conn.execute("INSERT INTO agents VALUES ('be-1', ?, 'backend')", (self.sid,))
        conn.execute("INSERT INTO llm_calls VALUES (1, ?, 500)", (self.sid,))
        conn.commit()
        conn.close()
        self.patches = [mock.patch.object(main, "DATA_PROJECTS_DIR", self.tmp),
                        mock.patch.object(jobs, "DATA_PROJECTS_DIR", self.tmp),
                        mock.patch.object(architect, "OFFICE_DB_PATH", self.db)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _request(self, reopen):
        req = architect.Gate1ChangeRequest(session_id=self.sid, feedback="Make it a web app, no Android.",
                                           reopen_approved=reopen)
        with mock.patch.object(jobs, "start", return_value={"status": "running"}) as start:
            out = architect.request_changes_gate1_endpoint(req)
        start.assert_called_once_with(self.sid, "pm")
        return out

    def test_an_approved_prd_needs_the_clients_confirmation(self):
        with self.assertRaises(HTTPException) as ctx:
            architect.request_changes_gate1_endpoint(
                architect.Gate1ChangeRequest(session_id=self.sid, feedback="Make it a web app."))
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertTrue(os.path.exists(os.path.join(self.dir, "docs", "architecture.md")))  # nothing moved

    def test_reopen_supersedes_the_later_stages_and_keeps_the_ba_and_pm_files(self):
        out = self._request(True)
        self.assertEqual(out["routed_qid"], "Q-002")
        self.assertEqual(out["superseded"]["folder"], os.path.join("superseded", "plan-v1"))
        old = os.path.join(self.dir, "superseded", "plan-v1")
        for rel in ("docs/architecture.md", "docs/adr/ADR-001.md", "docs/app-flow.md", "docs/backlog.json",
                    "build_state.json", "command_allowlist.json", "repo/src/app.js", "jobs/architect.json",
                    "jobs/readiness.json"):
            self.assertTrue(os.path.exists(os.path.join(old, rel)), rel)
            self.assertFalse(os.path.exists(os.path.join(self.dir, rel)), rel)
        for rel in ("docs/requirements.md", "pm_sections.json", "requirements_extraction.json", "jobs/pm.json",
                    "docs/prd.v1.md"):
            self.assertTrue(os.path.exists(os.path.join(self.dir, rel)), rel)
        state = json.load(open(os.path.join(self.dir, "session_state.json")))
        self.assertFalse(state["gate1_approved"])
        self.assertEqual(state["gate1_status"], "changes_requested")
        self.assertNotIn("gate1_known_issues_accepted", state)
        self.assertEqual(state["gate1_reopened"][0]["qid"], "Q-002")
        qa = json.load(open(os.path.join(self.dir, "qa_log.json")))
        self.assertEqual(qa[-1]["answer"], "Make it a web app, no Android.")
        self.assertEqual(qa[-1]["source"], "change_request")
        self.assertEqual(out["superseded"]["db_rows"], {"agents": 1, "approvals": 1})
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("SELECT id FROM approvals").fetchall(), [("a2",)])  # other projects kept
        self.assertEqual(conn.execute("SELECT count(*) FROM agents").fetchone()[0], 0)
        self.assertEqual(conn.execute("SELECT count(*) FROM llm_calls").fetchone()[0], 1)  # the ledger stays
        conn.close()
        saved = json.load(open(os.path.join(old, "office_db_rows.json")))
        self.assertEqual(saved["agents"][0]["id"], "be-1")
        gate1 = main.get_gate1_state(self.sid)
        self.assertFalse(gate1["approved"])
        self.assertEqual(gate1["status"], "changes_requested")

    def test_a_change_request_is_a_source_the_prd_may_cite(self):
        import requirements_parser as rp
        qa_map = {"Q-001": {"id": "Q-001", "question": "Which leagues?", "answer": "The top cricket leagues."},
                  "Q-002": {"id": "Q-002", "question": architect.CHANGE_REQUEST_QUESTION,
                            "answer": "Make it a web app that runs in the browser.", "source": "change_request"},
                  "Q-003": {"id": "Q-003", "question": "Gate 1 review: what should change in the PRD?",
                            "answer": "Android 13 or newer: ungrounded", "source": "gate1"}}
        for platform, cited in (("Web (Browser)", ["Q-002"]), ("Android 13", None)):
            parsed = {"app_name": "Cricket", "description": "top cricket leagues", "category": "cricket leagues",
                      "platforms": platform, "qa_map": qa_map, "intake": {"project_name": "Cricket"}}
            sources = rp.ground_parsed_requirements(parsed)["overview_sources"]["platforms"]
            if cited:
                self.assertEqual(sources, cited)
            else:
                self.assertTrue(sources[0].startswith("ASM-"))  # review feedback quoting the Judge is not a source

    def test_a_second_reopen_gets_its_own_folder(self):
        self._request(True)
        _write(os.path.join(self.dir, "docs", "architecture.md"))
        state = json.load(open(os.path.join(self.dir, "session_state.json")))
        state["gate1_approved"] = True
        _write(os.path.join(self.dir, "session_state.json"), json.dumps(state))
        self.assertEqual(self._request(True)["superseded"]["folder"], os.path.join("superseded", "plan-v2"))


class BuildToolchainLimitTest(unittest.TestCase):
    def test_the_architect_is_told_what_the_sandbox_can_build(self):
        adr1 = next(t for t in architect.ADR_TOPICS if t["id"] == "ADR-001")
        self.assertIn("no network access", adr1["limit"])
        self.assertIn("Python 3 with its standard library", adr1["limit"])
        self.assertIn("native mobile app", adr1["limit"])


if __name__ == "__main__":
    unittest.main()
