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
        self.assertEqual(loop.preload_paths(skel_wt)[0], "src/server.py")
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
        res = self._runner([listing] * 10).run("task", "ctx", "t")
        self.assertEqual(res.status, "blocked")
        self.assertEqual(res.error, "no file changed in 6 rounds")
        self.assertEqual(len(self.prompts), 6)
        self.assertIn("You have changed no file in 4 rounds", self.prompts[4])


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
