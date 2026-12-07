"""
The walking skeleton the engine generates is judged by running its own tests (health check, migrations, one
request end to end, backup and restore), with no model calls; a broken skeleton still fails. No network.
"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))

import build_loop
import scaffold

SCHEMA = "```sql\nCREATE TABLE leagues (id INTEGER PRIMARY KEY, name TEXT NOT NULL);\n```\n"


class SkeletonJudgeTest(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.repo, True)
        scaffold.write_python_scaffold(self.repo, "Cricket", SCHEMA)
        loop = build_loop.BuildLoop.__new__(build_loop.BuildLoop)
        loop.repo, loop.log_root = self.repo, os.path.join(self.repo, ".logs")
        loop.state = {"stories": {"ST-001": {"engine_base": True}}}
        self.recorded = []
        loop.record_test_run = lambda *a, **k: None
        loop.record_review = lambda *a, **k: self.recorded.append(a)
        loop.emit = lambda *a, **k: None
        loop._history = lambda *a, **k: None
        self.loop = loop

    def test_a_working_skeleton_passes_without_the_model(self):
        with mock.patch.object(build_loop.BuildLoop, "runner", side_effect=AssertionError("no model calls")):
            res = self.loop.judge_story({"id": "ST-001", "points": 3}, "", {"passed": True})
        self.assertTrue(res["pass"], res)
        self.assertEqual(res["verdict"]["total"], res["verdict"]["max"])
        self.assertEqual(len(self.recorded), 1)

    def test_a_broken_skeleton_fails_with_a_fix(self):
        with open(os.path.join(self.repo, "src", "server.py"), "a") as f:
            f.write("\nraise RuntimeError('broken')\n")
        res = self.loop.judge_story({"id": "ST-001", "points": 3}, "", {"passed": True})
        self.assertFalse(res["pass"])
        self.assertIn("health_check", res["verdict"]["must_pass_failed"])
        self.assertIn("tests/test_skeleton.py", res["feedback"])


if __name__ == "__main__":
    unittest.main()
