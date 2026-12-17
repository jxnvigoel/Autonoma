"""
Lower token use per developer attempt (no network, no model calls):
1. The walking skeleton is written by code from the approved schema, and its own tests pass.
   Story branches made before it are set aside, so those stories start again on the base.
2. A re-read of a file already shown in full is answered with a note, whatever line range it asks for.
3. The app's files are in the developer's first prompt.
4. Written Python files are compiled and the tests run automatically after a reply that changed files.
5. An attempt that changes nothing is warned after 4 rounds and ended after 6.
"""

import os
import sys
import json
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))

import scaffold
import sandbox
import workspace

SCHEMA_MD = """# Data Schema
| Table | Description |
|---|---|
| **tbl_league** (TBL-01) | Leagues |

```sql
CREATE TABLE tbl_league (league_id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE tbl_match (match_id TEXT PRIMARY KEY, league_id TEXT REFERENCES tbl_league(league_id), status TEXT);
CREATE INDEX idx_match_league ON tbl_match(league_id);
```
"""
TEST_CMD = "python3 -m unittest discover -s tests -t . -q"


class ScaffoldTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_the_generated_base_passes_its_own_checks(self):
        written = scaffold.write_python_scaffold(self.root, "Cricket <Scores>", SCHEMA_MD)
        self.assertIn("src/schema.sql", written)
        self.assertIn("CREATE TABLE tbl_match", open(os.path.join(self.root, "src", "schema.sql")).read())
        env = dict(os.environ, APP_DATA_DIR=os.path.join(self.root, ".appdata"))
        for cmd in ("python3 -m compileall -q src tests", TEST_CMD, "python3 -m src.seed", "python3 -m src.migrate"):
            proc = subprocess.run(cmd.split(), cwd=self.root, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, f"{cmd}\n{proc.stdout}\n{proc.stderr}")
        self.assertIn(".appdata/", open(os.path.join(self.root, ".gitignore")).read())
        self.assertNotIn("<Scores>", open(os.path.join(self.root, "src", "static", "index.html")).read())

    def test_nothing_is_written_over_existing_code_or_without_sql(self):
        os.makedirs(os.path.join(self.root, "src"))
        self.assertEqual(scaffold.write_python_scaffold(self.root, "x", SCHEMA_MD), [])
        other = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, other, True)
        self.assertEqual(scaffold.write_python_scaffold(other, "x", "# Schema\n- users: id, email\n"), [])


class EnsureScaffoldTest(unittest.TestCase):
    SKELETON = {"id": "ST-001", "title": "Walking skeleton: app scaffold, migrations, health check", "role": "devops",
                "definition_of_done": ["Tech Lead approved"], "refs": {}}

    def _project(self):
        import build_loop
        projects = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, projects, True)
        sid = "0b0b0b0b-test-4000-8000-scaffold0001"
        docs = os.path.join(projects, sid, "docs")
        os.makedirs(docs)
        with open(os.path.join(docs, "schema.md"), "w") as f:
            f.write(SCHEMA_MD)
        repo = workspace.ensure_repo(sid, projects)
        loop = build_loop.BuildLoop(sid, projects_dir=projects, db_path=os.path.join(projects, "office.db"),
                                    parallelism=1)
        loop.allow, loop.repo = {"stack": "python", "commands": {"lint": "python3 -m compileall -q src tests",
                                                               "test": TEST_CMD}}, repo
        return loop, repo

    def test_the_base_goes_on_the_skeleton_story_branch_and_old_branches_are_set_aside(self):
        loop, repo = self._project()
        wt = workspace.create_worktree(repo, "story/ST-002")
        with open(os.path.join(wt, "migrate.py"), "w") as f:
            f.write("# a hand-made copy of the schema\n")
        workspace.commit_all(wt, "feat(ST-002): round 1", expected_branch="story/ST-002")

        restarted, skeleton = loop.ensure_scaffold([self.SKELETON, {"id": "ST-002", "title": "Leagues"}])
        self.assertEqual(skeleton, "ST-001")
        self.assertEqual(sorted(restarted), ["ST-001", "ST-002"])
        self.assertFalse(os.path.isdir(os.path.join(repo, "src")))  # main gets it only when ST-001 merges
        _, heads = workspace.git(["branch", "--format=%(refname:short)"], repo)
        self.assertTrue(any(h.startswith("archive/story/ST-002-") for h in heads.split()))
        skel_wt = workspace.create_worktree(repo, "story/ST-001")
        self.assertTrue(os.path.isfile(os.path.join(skel_wt, "src", "schema.sql")))
        self.assertEqual(loop.preload_paths(skel_wt)[0], "src/web.py")  # feature-module layout: helpers first
        self.assertNotIn("src/schema.sql", loop.preload_paths(skel_wt))
        self.assertEqual(loop.ensure_scaffold([self.SKELETON]), ([], None))  # once only

    def test_no_skeleton_story_means_no_base(self):
        loop, repo = self._project()
        self.assertEqual(loop.ensure_scaffold([{"id": "ST-001", "title": "Sign in"}]), ([], None))

    def test_the_skeleton_story_reaches_the_tech_lead_without_a_developer_run(self):
        loop, repo = self._project()
        _, sid = loop.ensure_scaffold([self.SKELETON])
        loop.state = {"stories": {sid: {"id": sid, "story": self.SKELETON, "status": "building", "rounds": 0,
                                        "history": [], "engine_base": True}}}
        loop.save_state = lambda: None
        import scrum
        scrum.sync_stories_to_tasks(loop.session_id, [self.SKELETON], db_path=loop.db_path)
        reviews = []

        def review(story, wt, ci):
            reviews.append(ci["green"])
            return {"decision": "approve", "comments": []}

        with mock.patch.object(loop, "runner", side_effect=AssertionError("no developer run")), \
                mock.patch.object(loop, "tech_lead_review", side_effect=review), \
                mock.patch.object(loop, "record_test_run"):
            out = loop.dev_cycle(self.SKELETON, {"agent_id": "devops-1"}, f"story/{sid}", "main", "build", "")
        self.assertTrue(out["approved"])
        self.assertEqual(reviews, [True])  # CI was green on the generated base
        self.assertIn("src/server.py", out["diff"])


