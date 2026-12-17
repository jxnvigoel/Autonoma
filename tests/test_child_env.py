"""Offline regressions for direct build child environments."""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import build_loop

class ChildEnvironmentTest(unittest.TestCase):
    def test_foreign_rerun_scrubs_secrets_and_uses_temporary_data(self):
        with tempfile.TemporaryDirectory() as root:
            tests = Path(root) / "tests"
            tests.mkdir()
            (tests / "__init__.py").write_text("")
            (tests / "test_foreign.py").write_text(
                "import os, unittest\n"
                "class T(unittest.TestCase):\n"
                "    def test_env(self):\n"
                "        self.assertNotIn('GROQ_API_KEY', os.environ)\n"
                "        self.assertNotIn('APP_DB_PATH', os.environ)\n"
                "        self.assertTrue(os.path.isdir(os.environ['APP_DATA_DIR']))\n"
                "        self.assertEqual(os.environ['HOME'], os.environ['APP_DATA_DIR'])\n"
                "        self.assertIn('127.0.0.1', os.environ['NO_PROXY'])\n"
            )
            loop = build_loop.BuildLoop.__new__(build_loop.BuildLoop)
            loop.allow = {"network_allowed": False}
            loop.story_state = lambda sid: {}
            loop._file_owner = lambda path: "ST-001"
            failing = ["test_env (tests.test_foreign.T.test_env)"]
            with patch.object(build_loop.workspace, "changed_files", return_value=[]), \
                 patch.dict(os.environ, {"GROQ_API_KEY": "fake-sentinel", "APP_DB_PATH": "/fake/db"}):
                found = loop._foreign_flaky_tests("ST-013", root, failing, "tests/test_qa.py")
            self.assertEqual(found, failing)

    def test_perf_child_gets_scrubbed_env_and_loopback_target(self):
        with tempfile.TemporaryDirectory() as root:
            wt = Path(root) / "worktree"
            (wt / "perf").mkdir(parents=True)
            (wt / "perf" / "PT-1.js").write_text("// synthetic test")
            home = str(Path(root) / "sandbox-home")
            loop = build_loop.BuildLoop.__new__(build_loop.BuildLoop)
            loop.repo = root
            loop.projects_dir = root
            loop.session_id = "synthetic"
            loop.log_root = root
            loop._merge_lock = threading.Lock()
            loop.agent_for = lambda *args: {"agent_id": "perf-1"}
            loop.next_id = lambda prefix: "PT-1"
            loop.sandbox_for = lambda *args: SimpleNamespace(home_dir=home, network_allowed=False)
            loop.story_context = lambda *args: ""
            loop.runner = lambda *args: SimpleNamespace(run=lambda *a, **k: SimpleNamespace(error="", status="done"))
            loop.emit = lambda *args, **kwargs: None
            loop._load_json = lambda *args: {}
            result = SimpleNamespace(returncode=0, stdout="", stderr="")
            with patch.dict(os.environ, {"GROQ_API_KEY": "fake-sentinel", "APP_DB_PATH": "/fake/db"}), \
                 patch.object(build_loop.shutil, "which", return_value="/fake/k6"), \
                 patch.object(build_loop.devops, "start_preview", return_value={"ok": True, "url": "http://127.0.0.1:1234"}), \
                 patch.object(build_loop.workspace, "create_worktree", return_value=str(wt)), \
                 patch.object(build_loop.workspace, "commit_all"), \
                 patch.object(build_loop.workspace, "merge_branch", return_value=(True, "")), \
                 patch.object(build_loop.workspace, "remove_worktree") as remove, \
                 patch.object(build_loop.subprocess, "run", return_value=result) as run:
                outcome = loop.perf_check({"id": "ST-1", "needs_perf": True})
            self.assertEqual(outcome["status"], "passed")
            self.assertEqual(outcome["execution_status"], "passed")
            self.assertEqual(outcome["evidence_status"], "landed")
            remove.assert_called_once_with(root, str(wt))
            run.assert_called_once()
            args, kwargs = run.call_args
            env = kwargs["env"]
            self.assertNotIn("GROQ_API_KEY", env)
            self.assertNotIn("APP_DB_PATH", env)
            self.assertEqual(env["HOME"], home)
            self.assertTrue(os.path.isdir(home))
            self.assertIn("127.0.0.1", env["NO_PROXY"])
            self.assertIn("BASE=http://127.0.0.1:1234", args[0])
    def test_perf_merge_failure_is_not_reported_as_passed(self):
        with tempfile.TemporaryDirectory() as root:
            wt = Path(root) / "worktree"
            (wt / "perf").mkdir(parents=True)
            (wt / "perf" / "PT-1.js").write_text("// synthetic test")
            loop = build_loop.BuildLoop.__new__(build_loop.BuildLoop)
            loop.repo = loop.projects_dir = loop.log_root = root
            loop.session_id = "synthetic"
            loop._merge_lock = threading.Lock()
            loop.agent_for = lambda *args: {"agent_id": "perf-1"}
            loop.next_id = lambda prefix: "PT-1"
            loop.sandbox_for = lambda *args: SimpleNamespace(home_dir=str(Path(root) / "home"), network_allowed=False)
            loop.story_context = lambda *args: ""
            loop.runner = lambda *args: SimpleNamespace(run=lambda *a, **k: SimpleNamespace(error="", status="done"))
            loop.emit = lambda *args, **kwargs: None
            loop._load_json = lambda *args: {}
            result = SimpleNamespace(returncode=0, stdout="", stderr="")
            with patch.object(build_loop.shutil, "which", return_value="/fake/k6"), \
                 patch.object(build_loop.devops, "start_preview", return_value={"ok": True, "url": "http://127.0.0.1:1234"}), \
                 patch.object(build_loop.workspace, "create_worktree", return_value=str(wt)), \
                 patch.object(build_loop.workspace, "commit_all"), \
                 patch.object(build_loop.workspace, "merge_branch", return_value=(False, "conflict")), \
                 patch.object(build_loop.workspace, "remove_worktree") as remove, \
                 patch.object(build_loop.subprocess, "run", return_value=result):
                outcome = loop.perf_check({"id": "ST-1", "needs_perf": True})
            self.assertEqual(outcome["execution_status"], "passed")
            self.assertEqual(outcome["status"], "failed")
            self.assertEqual(outcome["evidence_status"], "merge_failed")
            self.assertIn("conflict", outcome["reason"])
            self.assertEqual(outcome["worktree"], str(wt))
            remove.assert_not_called()
    def test_perf_escalation_distinguishes_evidence_and_execution(self):
        self.assertEqual(build_loop.perf_failure_reason({"evidence_status": "merge_failed", "execution_status": "passed"}), "performance evidence merge failed")
        self.assertEqual(build_loop.perf_failure_reason({"evidence_status": "merge_failed", "execution_status": "failed"}), "performance run and evidence merge failed")
        self.assertEqual(build_loop.perf_failure_reason({"status": "failed"}), "performance SLOs not met")
