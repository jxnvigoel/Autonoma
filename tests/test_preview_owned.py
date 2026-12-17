import os
import shlex
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from engine import devops


@unittest.skipUnless(hasattr(os, "killpg"), "requires POSIX process groups")
class PreviewOwnedTest(unittest.TestCase):
    def test_real_loopback_start_stop_and_repeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp, "server.py")
            script.write_text("import os\nfrom http.server import HTTPServer, SimpleHTTPRequestHandler\nHTTPServer(('127.0.0.1', int(os.environ['PORT'])), SimpleHTTPRequestHandler).serve_forever()\n")
            command = f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}"
            allow = {"approved": True, "commands": {"preview": command}, "network_allowed": False}
            key = devops._preview_key("s", tmp)
            try:
                with patch.object(devops, "get_allowlist", return_value=allow):
                    result = devops.start_preview("s", cwd=tmp, projects_dir=tmp)
                self.assertTrue(result["ok"], result)
                proc = devops._PREVIEW_OWNED[key]
                self.assertEqual(os.getpgid(proc.pid), proc.pid)
                state = devops.stop_preview("s", tmp)
                self.assertFalse(state["running"], state)
                self.assertIsNone(state["pid"])
                self.assertIsNotNone(proc.poll())
                self.assertNotIn(key, devops._PREVIEW_OWNED)
                again = devops.stop_preview("s", tmp)
                self.assertFalse(again["running"])
            finally:
                proc = devops._PREVIEW_OWNED.pop(key, None)
                if proc is not None and proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=3)

    def test_missing_unowned_pid_is_cleared_without_signal(self):
        state = {"pid": 424242, "running": True, "own_session": True}
        with patch.object(devops, "_load", return_value=state), patch.object(devops, "_save") as save, \
             patch.object(devops.os, "kill", side_effect=ProcessLookupError) as kill, \
             patch.object(devops.os, "killpg", side_effect=ProcessLookupError) as killpg:
            result = devops.stop_preview("missing", "/tmp")
        kill.assert_called_once_with(424242, 0)
        killpg.assert_called_once_with(424242, 0)
        self.assertFalse(result["running"])
        self.assertIsNone(result["pid"])
        save.assert_called_once()

    def test_invalid_pid_is_never_probed(self):
        for pid in (0, -1, None, "no"):
            with self.subTest(pid=pid), patch.object(devops, "_load", return_value={"pid": pid, "running": True}), \
                 patch.object(devops, "_save"), patch.object(devops.os, "kill") as kill, \
                 patch.object(devops.os, "killpg") as killpg:
                result = devops.stop_preview("invalid", "/tmp")
                self.assertIn("invalid", result["stop_error"])
                kill.assert_not_called()
                killpg.assert_not_called()

    def test_exited_owned_leader_with_possible_group_is_not_signaled(self):
        proc = Mock(pid=12345)
        proc.poll.return_value = 0
        with patch.object(devops.os, "killpg") as killpg:
            error = devops._stop_owned_preview(proc)
        self.assertIn("cannot safely signal", error)
        killpg.assert_called_once_with(12345, 0)



class PreviewFailureTest(unittest.TestCase):
    def test_corrupt_or_nonobject_state_blocks_replacement_and_preserves_bytes(self):
        for contents in ("{", "[]", "{}"):
            with self.subTest(contents=contents), tempfile.TemporaryDirectory() as tmp:
                path = Path(devops._preview_state_path("s", tmp))
                path.parent.mkdir(parents=True)
                path.write_text(contents)
                with patch.object(devops, "get_allowlist") as allow, \
                     patch.object(devops.os, "kill") as kill, patch.object(devops.os, "killpg") as killpg:
                    result = devops.start_preview("s", cwd=tmp, projects_dir=tmp)
                self.assertFalse(result["ok"])
                self.assertIn("state", result["error"].lower())
                self.assertEqual(path.read_text(), contents)
                allow.assert_not_called()
                kill.assert_not_called()
                killpg.assert_not_called()

    @unittest.skipUnless(hasattr(os, "killpg"), "requires POSIX process groups")
    def test_post_launch_exception_cleans_owned_child(self):
        for fail_at in ("health", "save"):
            with self.subTest(fail_at=fail_at), tempfile.TemporaryDirectory() as tmp:
                command = f"{shlex.quote(sys.executable)} -c {shlex.quote('import time; time.sleep(60)')}"
                allow = {"approved": True, "commands": {"preview": command}, "network_allowed": False}
                key = devops._preview_key("s", tmp)
                seen = []
                original = devops.subprocess.Popen
                def launch(*args, **kwargs):
                    proc = original(*args, **kwargs)
                    seen.append(proc)
                    return proc
                health = RuntimeError("health failed") if fail_at == "health" else {"ok": True}
                save = OSError("save failed") if fail_at == "save" else None
                try:
                    with patch.object(devops, "get_allowlist", return_value=allow), \
                         patch.object(devops.subprocess, "Popen", side_effect=launch), \
                         patch.object(devops, "health_check", side_effect=health if fail_at == "health" else None, return_value=health), \
                         patch.object(devops, "_save", side_effect=save):
                        with self.assertRaises((RuntimeError, OSError)):
                            devops.start_preview("s", cwd=tmp, projects_dir=tmp)
                    self.assertEqual(len(seen), 1)
                    self.assertIsNotNone(seen[0].poll())
                    self.assertNotIn(key, devops._PREVIEW_OWNED)
                finally:
                    devops._PREVIEW_OWNED.pop(key, None)
                    for proc in seen:
                        if proc.poll() is None:
                            os.killpg(proc.pid, signal.SIGKILL)
                            proc.wait(timeout=3)


class PreviewReadTest(unittest.TestCase):
    def test_corrupt_state_is_reported_without_overwriting(self):
        for contents in ("{", "[]", "{}"):
            with self.subTest(contents=contents), tempfile.TemporaryDirectory() as tmp:
                path = Path(devops._preview_state_path("s", tmp))
                path.parent.mkdir(parents=True)
                path.write_text(contents)
                result = devops.get_preview_state("s", tmp)
                self.assertIsNone(result["running"])
                self.assertIn("state", result["stop_error"].lower())
                self.assertEqual(path.read_text(), contents)

if __name__ == "__main__":
    unittest.main()