class RuntimeChecksTest(unittest.TestCase):
    def _runner(self, replies, files=None):
        import llm_client
        from agent_runtime import AgentRunner
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        for rel, text in (files or {}).items():
            os.makedirs(os.path.dirname(os.path.join(self.root, rel)), exist_ok=True)
            with open(os.path.join(self.root, rel), "w") as f:
                f.write(text)
        self.prompts = []
        it = iter(replies)

        def fake_query(prompt, system, **kw):
            self.prompts.append(prompt)
            return {"text": json.dumps(next(it)), "usage": {"prompt_tokens": 10, "completion_tokens": 10}}

        patch = mock.patch.object(llm_client.default_llm_client, "query", side_effect=fake_query)
        patch.start()
        self.addCleanup(patch.stop)
        box = sandbox.Sandbox(self.root, "backend", {"test": TEST_CMD}, log_dir=os.path.join(self.root, ".logs"))
        return AgentRunner("test-proj", "be-1", "backend", box)

    def test_preloaded_files_are_in_the_first_prompt_and_ranged_rereads_get_a_note(self):
        files = {"src/__init__.py": "", "src/server.py": "ROUTES = {}\n"}
        read = {"tool_calls": [{"name": "read_file", "input": {"path": "src/server.py", "start": 1, "end": 400}}]}
        res = self._runner([read, {"final": {"status": "blocked", "handoff_note": "x"}}], files).run(
            "task", "ctx", "t", preload=["src/server.py"])
        self.assertIn("## src/server.py\nROUTES = {}", self.prompts[0])
        self.assertTrue(res.tool_log[0]["result"].get("unchanged"))

    def test_writes_are_compiled_and_tested_automatically(self):
        write = {"tool_calls": [{"name": "write_file", "input": {"path": "src/bad.py", "content": "def f(:\n"}}]}
        res = self._runner([write, {"final": {"status": "blocked", "handoff_note": "x"}}]).run("task", "ctx", "t")
        self.assertIn("syntax_error", res.tool_log[0]["result"])
        self.assertEqual(res.tool_log[1]["name"], "run_tests")
        self.assertTrue(res.tool_log[1]["input"]["automatic"])
        self.assertIn("SYNTAX ERROR line 1", self.prompts[1])

    def test_an_attempt_that_changes_nothing_is_warned_then_ended(self):
        listing = {"tool_calls": [{"name": "list_files", "input": {}}]}
        res = self._runner([listing] * 14).run("task", "ctx", "t")
        self.assertEqual(res.status, "blocked")
        self.assertEqual(res.error, "no file changed in 10 rounds")
        self.assertEqual(len(self.prompts), 10)
        self.assertIn("You have changed no file in 3 rounds", self.prompts[3])
        self.assertIn("Stop reading", self.prompts[3])  # re-reading the same listing is called out first


if __name__ == "__main__":
    unittest.main()


