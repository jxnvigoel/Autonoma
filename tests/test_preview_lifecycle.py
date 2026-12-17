import unittest
from unittest.mock import patch
from engine import devops

class PreviewLifecycleTest(unittest.TestCase):
    def test_stopped_record_never_signals_stale_pid(self):
        state = {"pid": 424242, "running": False}
        with patch.object(devops, "_load", return_value=state), \
             patch.object(devops, "_save") as save, \
             patch.object(devops.os, "kill") as kill, \
             patch.object(devops.os, "killpg", create=True) as killpg:
            devops.stop_preview("s", "/tmp")
        kill.assert_not_called()
        killpg.assert_not_called()
        self.assertIsNone(save.call_args.args[-1]["pid"])

    def test_unowned_running_record_is_not_signalled_or_replaced(self):
        state = {"pid": 424242, "running": True}
        with patch.object(devops, "_load", return_value=state), \
             patch.object(devops, "_save") as save, \
             patch.object(devops, "get_allowlist") as allow, \
             patch.object(devops.os, "kill") as kill, \
             patch.object(devops.os, "killpg", create=True) as killpg:
            result = devops.start_preview("s", projects_dir="/tmp")
        kill.assert_called_once_with(424242, 0)
        killpg.assert_not_called()
        allow.assert_not_called()
        self.assertFalse(result["ok"])
        self.assertIn("cannot verify", result["error"].lower())
        saved = save.call_args.args[-1]
        self.assertTrue(saved["running"])
        self.assertEqual(saved["pid"], 424242)
        self.assertIn("stop_error", saved)

import threading

class PreviewLockTest(unittest.TestCase):
    def test_serializes_same_session_but_not_other_session(self):
        for second_id, should_run in (("same", False), ("other", True)):
            with self.subTest(second_id=second_id):
                entered, release, done = threading.Event(), threading.Event(), threading.Event()
                @devops._preview_serialized
                def slow(session_id, projects_dir=None):
                    entered.set()
                    release.wait(3)
                @devops._preview_serialized
                def fast(session_id, cwd=None, projects_dir=None):
                    done.set()
                first = threading.Thread(target=slow, args=("same", "/tmp"))
                second = threading.Thread(target=fast, args=(second_id, None, "/tmp"))
                try:
                    first.start()
                    self.assertTrue(entered.wait(1))
                    second.start()
                    self.assertEqual(done.wait(0.3), should_run)
                finally:
                    release.set()
                    first.join(3)
                    if second.ident is not None:
                        second.join(3)
                self.assertTrue(done.is_set())
