"""Offline local-process and endpoint checks for preview coordination."""
import os
import shlex
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import devops
import main
from fastapi import HTTPException

class PreviewCoordinationLiveTest(unittest.TestCase):
    @unittest.skipUnless(hasattr(os, "killpg"), "requires POSIX process groups")
    def test_live_preview_survives_external_stop_and_restart_during_lease(self):
        with tempfile.TemporaryDirectory() as root:
            script = Path(root) / "server.py"
            script.write_text("import os\nfrom http.server import HTTPServer, SimpleHTTPRequestHandler\nHTTPServer(('127.0.0.1', int(os.environ['PORT'])), SimpleHTTPRequestHandler).serve_forever()\n")
            command = f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}"
            allow = {"approved": True, "commands": {"preview": command}, "network_allowed": False}
            ready = threading.Event()
            release = threading.Event()
            result = {}
            errors = []
            def measure():
                try:
                    with devops.performance_preview_lease("s", root):
                        result.update(devops.start_preview("s", cwd=root, projects_dir=root))
                        ready.set()
                        if not release.wait(5):
                            raise RuntimeError("test timed out")
                except BaseException as exc:
                    errors.append(exc)
                    ready.set()
            with patch.object(devops, "get_allowlist", return_value=allow):
                worker = threading.Thread(target=measure)
                worker.start()
                try:
                    self.assertTrue(ready.wait(4))
                    self.assertEqual(errors, [])
                    self.assertTrue(result.get("ok"), result)
                    pid = result["pid"]
                    self.assertIn("performance", devops.stop_preview("s", root)["stop_error"].lower())
                    restarted = devops.start_preview("s", cwd=root, projects_dir=root)
                    self.assertIn("performance", restarted["error"].lower())
                    state = devops.get_preview_state("s", root)
                    self.assertEqual(state["pid"], pid)
                    self.assertTrue(state["running"])
                    with urlopen(result["url"], timeout=2) as response:
                        self.assertEqual(response.status, 200)
                finally:
                    release.set()
                    worker.join(6)
                    devops.stop_preview("s", root)
                self.assertFalse(worker.is_alive())
                self.assertEqual(errors, [])
                self.assertFalse(devops.get_preview_state("s", root)["running"])

    @unittest.skipUnless(hasattr(os, "killpg"), "requires POSIX process groups")
    def test_running_user_preview_is_not_replaced_by_perf_start(self):
        with tempfile.TemporaryDirectory() as root:
            script = Path(root) / "server.py"
            script.write_text("import os\nfrom http.server import HTTPServer, SimpleHTTPRequestHandler\nHTTPServer(('127.0.0.1', int(os.environ['PORT'])), SimpleHTTPRequestHandler).serve_forever()\n")
            command = f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}"
            allow = {"approved": True, "commands": {"preview": command}, "network_allowed": False}
            with patch.object(devops, "get_allowlist", return_value=allow):
                try:
                    user = devops.start_preview("s", cwd=root, projects_dir=root)
                    self.assertTrue(user.get("ok"), user)
                    with devops.performance_preview_lease("s", root):
                        perf = devops.start_performance_preview("s", projects_dir=root)
                        self.assertFalse(perf["ok"])
                        self.assertIn("existing preview", perf["error"].lower())
                        self.assertEqual(devops.get_preview_state("s", root)["pid"], user["pid"])
                        with urlopen(user["url"], timeout=2) as response:
                            self.assertEqual(response.status, 200)
                finally:
                    devops.stop_preview("s", root)

    def test_stop_endpoint_surfaces_refusal_and_returns_state_on_success(self):
        with patch.object(main, "_require_project"), patch.object(main.office_devops, "stop_preview", return_value={"stop_error": "busy"}), patch.object(main.office_devops, "get_preview_state") as get:
            with self.assertRaises(HTTPException) as caught:
                main.stop_preview_endpoint("s")
            self.assertEqual(caught.exception.status_code, 409)
            self.assertEqual(caught.exception.detail, "busy")
            get.assert_not_called()
        with patch.object(main, "_require_project"), patch.object(main.office_devops, "stop_preview", return_value={}), patch.object(main.office_devops, "get_preview_state", return_value={"running": False}):
            self.assertEqual(main.stop_preview_endpoint("s"), {"running": False})

if __name__ == "__main__":
    unittest.main()