class RequestSizeTest(unittest.TestCase):
    """A review's task carries the whole diff: it must still fit Groq's per-request limit."""

    def _runner(self):
        from agent_runtime import AgentRunner
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        box = sandbox.Sandbox(root, "tech-lead", {}, log_dir=os.path.join(root, ".logs"), write_scope=[])
        return AgentRunner("test-proj", "tech-lead-1", "tech-lead", box)

    def test_a_long_task_is_shortened_to_fit(self):
        import llm_client
        sizes = []

        def fake_query(prompt, system, max_tokens, **kw):
            sizes.append((len(system) + len(prompt)) // 3 + 50 + max_tokens)
            return {"text": json.dumps({"final": {"status": "done"}}), "usage": {"prompt_tokens": 1, "completion_tokens": 1}}

        with mock.patch.object(llm_client.default_llm_client, "request_token_limit", return_value=8000), \
                mock.patch.object(llm_client.default_llm_client, "query", side_effect=fake_query):
            res = self._runner().run("Review\n# DIFF\n" + "+ line of code\n" * 3000, "C" * 8000, "t")
        self.assertEqual(res.status, "done")
        self.assertTrue(all(s <= 8000 for s in sizes), sizes)

    def test_a_request_the_provider_refuses_as_too_large_is_sent_again_smaller(self):
        import llm_client
        prompts = []

        def fake_query(prompt, system, max_tokens, **kw):
            prompts.append(len(prompt))
            if len(prompts) == 1:
                raise RuntimeError("Groq call to m gave up after 5 attempts (last HTTP status 413)")
            return {"text": json.dumps({"final": {"status": "done"}}), "usage": {"prompt_tokens": 1, "completion_tokens": 1}}

        with mock.patch.object(llm_client.default_llm_client, "request_token_limit", return_value=None), \
                mock.patch.object(llm_client.default_llm_client, "query", side_effect=fake_query):
            res = self._runner().run("Review\n# DIFF\n" + "+ x\n" * 8000, "ctx", "t")
        self.assertEqual(res.status, "done")
        self.assertLess(prompts[1], prompts[0])

    def test_generated_files_are_left_out_of_the_review_diff(self):
        import build_loop
        diff = ("diff --git a/src/schema.sql b/src/schema.sql\n+CREATE TABLE t (id INT);\n"
                "diff --git a/src/server.py b/src/server.py\n+ROUTES = {}\n")
        out = build_loop._without_generated_files(diff)
        self.assertNotIn("CREATE TABLE", out)
        self.assertIn("src/server.py", out)
        self.assertIn("not shown: src/schema.sql", out)


class QaRoundTest(unittest.TestCase):
    def test_tests_that_cannot_reach_the_app_are_qas_mistake(self):
        import build_loop
        log = tempfile.NamedTemporaryFile("w", suffix=".log", delete=False)
        log.write("ERROR: test_health (tests.test_qa_st001.TestApp)\nConnectionRefusedError: [Errno 61] Connection refused\n")
        log.close()
        self.addCleanup(os.remove, log.name)
        check = build_loop.BuildLoop._qa_tests_could_not_reach_app
        reg = {"ok": False, "log_path": log.name}
        self.assertIn("ConnectionRefusedError", check(reg, ["test_health (tests.test_qa_st001.TestApp)"]))
        # A developer's test failing is a real failure, whatever the log says.
        self.assertEqual(check(reg, ["test_health (tests.test_skeleton.WalkingSkeletonTest)"]), "")
        self.assertEqual(check({"ok": True, "log_path": log.name}, []), "")

    def test_a_new_round_does_not_inherit_a_failed_rounds_branch(self):
        loop, repo = EnsureScaffoldTest._project(self)
        wt = workspace.create_worktree(repo, "qa/ST-001-r1")
        with open(os.path.join(wt, "broken_test.py"), "w") as f:
            f.write("x\n")
        workspace.commit_all(wt, "test(ST-001): QA round 1", expected_branch="qa/ST-001-r1")
        loop._set_aside_branch("qa/ST-001-r1")
        fresh = workspace.create_worktree(repo, "qa/ST-001-r1")
        self.assertFalse(os.path.exists(os.path.join(fresh, "broken_test.py")))
        _, heads = workspace.git(["branch", "--format=%(refname:short)"], repo)
        self.assertTrue(any(h.startswith("archive/qa/ST-001-r1-") for h in heads.split()))


class JudgeRubricTest(unittest.TestCase):
    def test_devops_stories_that_change_app_code_are_judged_as_app_code(self):
        from build_loop import rubric_role
        app = "diff --git a/src/server.py b/src/server.py\n+x\n"
        deploy = "diff --git a/Dockerfile b/Dockerfile\n+FROM python:3.12-slim\n"
        self.assertEqual(rubric_role({"role": "devops"}, app), "fullstack")
        self.assertEqual(rubric_role({"role": "devops"}, app + deploy), "devops")
        self.assertEqual(rubric_role({"role": "backend"}, app), "backend")


class ReplyFormTest(unittest.TestCase):
    def test_a_bare_verdict_is_taken_as_the_final_answer(self):
        from agent_runtime import normalize_reply, validate_reply
        tools = ["read_file", "list_files"]
        for reply in ({"scores": [{"criterion": "x", "score": 3}], "unsupported_claims": []},
                      {"final": {"scores": [], "handoff_note": "ok"}},
                      {"decision": "approve", "comments": []}):
            obj, notes = normalize_reply(reply, tools, [])
            self.assertIsNone(validate_reply(obj, tools), reply)
            self.assertEqual(obj["final"]["status"], "done")
            self.assertTrue(notes)
        obj, _ = normalize_reply({"name": "read_file", "input": {"path": "a"}}, tools, [])
        self.assertEqual(obj["tool_calls"][0]["name"], "read_file")  # a tool call is still a tool call
