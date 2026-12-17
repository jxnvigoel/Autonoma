"""
The build fixes its own process problems instead of stopping (no network, no model calls):
1. A developer's question about how to build or test goes to the Tech Lead; only a product decision reaches the client.
2. Review blocks a story that deletes another story's code or rewrites another story's tests.
3. Review blocks a new test that uses the shared database instead of the test harness.
4. QA does not blame a story for another story's test that only fails in the full run (passes on its own).
"""

import os
import sys
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))

import workspace

TEST_CMD = "python3 -m unittest discover -s tests -t . -q"


def _write(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


class SelfHealTest(unittest.TestCase):
    def _project(self):
        import build_loop
        projects = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, projects, True)
        sid = "0b0b0b0b-test-4000-8000-selfheal0001"
        os.makedirs(os.path.join(projects, sid, "docs"))
        repo = workspace.ensure_repo(sid, projects)
        loop = build_loop.BuildLoop(sid, projects_dir=projects, db_path=os.path.join(projects, "office.db"),
                                    parallelism=1)
        loop.allow, loop.repo = {"stack": "python", "commands": {"test": TEST_CMD}}, repo
        loop.save_state = lambda: None
        # main: ST-001 wrote the app module, its test and the harness
        wt = workspace.create_worktree(repo, "story/ST-001")
        _write(wt, "src/__init__.py", "")
        _write(wt, "src/a.py", "VALUE = 1\n")
        _write(wt, "tests/__init__.py", "")
        _write(wt, "tests/apptest.py", "class AppTestCase: pass\n")
        _write(wt, "tests/test_a.py", "import unittest\nfrom src import a\n\n\nclass T(unittest.TestCase):\n"
                                      "    def test_ok(self):\n        self.assertEqual(a.VALUE, 1)\n\n"
                                      "    def test_bad(self):\n        self.assertEqual(a.VALUE, 2)\n")
        workspace.commit_all(wt, "feat(ST-001): round 1", expected_branch="story/ST-001")
        ok, info = workspace.merge_branch(repo, "story/ST-001", "Merge story/ST-001")
        self.assertTrue(ok, info)
        workspace.remove_worktree(repo, wt)
        return loop, repo

    def test_review_blocks_deleting_or_rewriting_another_storys_files(self):
        loop, repo = self._project()
        wt = workspace.create_worktree(repo, "fix/ST-006-r1")
        os.remove(os.path.join(wt, "src", "a.py"))
        _write(wt, "tests/test_a.py", "# emptied\n")
        _write(wt, "src/offline.py", "X = 1\n")  # its own new file is fine
        workspace.commit_all(wt, "fix(ST-006): round 1", expected_branch="fix/ST-006-r1")
        rules = {(c["file"], c["rule"]) for c in loop._scope_checks("ST-006", wt)}
        self.assertEqual(rules, {("src/a.py", "scope.other_story"), ("tests/test_a.py", "scope.other_story")})
        self.assertEqual(loop._scope_checks("ST-001", wt), [])  # its own files: no comment
        # a client bug fix may update an older test (nit); deleting code is still a blocker
        sev = {c["file"]: c["severity"] for c in loop._scope_checks("ST-006", wt, uat=True)}
        self.assertEqual(sev, {"src/a.py": "blocker", "tests/test_a.py": "nit"})
        # ...and may delete a file the client's report names
        sev = {c["file"]: c["severity"] for c in loop._scope_checks("ST-006", wt, uat="delete the duplicate a.py")}
        self.assertEqual(sev, {"src/a.py": "nit", "tests/test_a.py": "nit"})

    def test_review_blocks_swapping_to_a_table_nothing_writes(self):
        loop, repo = self._project()
        wt = workspace.create_worktree(repo, "story/ST-002")
        _write(wt, "src/sess.py", "def add(c):\n    c.execute('INSERT INTO tbl_session (t) VALUES (1)')\n\n"
                                  "def who(c):\n    return c.execute('SELECT u FROM tbl_session').fetchone()\n")
        workspace.commit_all(wt, "feat(ST-002): sessions", expected_branch="story/ST-002")
        ok, info = workspace.merge_branch(repo, "story/ST-002", "Merge story/ST-002")
        self.assertTrue(ok, info)
        workspace.remove_worktree(repo, wt)
        wt = workspace.create_worktree(repo, "fix/ST-009-r1")
        _write(wt, "src/sess.py", "def add(c):\n    c.execute('INSERT INTO tbl_session (t) VALUES (1)')\n\n"
                                  "def who(c):\n    return c.execute('SELECT u FROM auth_session').fetchone()\n")
        _write(wt, "src/other.py", "def q(c):\n    return c.execute('SELECT * FROM tbl_match')\n")  # seeded: fine
        workspace.commit_all(wt, "fix(ST-009): round 1", expected_branch="fix/ST-009-r1")
        self.assertEqual(loop._unwritten_table_reads(wt, "main"), [("src/sess.py", "auth_session")])
        rules = {c["rule"] for c in loop._scope_checks("ST-009", wt)}
        self.assertIn("data.unwritten_table", rules)

    def test_review_blocks_a_page_rewrite_that_drops_a_feature(self):
        loop, repo = self._project()
        wt = workspace.create_worktree(repo, "story/ST-003")
        _write(wt, "src/static/login.html", "<script>fetch('/api/v1/auth/login');fetch('/api/v1/auth/signup')"
                                            "</script>\n")
        workspace.commit_all(wt, "feat(ST-003): login", expected_branch="story/ST-003")
        self.assertTrue(workspace.merge_branch(repo, "story/ST-003", "Merge story/ST-003")[0])
        workspace.remove_worktree(repo, wt)
        wt = workspace.create_worktree(repo, "fix/ST-020-r1")
        _write(wt, "src/static/login.html", "<script>fetch('/api/v1/auth/login')</script>\n")
        workspace.commit_all(wt, "fix(ST-020): round 1", expected_branch="fix/ST-020-r1")
        self.assertEqual(loop._dropped_page_calls(wt, "main"), [("src/static/login.html", "/api/v1/auth/signup")])
        self.assertIn("ui.dropped_feature", {c["rule"] for c in loop._scope_checks("ST-020", wt)})
        _write(wt, "src/static/signup.html", "<script>fetch('/api/v1/auth/signup')</script>\n")  # moved: fine
        self.assertEqual(loop._dropped_page_calls(wt, "main"), [])

    def test_a_test_opening_a_page_with_a_token_is_flagged(self):
        loop, repo = self._project()
        wt = workspace.create_worktree(repo, "fix/ST-021-r1")
        _write(wt, "tests/test_home.py", "from tests.apptest import AppTestCase\n\n\nclass T(AppTestCase):\n"
                                         "    def test_in(self):\n        self.call('GET', '/', token=self.token())\n"
                                         "    def test_api(self):\n        self.call('GET', '/api/v1/me', token='x')\n")
        workspace.commit_all(wt, "fix(ST-021): round 1", expected_branch="fix/ST-021-r1")
        self.assertEqual(loop._page_token_tests(wt), [("tests/test_home.py", "/")])
        self.assertIn("tests.unrealistic", {c["rule"] for c in loop._scope_checks("ST-021", wt)})

    def test_review_blocks_a_test_on_the_shared_database(self):
        loop, repo = self._project()
        wt = workspace.create_worktree(repo, "story/ST-007")
        _write(wt, "tests/test_matches.py", "from src import db\n\ndef setUp():\n    db.connect()\n")
        _write(wt, "tests/test_good.py", "from tests.apptest import AppTestCase\nfrom src import db\n"
                                         "class T(AppTestCase):\n    def test_x(self):\n        db.connect()\n")
        workspace.commit_all(wt, "feat(ST-007): round 1", expected_branch="story/ST-007")
        found = [(c["file"], c["rule"]) for c in loop._scope_checks("ST-007", wt)]
        self.assertEqual(found, [("tests/test_matches.py", "tests.isolation")])

    def test_another_storys_test_that_passes_alone_is_not_this_storys_bug(self):
        loop, repo = self._project()
        loop.state = {"stories": {"ST-013": {"id": "ST-013", "history": []}, "ST-001": {"id": "ST-001", "history": []}}}
        wt = workspace.create_worktree(repo, "qa/ST-013-r1")
        failing = ["test_ok (tests.test_a.T.test_ok)", "test_bad (tests.test_a.T.test_bad)"]
        self.assertEqual(loop._foreign_flaky_tests("ST-013", wt, failing, "tests/test_qa_st013.py"),
                         ["test_ok (tests.test_a.T.test_ok)"])  # test_bad fails alone too: a real failure
        # the story's own test files are always its own responsibility
        self.assertEqual(loop._foreign_flaky_tests("ST-001", wt, failing, "tests/test_qa_st001.py"), [])

    def test_a_developer_question_goes_to_the_tech_lead_first(self):
        loop, repo = self._project()
        story = {"id": "ST-006", "title": "Offline banner", "role": "frontend", "refs": {}}
        loop.state = {"stories": {"ST-006": {"id": "ST-006", "story": story, "status": "building", "rounds": 0,
                                             "history": []}}}
        import scrum
        scrum.sync_stories_to_tasks(loop.session_id, [story], db_path=loop.db_path)
        asked = SimpleNamespace(status="needs_input", rounds=1, tool_log=[], error="",
                                envelope={"status": "needs_input", "questions": ["Endpoint or JavaScript?"]})
        tasks = []

        def run(task, *a, **k):
            tasks.append(task)
            return asked

        answers = iter(["Use the page's JavaScript.", None])
        with mock.patch.object(loop, "runner", return_value=SimpleNamespace(run=run)), \
                mock.patch.object(loop, "dev_task_text", side_effect=lambda st, br, pu, fb: "TASK\n" + fb), \
                mock.patch.object(loop, "apply_skills"), \
                mock.patch.object(loop, "tech_lead_answer", side_effect=lambda *a: next(answers)):
            out = loop.dev_cycle(story, {"agent_id": "fe-1"}, "story/ST-006", "main", "build", "")
        self.assertIn("The Tech Lead answered", tasks[1])
        self.assertIn("Use the page's JavaScript.", tasks[1])
        self.assertEqual(out["escalate_to"], "client")  # the second question was a product decision

    def test_a_product_decision_is_not_answered_by_the_tech_lead(self):
        loop, repo = self._project()
        story = {"id": "ST-006", "title": "Offline banner", "refs": {}}
        loop.state = {"stories": {"ST-006": {"id": "ST-006", "story": story, "history": []}}}
        loop.log_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, loop.log_root, True)
        reply = SimpleNamespace(status="done", envelope={"answer": "Ask the client", "client_decision": True})
        with mock.patch.object(loop, "runner", return_value=SimpleNamespace(run=lambda *a, **k: reply)), \
                mock.patch.object(loop, "agent_for", return_value={"agent_id": "tech-lead-1"}):
            self.assertIsNone(loop.tech_lead_answer(story, repo, ["Free or paid plan?"]))
        reply.envelope = {"answer": "Use fetch mocks.", "client_decision": False}
        with mock.patch.object(loop, "runner", return_value=SimpleNamespace(run=lambda *a, **k: reply)), \
                mock.patch.object(loop, "agent_for", return_value={"agent_id": "tech-lead-1"}):
            self.assertEqual(loop.tech_lead_answer(story, repo, ["How to test?"]), "Use fetch mocks.")

    def test_qa_test_data_errors_go_back_to_qa_even_with_other_failures(self):
        import build_loop
        log = ("Traceback (most recent call last):\n"
               '  File "/x/repo/tests/test_qa_st013.py", line 40, in test_a\n'
               "sqlite3.OperationalError: table tbl_league has no column named sport_type\n"
               "Traceback (most recent call last):\n"
               '  File "/x/repo/tests/test_qa_st013.py", line 60, in test_b\n'
               "AssertionError: False is not true\n"
               "Traceback (most recent call last):\n"
               '  File "/x/repo/tests/test_qa_st013.py", line 70, in test_c\n'
               '  File "/x/repo/src/routes/score.py", line 9, in score\n'
               "sqlite3.IntegrityError: NOT NULL constraint failed: tbl_score.runs\n")
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        path = os.path.join(tmp, "test.log")
        with open(path, "w") as f:
            f.write(log)
        failing = ["test_a (tests.test_qa_st013.T.test_a)", "test_b (tests.test_qa_st013.T.test_b)",
                   "test_c (tests.test_qa_st013.T.test_c)"]
        reason = build_loop.BuildLoop._qa_test_data_broke_schema({"ok": False, "log_path": path}, failing)
        self.assertEqual(reason, "table tbl_league has no column named sport_type")  # app's own error stays a bug
        self.assertEqual(build_loop.BuildLoop._qa_test_data_broke_schema({"ok": True, "log_path": path}, failing), "")
        with open(path, "w") as f:  # through the fixtures helper it is still QA's data
            f.write("Traceback (most recent call last):\n"
                    '  File "/x/repo/tests/test_qa_st014.py", line 12, in test_a\n'
                    '  File "/x/repo/src/fixtures.py", line 30, in make\n'
                    "sqlite3.IntegrityError: CHECK constraint failed: is_wicket\n")
        self.assertEqual(build_loop.BuildLoop._qa_test_data_broke_schema({"ok": False, "log_path": path}, failing[:1]),
                         "CHECK constraint failed: is_wicket")

    def test_judge_passes_two_of_three_on_a_must_pass_criterion_but_not_one(self):
        loop, repo = self._project()
        story = {"id": "ST-003", "title": "Score page", "role": "fullstack", "points": 5, "refs": {}}
        loop.state = {"stories": {"ST-003": {"id": "ST-003", "story": story, "history": []}}}
        loop.log_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, loop.log_root, True)
        ids = ["e2e_vertical_slice", "contract_integrity", "back_to_front_order", "security_and_auth",
               "ui_state_and_a11y", "clean_execution"]

        def verdict(low):
            scores = [{"criterion": c, "score": low.get(c, 3), "max": 3, "evidence": "src/x.py:1",
                       "fix": "update docs/openapi.yaml" if c == "contract_integrity" else "add aria-live"}
                      for c in ids]
            reply = SimpleNamespace(status="done", degraded=False, envelope={"scores": scores, "unsupported_claims": []})
            return SimpleNamespace(run=lambda *a, **k: reply)

        qa = {"passed": True, "regression": {"tests_run": 80}}
        with mock.patch.object(loop, "agent_for", return_value={"agent_id": "judge-1"}), \
                mock.patch.object(loop, "record_review"), mock.patch.object(loop, "emit"):
            with mock.patch.object(loop, "runner", return_value=verdict({"ui_state_and_a11y": 2})):
                self.assertTrue(loop.judge_story(story, "diff", qa)["pass"])  # 17/18, a 2 of 3 is a follow-up
            with mock.patch.object(loop, "runner", return_value=verdict({"ui_state_and_a11y": 1})):
                self.assertFalse(loop.judge_story(story, "diff", qa)["pass"])  # 1 of 3 fails a must_pass
            with mock.patch.object(loop, "runner", return_value=verdict({"contract_integrity": 0})):
                res = loop.judge_story(story, "diff", qa)
                self.assertTrue(res["pass"])  # a contract edit is the Architect's gap, not the developer's
                self.assertIn("cannot edit docs/openapi.yaml", res["feedback"])
                self.assertEqual(loop.state["contract_gaps"][-1]["story"], "ST-003")

    def test_contract_edits_on_a_story_branch_are_restored_and_logged(self):
        loop, repo = self._project()
        loop.state = {"stories": {"ST-005": {"id": "ST-005", "history": []}}}
        wt0 = workspace.create_worktree(repo, "story/ST-000")
        _write(wt0, "docs/openapi.yaml", "paths: {}\n")
        workspace.commit_all(wt0, "docs: contract", expected_branch="story/ST-000")
        workspace.merge_branch(repo, "story/ST-000", "Merge contract")
        workspace.remove_worktree(repo, wt0)
        wt = workspace.create_worktree(repo, "story/ST-005")
        _write(wt, "docs/openapi.yaml", "paths: {/live: {}}\n")
        _write(wt, "docs/adr/ADR-009.md", "# new ADR\n")
        _write(wt, "src/live.py", "X = 1\n")
        workspace.commit_all(wt, "feat(ST-005): round 1", expected_branch="story/ST-005")
        with mock.patch.object(loop, "emit"):
            note = loop._revert_contract_edits("ST-005", wt, "main", "story/ST-005")
        self.assertIn("docs/openapi.yaml", note)
        self.assertEqual(open(os.path.join(wt, "docs", "openapi.yaml")).read(), "paths: {}\n")
        self.assertFalse(os.path.exists(os.path.join(wt, "docs", "adr", "ADR-009.md")))
        self.assertTrue(os.path.isfile(os.path.join(wt, "src", "live.py")))  # the story's code stays
        self.assertEqual(workspace.changed_files(wt), ["src/live.py"])
        self.assertIn("/live", loop.state["contract_gaps"][-1]["gaps"][0])
        self.assertEqual(loop._revert_contract_edits("ST-005", wt, "main", "story/ST-005"), "")  # once only

    def test_a_history_placeholder_is_not_written_as_file_content(self):
        import sandbox
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        box = sandbox.Sandbox(root, "fullstack", {}, write_scope=["tests/", "src/"])
        with self.assertRaises(sandbox.SandboxError):
            box.write_file("tests/test_x.py", "<3200 chars>")
        box.write_file("tests/test_x.py", "x = '<3200 chars>'\n")  # real content that mentions it is fine
        with self.assertRaises(sandbox.SandboxError):
            box.edit_file("tests/test_x.py", "x", "<12 chars>")

    def test_a_hanging_test_times_out_fast_and_says_where(self):
        import sandbox
        import time as _time
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        _write(root, "tests/__init__.py", "")
        _write(root, "tests/test_hang.py", "import time, unittest\n\n\nclass T(unittest.TestCase):\n"
                                          "    def test_stream(self):\n        time.sleep(60)\n")
        box = sandbox.Sandbox(root, "fullstack", {"test": TEST_CMD}, write_scope=["tests/"], timeout_s=3)
        t0 = _time.time()
        res = box.run("test")
        self.assertLess(_time.time() - t0, 20)
        self.assertFalse(res["ok"])
        log = open(res["log_path"]).read()
        self.assertIn("TIMEOUT after 3s", log)
        self.assertIn("test_hang.py:6", log)  # the line the test is stuck on

    def test_a_change_that_broke_another_storys_tests_is_restored(self):
        import devops
        loop, repo = self._project()
        loop.log_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, loop.log_root, True)
        loop.state = {"stories": {"ST-014": {"id": "ST-014", "history": []}}}
        wt2 = workspace.create_worktree(repo, "story/ST-002")
        _write(wt2, "src/b.py", "def balls():\n    return 200\n")
        _write(wt2, "tests/test_b.py", "import unittest\nfrom src import b\n\n\nclass B(unittest.TestCase):\n"
                                       "    def test_balls(self):\n        self.assertEqual(b.balls(), 200)\n")
        workspace.commit_all(wt2, "feat(ST-002): round 1", expected_branch="story/ST-002")
        workspace.merge_branch(repo, "story/ST-002", "Merge story/ST-002")
        workspace.remove_worktree(repo, wt2)
        wt = workspace.create_worktree(repo, "story/ST-014")
        _write(wt, "src/b.py", "def balls():\n    return 400\n")  # rewrote ST-002's endpoint
        _write(wt, "src/refresh.py", "X = 1\n")  # its own work stays
        workspace.commit_all(wt, "feat(ST-014): round 1", expected_branch="story/ST-014")
        box = loop.sandbox_for(wt, "fullstack", "ST-014")
        ci = devops.run_ci(box)
        self.assertIn("test_balls (tests.test_b.B.test_balls)", loop._ci_failing(ci))
        with mock.patch.object(loop, "emit"):
            ci2, note = loop._restore_files_that_broke_other_stories("ST-014", wt, "main", "story/ST-014", box, ci)
        self.assertIn("src/b.py", note)
        self.assertNotIn("test_balls (tests.test_b.B.test_balls)", loop._ci_failing(ci2))
        self.assertEqual(open(os.path.join(wt, "src", "b.py")).read(), "def balls():\n    return 200\n")
        self.assertTrue(os.path.isfile(os.path.join(wt, "src", "refresh.py")))
        # nothing of another story's was edited: nothing to restore
        self.assertIsNone(loop._restore_files_that_broke_other_stories("ST-014", wt, "main", "story/ST-014", box, ci2))

    def test_a_new_file_that_takes_over_another_storys_route_is_removed(self):
        import devops
        loop, repo = self._project()
        loop.log_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, loop.log_root, True)
        loop.state = {"stories": {"ST-014": {"id": "ST-014", "history": []}}}
        wt2 = workspace.create_worktree(repo, "story/ST-002")
        _write(wt2, "src/b.py", "def route(*a, **k):\n    pass\n\n\nroute('GET', '/api/v1/matches/{matchId}/balls')\n\n\n"
                                "def balls():\n    return 200\n")
        _write(wt2, "tests/test_b.py", "import unittest\nfrom src import b\n\n\nclass B(unittest.TestCase):\n"
                                       "    def test_balls(self):\n        self.assertEqual(b.balls(), 200)\n")
        workspace.commit_all(wt2, "feat(ST-002): round 1", expected_branch="story/ST-002")
        workspace.merge_branch(repo, "story/ST-002", "Merge story/ST-002")
        workspace.remove_worktree(repo, wt2)
        wt = workspace.create_worktree(repo, "story/ST-014")
        _write(wt, "src/b.py", open(os.path.join(wt, "src", "b.py")).read().replace("return 200", "return 400"))
        _write(wt, "src/balls2.py", "from src.b import route\n\nroute('/api/v1/matches/<int:match_id>/balls', "
                                    "methods=['GET'])\n")
        _write(wt, "src/refresh.py", "X = 1\n")
        workspace.commit_all(wt, "feat(ST-014): round 1", expected_branch="story/ST-014")
        self.assertEqual(loop._duplicate_routes(wt, "main"),
                         [("src/balls2.py", "GET", "/api/v1/matches/{}/balls", "src/b.py")])
        box = loop.sandbox_for(wt, "fullstack", "ST-014")
        with mock.patch.object(loop, "emit"):
            ci2, note = loop._restore_files_that_broke_other_stories(
                "ST-014", wt, "main", "story/ST-014", box, devops.run_ci(box))
        self.assertIn("src/balls2.py", note)
        self.assertFalse(os.path.exists(os.path.join(wt, "src", "balls2.py")))
        self.assertTrue(os.path.isfile(os.path.join(wt, "src", "refresh.py")))
        self.assertEqual(loop._duplicate_routes(wt, "main"), [])

    def test_an_approved_branch_that_cannot_merge_is_rebuilt_once_on_main(self):
        loop, repo = self._project()
        story = {"id": "ST-005", "title": "Live", "refs": {}}
        loop.state = {"stories": {"ST-005": {"id": "ST-005", "story": story, "status": "building", "history": []}}}
        import scrum
        scrum.sync_stories_to_tasks(loop.session_id, [story], db_path=loop.db_path)
        wt = workspace.create_worktree(repo, "story/ST-005")
        _write(wt, "src/a.py", "VALUE = 5\n")
        workspace.commit_all(wt, "feat(ST-005): round 1", expected_branch="story/ST-005")
        other = workspace.create_worktree(repo, "story/ST-002")
        _write(other, "src/a.py", "VALUE = 2\n")
        workspace.commit_all(other, "feat(ST-002): round 1", expected_branch="story/ST-002")
        workspace.merge_branch(repo, "story/ST-002", "Merge story/ST-002")
        with mock.patch.object(loop, "_bring_main_in", return_value=False), mock.patch.object(loop, "emit"), \
                mock.patch.object(loop, "escalate") as esc:
            self.assertFalse(loop.merge("ST-005", "story/ST-005", wt, "Merge story/ST-005"))
            st = loop.story_state("ST-005")
            self.assertEqual((st["status"], st["rebuilt_on_main"]), ("todo", True))
            self.assertIn("VALUE = 5", st["carry_feedback"])  # the approved change is the reference
            _, heads = workspace.git(["branch", "--format=%(refname:short)"], repo)
            self.assertNotIn("story/ST-005", heads.split())
            self.assertTrue(any(h.startswith("archive/story/ST-005-") for h in heads.split()))
            esc.assert_not_called()
            wt2 = workspace.create_worktree(repo, "story/ST-005")  # the rebuilt branch, still conflicting
            _write(wt2, "src/a.py", "VALUE = 7\n")
            workspace.commit_all(wt2, "feat(ST-005): round 1", expected_branch="story/ST-005")
            other2 = workspace.create_worktree(repo, "story/ST-009")
            _write(other2, "src/a.py", "VALUE = 9\n")
            workspace.commit_all(other2, "feat(ST-009): round 1", expected_branch="story/ST-009")
            workspace.merge_branch(repo, "story/ST-009", "Merge story/ST-009")
            self.assertFalse(loop.merge("ST-005", "story/ST-005", wt2, "Merge story/ST-005"))
            esc.assert_called_once()  # only once: the second time it goes to the Tech Lead

    def test_a_test_that_mocks_the_database_is_refused_when_the_harness_exists(self):
        import sandbox
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        box = sandbox.Sandbox(root, "fullstack", {}, write_scope=["tests/", "src/"])
        mocked = "from unittest.mock import patch\n@patch('src.routes.live.db')\ndef t(mock_db):\n    mock_conn = 1\n"
        box.write_file("tests/test_free.py", mocked)  # no harness yet: allowed
        box.write_file("tests/apptest.py", "class AppTestCase: pass\n")
        with self.assertRaises(sandbox.SandboxError):
            box.write_file("tests/test_live.py", mocked)
        box.write_file("tests/test_live.py", "from tests.apptest import AppTestCase\n")
        with self.assertRaises(sandbox.SandboxError):
            box.edit_file("tests/test_live.py", "AppTestCase\n", "AppTestCase\nmock_conn = None\n")
        box.write_file("src/thing.py", mocked)  # app code is not a test


    def _gap_loop(self, spec, titles):
        import build_loop
        projects = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, projects, True)
        sid = "0b0b0b0b-test-4000-8000-selfheal0002"
        os.makedirs(os.path.join(projects, sid, "docs"))
        _write(os.path.join(projects, sid), "docs/openapi.yaml", spec)
        loop = build_loop.BuildLoop(sid, projects_dir=projects, db_path=os.path.join(projects, "office.db"),
                                    parallelism=1)
        stories = [{"id": "ST-%03d" % (i + 1), "title": t} for i, t in enumerate(titles)]
        return loop, stories

    def test_engine_adds_sign_in_and_demo_data_stories_the_plan_left_out(self):
        secured = "paths:\n  /api/v1/matches:\n    get:\n      security:\n        - bearerAuth: []\n" \
                  "      responses:\n        '401':\n          description: no session\n"
        loop, stories = self._gap_loop(secured, ["Walking skeleton", "Match list API", "Score page"])
        extra = loop._completion_stories(stories)
        self.assertEqual([s["id"] for s in extra], ["ST-004", "ST-005", "ST-006"])
        self.assertIn("Sign-in", extra[0]["title"])
        self.assertIn("App shell", extra[1]["title"])  # a score page and no navigation story
        self.assertIn("Demo data", extra[2]["title"])
        self.assertEqual(extra[0]["depends_on"], ["ST-001"])
        q_ids = [q["id"] for q in loop._load_json(os.path.join(loop.pdir, "qa_log.json"), [])]
        self.assertEqual(q_ids, [e["refs"]["q"][0] for e in extra])
        # decided once: a restart keeps the same stories and does not add questions again
        self.assertEqual(loop._completion_stories(stories), extra)
        self.assertEqual(len(loop._load_json(os.path.join(loop.pdir, "qa_log.json"), [])), 3)
        # the titles trigger the library's sign-in, navigation and demo-data packs
        import skill_library as sl
        lib = sl.load_library()
        self.assertGreaterEqual(sl._trigger_score(lib["login-page"], extra[0]["title"]), 1)
        self.assertGreaterEqual(sl._trigger_score(lib["nav-shell"], extra[1]["title"]), 1)
        self.assertGreaterEqual(sl._trigger_score(lib["seed-demo"], extra[2]["title"]), 1)

    def test_no_extra_stories_when_the_plan_already_covers_them(self):
        open_api = "paths:\n  /api/v1/matches:\n    get:\n      responses:\n        '200':\n          description: ok\n"
        loop, stories = self._gap_loop(open_api, ["Walking skeleton", "Match list"])
        self.assertEqual([s["title"] for s in loop._completion_stories(stories)],
                         ["Demo data: seed the database with sample data for the preview"])
        secured = "paths:\n  /api/v1/auth/login:\n    post:\n      responses:\n        '401':\n          description: x\n"
        loop, stories = self._gap_loop(secured, ["Walking skeleton", "Seed demo data"])
        self.assertEqual(loop._completion_stories(stories), [])
        loop, stories = self._gap_loop(secured.replace("/api/v1/auth/login", "/api/v1/things"),
                                       ["Walking skeleton", "User can log in", "Populate the database"])
        self.assertEqual(loop._completion_stories(stories), [])


    def test_ci_feedback_names_the_storys_contract_endpoint_nobody_registers(self):
        import build_loop
        wt = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, wt, True)
        _write(wt, "docs/openapi.yaml", "paths:\n  /api/v1/leagues/{leagueId}:\n    get:\n"
                                        "      summary: API-003 league detail\n")
        _write(wt, "src/routes/scores.py", "route('GET', '/api/v1/matches/{matchId}/live-score', f)\n")
        loop = build_loop.BuildLoop.__new__(build_loop.BuildLoop)
        story = {"id": "ST-005", "refs": {"api": ["API-003"]}}
        self.assertEqual(loop._missing_story_routes(story, wt), [("API-003", "GET", "/api/v1/leagues/{leagueId}")])
        _write(wt, "src/routes/leagues.py", '@route("GET", "/api/v1/leagues/{id}")\ndef detail(h, p): pass\n')
        self.assertEqual(loop._missing_story_routes(story, wt), [])


    def test_skill_acceptance_tests_stay_when_the_skill_code_does_not_fit(self):
        loop, repo = self._project()
        wt = workspace.create_worktree(repo, "story/ST-016")
        _write(wt, "src/web.py", "ROUTES = {}\ndef route(*a, **k):\n    return lambda f: f\n")
        _write(wt, "src/auth.py", "def create_session(user_id):\n    return 'x'\n")  # the app's own auth module
        workspace.commit_all(wt, "feat(ST-016): base", expected_branch="story/ST-016")
        story = {"id": "ST-016", "title": "Sign-in page: users sign up, log in and log out", "refs": {}}
        loop.state = {"stories": {"ST-016": {"story": story}}}
        loop.items = {}
        loop.emit = lambda *a, **k: None
        loop._history = lambda *a, **k: None
        summary = loop.apply_skills(story, wt, "story/ST-016", "fullstack")
        self.assertEqual(summary.get("acceptance_tests"), ["tests/test_auth_routes.py"])
        self.assertTrue(os.path.isfile(os.path.join(wt, "tests", "test_auth_routes.py")))
        self.assertFalse(os.path.exists(os.path.join(wt, "src", "routes", "auth_routes.py")))
        self.assertIn("ACCEPTANCE TESTS", summary["guide"])
        self.assertEqual(workspace.git(["status", "--porcelain"], wt)[1].strip(), "")
        self.assertEqual([c for c in loop._scope_checks("ST-016", wt) if c["rule"] == "scope.acceptance_test"], [])
        _write(wt, "tests/test_auth_routes.py", "# emptied\n")
        self.assertEqual([c["rule"] for c in loop._scope_checks("ST-016", wt) if c["rule"] == "scope.acceptance_test"],
                         ["scope.acceptance_test"])
        # before CI the engine puts the acceptance test back and tells the developer
        workspace.commit_all(wt, "feat(ST-016): round 1", expected_branch="story/ST-016")
        self.assertIn("tests/test_auth_routes.py", loop._restore_acceptance_tests("ST-016", wt, "story/ST-016"))
        self.assertEqual([c for c in loop._scope_checks("ST-016", wt) if c["rule"] == "scope.acceptance_test"], [])
        self.assertEqual(loop._restore_acceptance_tests("ST-016", wt, "story/ST-016"), "")


    def test_shared_code_another_story_wrote_is_restored_when_a_third_storys_tests_break(self):
        loop, repo = self._project()
        wt = workspace.create_worktree(repo, "story/ST-002")  # ST-002 relies on ST-001's src/a.py
        _write(wt, "tests/test_b.py", "import unittest\nfrom src import a\n\n\nclass B(unittest.TestCase):\n"
                                      "    def test_value(self):\n        self.assertEqual(a.VALUE, 1)\n")
        _write(wt, "src/b.py", "B = 1\n")
        workspace.commit_all(wt, "feat(ST-002): round 1", expected_branch="story/ST-002")
        self.assertTrue(workspace.merge_branch(repo, "story/ST-002", "Merge story/ST-002")[0])
        workspace.remove_worktree(repo, wt)
        wt = workspace.create_worktree(repo, "story/ST-018")
        _write(wt, "src/a.py", "VALUE = 5\n")  # shared code of ST-001, changed by ST-018
        _write(wt, "src/b.py", "B = 2\n")      # ST-002's file, the story's own fix: must stay
        workspace.commit_all(wt, "feat(ST-018): round 1", expected_branch="story/ST-018")
        loop.emit = lambda *a, **k: None
        loop._history = lambda *a, **k: None
        sandbox = loop.sandbox_for(wt, "fullstack", "ST-018")
        ci = build_loop_ci = __import__("devops").run_ci(sandbox)
        self.assertFalse(ci["green"])
        healed = loop._restore_shared_files_that_broke_other_stories("ST-018", wt, "main", "story/ST-018", sandbox, ci)
        self.assertIsNotNone(healed)
        self.assertIn("src/a.py", healed[1])
        self.assertEqual(open(os.path.join(wt, "src", "a.py")).read(), "VALUE = 1\n")
        self.assertEqual(open(os.path.join(wt, "src", "b.py")).read(), "B = 2\n")


    def test_the_same_review_demand_is_recognised_across_reviews(self):
        import build_loop
        key = build_loop.BuildLoop._demand_key
        a = {"file": "src/routes/auth_fix.py", "issue": "Logout deletes from 'tbl_session' instead of 'auth_session'"}
        b = {"file": "src/routes/auth_fix.py", "issue": "Logout deletes from tbl_session instead of auth_session."}
        c = {"file": "src/routes/auth.py", "issue": "Logout deletes from tbl_session instead of auth_session."}
        self.assertEqual(key(a), key(b))
        self.assertNotEqual(key(a), key(c))


    def test_reworded_review_demand_is_still_the_same_demand(self):
        import build_loop
        key = build_loop.BuildLoop._demand_key
        a = {"file": "src/routes/auth_fix.py", "issue": "Logout deletes from 'tbl_session' instead of 'auth_session'",
             "fix": "Change the table name to 'auth_session'"}
        b = {"file": "src/routes/auth_fix.py",
             "issue": "The logout function deletes from 'tbl_session' but should delete from 'auth_session'",
             "fix": "Use auth_session in the DELETE"}
        self.assertEqual(key(a), key(b))

    def test_developer_can_delete_a_file_in_scope(self):
        from sandbox import Sandbox, SandboxError
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        _write(root, "src/routes/dup.py", "x = 1\n")
        box = Sandbox(root, "fullstack", {})
        ok, res = box.call("delete_file", {"path": "src/routes/dup.py"})
        self.assertTrue(ok, res)
        self.assertFalse(os.path.exists(os.path.join(root, "src", "routes", "dup.py")))
        ok, res = box.call("delete_file", {"path": "src/routes/dup.py"})
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
