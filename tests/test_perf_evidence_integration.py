"""Offline disposable-Git test of performance evidence recovery."""
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import build_loop

class PerfEvidenceIntegrationTest(unittest.TestCase):
    def test_conflict_retains_evidence_and_resolved_retry_lands_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            def git(where, *args, check=True):
                return subprocess.run(["git", "-C", str(where), *args], check=check, capture_output=True, text=True)
            git(repo, "init", "-q", "-b", "main")
            git(repo, "config", "user.name", "Test")
            git(repo, "config", "user.email", "test@example.invalid")
            (repo / "perf").mkdir()
            (repo / "perf" / "PT-1.js").write_text("// base\n")
            (repo / ".gitignore").write_text(".virtualoffice/\n")
            git(repo, "add", ".gitignore", "perf/PT-1.js")
            git(repo, "commit", "-qm", "base")
            bindir = root / "bin"
            bindir.mkdir()
            fake_k6 = bindir / "k6"
            fake_k6.write_text("#!/bin/sh\nexit 0\n")
            fake_k6.chmod(0o755)
            loop = build_loop.BuildLoop.__new__(build_loop.BuildLoop)
            loop.repo = str(repo)
            loop.projects_dir = loop.log_root = str(root)
            loop.session_id = "synthetic"
            loop._merge_lock = threading.Lock()
            loop.agent_for = lambda *args: {"agent_id": "perf-1"}
            ids = iter(["PT-1", "PT-2"])
            loop.next_id = lambda prefix: next(ids)
            loop.sandbox_for = lambda wt, *args: SimpleNamespace(root=Path(wt), home_dir=str(root / "home"), network_allowed=False)
            loop.story_context = lambda *args: ""
            loop.emit = lambda *args, **kwargs: None
            loop._load_json = lambda *args: {}
            calls = []
            def runner(sid, agent, role, box, branch):
                def run(task, *args, **kwargs):
                    calls.append(box.root)
                    if len(calls) == 1:
                        (box.root / "perf" / "PT-1.js").write_text("// branch script\n")
                        (repo / "perf" / "PT-1.js").write_text("// concurrent main change\n")
                        git(repo, "add", "perf/PT-1.js")
                        git(repo, "commit", "-qm", "concurrent change")
                    else:
                        (box.root / "perf" / "PT-2.js").write_text("// retry script\n")
                    return SimpleNamespace(error="", status="done")
                return SimpleNamespace(run=run)
            loop.runner = runner
            story = {"id": "ST-1", "needs_perf": True}
            with patch.dict(os.environ, {"PATH": str(bindir) + os.pathsep + os.environ.get("PATH", "")}), \
                 patch.object(build_loop.devops, "start_preview", return_value={"ok": True, "url": "http://127.0.0.1:1234"}):
                first = loop.perf_check(story)
                self.assertEqual(first["status"], "failed")
                self.assertEqual(first["execution_status"], "passed")
                self.assertEqual(first["evidence_status"], "merge_failed")
                wt = Path(first["worktree"])
                self.assertTrue(wt.is_dir())
                self.assertEqual((wt / "perf" / "PT-1.js").read_text(), "// branch script\n")
                self.assertEqual((repo / "perf" / "PT-1.js").read_text(), "// concurrent main change\n")
                self.assertEqual(git(repo, "status", "--porcelain").stdout, "")
                conflict = git(wt, "merge", "main", check=False)
                self.assertNotEqual(conflict.returncode, 0)
                (wt / "perf" / "PT-1.js").write_text("// branch script\n")
                git(wt, "add", "perf/PT-1.js")
                git(wt, "commit", "-qm", "resolve conflict")
                second = loop.perf_check(story)
                self.assertEqual(second["status"], "passed")
                self.assertEqual(second["evidence_status"], "landed")
                self.assertEqual(calls[0], calls[1])
                self.assertFalse(wt.exists())
                self.assertEqual((repo / "perf" / "PT-1.js").read_text(), "// branch script\n")
                self.assertEqual((repo / "perf" / "PT-2.js").read_text(), "// retry script\n")
                self.assertEqual(git(repo, "status", "--porcelain").stdout, "")

if __name__ == "__main__":
    unittest.main()
