"""Offline coordination tests; no k6 or preview processes."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import build_loop
import devops

class PerfPreviewCoordinationTest(unittest.TestCase):
    def test_perf_checks_serialize_and_external_preview_changes_are_refused(self):
        with tempfile.TemporaryDirectory() as root:
            loop = object.__new__(build_loop.BuildLoop)
            loop.session_id = "session"
            loop.projects_dir = root
            first = threading.Event()
            second = threading.Event()
            release = threading.Event()
            errors = []
            def body(story):
                if story["id"] == "first":
                    first.set()
                    if not release.wait(3):
                        raise RuntimeError("test timed out")
                else:
                    second.set()
                return {"status": "passed"}
            def run(story):
                try:
                    loop.perf_check({"id": story, "needs_perf": True})
                except BaseException as exc:
                    errors.append(exc)
            with patch.object(loop, "_perf_check_locked", side_effect=body, create=True):
                a = threading.Thread(target=run, args=("first",))
                b = threading.Thread(target=run, args=("second",))
                a.start()
                try:
                    self.assertTrue(first.wait(2))
                    b.start()
                    self.assertFalse(second.wait(.2))
                    stopped = devops.stop_preview("session", root)
                    started = devops.start_preview("session", projects_dir=root)
                    self.assertIn("performance", stopped.get("stop_error", "").lower())
                    self.assertIn("performance", started.get("error", "").lower())
                    self.assertNotIn("stop_error", devops.stop_preview("other", root))
                finally:
                    release.set()
                    a.join(4)
                    if b.ident is not None:
                        b.join(4)
            self.assertFalse(a.is_alive())
            self.assertFalse(b.is_alive())
            self.assertTrue(second.is_set())
            self.assertEqual(errors, [])
            self.assertNotIn("stop_error", devops.stop_preview("session", root))

    def test_perf_check_reports_preserved_user_preview_as_not_run(self):
        with tempfile.TemporaryDirectory() as root:
            loop = object.__new__(build_loop.BuildLoop)
            loop.session_id = "session"
            loop.projects_dir = root
            emitted = []
            loop.emit = lambda *args, **kwargs: emitted.append((args, kwargs))
            with patch.object(build_loop.shutil, "which", return_value="/fake/k6"), patch.object(devops, "get_preview_state", return_value={"running": True, "label": "preview"}), patch.object(devops, "start_preview") as start, patch.object(build_loop.workspace, "create_worktree") as create:
                result = loop.perf_check({"id": "ST-1", "needs_perf": True})
            self.assertEqual(result["status"], "not_run")
            self.assertIn("existing preview", result["reason"].lower())
            start.assert_not_called()
            create.assert_not_called()
            self.assertTrue(emitted)

    def test_exception_releases_lease(self):
        with tempfile.TemporaryDirectory() as root:
            loop = object.__new__(build_loop.BuildLoop)
            loop.session_id = "session"
            loop.projects_dir = root
            with patch.object(loop, "_perf_check_locked", side_effect=RuntimeError("failed"), create=True):
                with self.assertRaisesRegex(RuntimeError, "failed"):
                    loop.perf_check({"id": "x", "needs_perf": True})
            self.assertNotIn("stop_error", devops.stop_preview("session", root))

if __name__ == "__main__":
    unittest.main()
