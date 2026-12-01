"""
What the build team and the client see while a build runs:
- a failed test command says what project setup is missing (Python's own message for a missing tests/ folder is
  "AssertionError: Path must be within the project");
- the event log keeps one llm.call per model call, and the latest events can be read without paging.
No network, no model calls.
"""

import os
import sys
import shutil
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))

import devops
import events
import sandbox

TEST_CMD = "python3 -m unittest discover -s tests -t . -q"


class SetupHintTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, "src"))
        open(os.path.join(self.root, "src", "server.py"), "w").close()

    def test_each_missing_piece_is_named(self):
        hint = sandbox.setup_hint(TEST_CMD, self.root, "AssertionError: Path must be within the project")
        self.assertIn("there is no tests/ folder", hint)
        self.assertIn("src/ has no __init__.py", hint)
        os.makedirs(os.path.join(self.root, "tests"))
        self.assertIn("tests/ has no __init__.py", sandbox.setup_hint(TEST_CMD, self.root))
        open(os.path.join(self.root, "tests", "__init__.py"), "w").close()
        open(os.path.join(self.root, "src", "__init__.py"), "w").close()
        self.assertIn("no tests were found", sandbox.setup_hint(TEST_CMD, self.root, "NO TESTS RAN"))
        self.assertEqual(sandbox.setup_hint(TEST_CMD, self.root, "FAILED (failures=1)"), "")  # a real failure

    def test_the_developer_and_ci_both_get_the_hint(self):
        box = sandbox.Sandbox(self.root, "devops", {"lint": "python3 -m compileall -q src", "test": TEST_CMD},
                              log_dir=os.path.join(self.root, ".logs"))
        res = box.run("test")
        self.assertFalse(res["ok"])
        self.assertIn("Project setup: there is no tests/ folder", res["hint"])
        ci = devops.run_ci(box)
        self.assertIn("hint: Project setup: there is no tests/ folder", devops.ci_feedback(ci, self.root))

    def test_node_projects_are_told_about_missing_packages(self):
        hint = sandbox.setup_hint("npm test", self.root)
        self.assertIn("there is no package.json", hint)
        self.assertIn("node:test", hint)


class BuildRoundLimitTest(unittest.TestCase):
    def test_the_attempt_limit_comes_from_the_config(self):
        import build_loop
        with mock.patch("llm_client.load_router", return_value={"build_max_rounds": 2}):
            self.assertEqual(build_loop.build_round_limit(), 2)
        with mock.patch("llm_client.load_router", return_value={}):
            self.assertEqual(build_loop.build_round_limit(), build_loop.MAX_ROUNDS)


class EventLogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.db = os.path.join(self.tmp, "office.db")

    def test_one_listener_per_database(self):
        self.assertIs(events.llm_call_listener(self.db), events.llm_call_listener(self.db))

    def test_latest_events_oldest_first(self):
        for i in range(10):
            events.emit("p1", "tool.call", data={"i": i}, db_path=self.db)
        tail = events.list_events("p1", limit=3, newest=True, db_path=self.db)
        self.assertEqual([e["data"]["i"] for e in tail], [7, 8, 9])
        self.assertEqual([e["data"]["i"] for e in events.list_events("p1", limit=3, db_path=self.db)], [0, 1, 2])


if __name__ == "__main__":
    unittest.main()


class DeveloperPromptTest(unittest.TestCase):
    """The developer's prompt shows each file once, current, and does not re-send old replies."""

    def _runner(self, replies):
        import json as _json
        import llm_client
        from agent_runtime import AgentRunner
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.prompts = []
        it = iter(replies)

        def fake_query(prompt, system, **kw):
            self.prompts.append(prompt)
            self.system = system
            return {"text": _json.dumps(next(it)), "usage": {"prompt_tokens": 10, "completion_tokens": 10}}

        patch = mock.patch.object(llm_client.default_llm_client, "query", side_effect=fake_query)
        patch.start()
        self.addCleanup(patch.stop)
        box = sandbox.Sandbox(self.root, "backend", {"test": TEST_CMD}, log_dir=os.path.join(self.root, ".logs"))
        return AgentRunner("test-proj", "be-1", "backend", box)

    def test_build_roles_get_the_short_rules(self):
        import agent_runtime
        dev = agent_runtime.stable_prefix("backend", {"test": TEST_CMD})
        self.assertIn("Operating Rules for Build Agents", dev)
        self.assertNotIn("ID Scheme", dev)
        self.assertIn("ID Scheme", agent_runtime.stable_prefix("architect", {}))

    def test_files_are_shown_once_and_unchanged_rereads_are_not_resent(self):
        code = "def health():\n    return 'OK'\n"
        write = {"tool_calls": [{"name": "write_file", "input": {"path": "src/server.py", "content": code}}]}
        read = {"tool_calls": [{"name": "read_file", "input": {"path": "src/server.py"}}]}
        runner = self._runner([write, read, read, {"final": {"status": "blocked", "handoff_note": "x"}}])
        res = runner.run("task", "ctx", "t")
        # The written file is in WORKING FILES from the next round on, once per prompt.
        self.assertIn("# WORKING FILES", self.prompts[1])
        self.assertEqual(self.prompts[1].count("return 'OK'"), 1)
        self.assertIn("src/: server.py", self.prompts[1])  # BRANCH FILES
        # Reading it again while it is unchanged returns a note, not the file.
        reads = [e for e in res.tool_log if e["name"] == "read_file"]
        self.assertTrue(all(e["result"].get("unchanged") for e in reads), reads)
        self.assertTrue(all("content" not in e["result"] for e in reads))
        self.assertEqual(self.prompts[-1].count("return 'OK'"), 1)

    def test_old_replies_are_summarised_not_resent(self):
        calls = [{"tool_calls": [{"name": "write_file", "input": {"path": f"src/m{i}.py", "content": f"X{i} = {i}\n"}}]}
                 for i in range(14)]
        self._runner(calls + [{"final": {"status": "blocked", "handoff_note": "x"}}]).run("task", "ctx", "t")
        last = self.prompts[-1]
        self.assertEqual(last.count("YOUR REPLY"), 2)
        self.assertIn("Earlier in this run: write_file x", last)
        self.assertEqual(last.count('"content": "X0 = 0'), 0)  # the first reply's code is not re-sent
