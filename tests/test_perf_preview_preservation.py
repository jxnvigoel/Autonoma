"""An existing user preview must not be replaced by a performance check."""
import tempfile
import unittest
from unittest.mock import patch
from engine import devops

class PerfPreviewPreservationTest(unittest.TestCase):
    def test_running_user_preview_is_preserved(self):
        with tempfile.TemporaryDirectory() as root:
            with patch.object(devops, "get_preview_state", return_value={"running": True, "label": "preview"}), patch.object(devops, "start_preview") as start:
                result = devops.start_performance_preview("s", projects_dir=root)
            self.assertFalse(result["ok"])
            self.assertIn("preview", result["error"].lower())
            start.assert_not_called()

    def test_idle_or_previous_perf_preview_can_start(self):
        with tempfile.TemporaryDirectory() as root:
            for state in ({"running": False}, {"running": True, "label": "perf"}):
                with self.subTest(state=state), patch.object(devops, "get_preview_state", return_value=state), patch.object(devops, "start_preview", return_value={"ok": True}) as start:
                    self.assertTrue(devops.start_performance_preview("s", projects_dir=root)["ok"])
                    start.assert_called_once_with("s", projects_dir=root, label="perf")

    def test_unreadable_state_is_not_replaced(self):
        with tempfile.TemporaryDirectory() as root:
            with patch.object(devops, "get_preview_state", return_value={"running": None, "stop_error": "invalid state"}), patch.object(devops, "start_preview") as start:
                result = devops.start_performance_preview("s", projects_dir=root)
            self.assertFalse(result["ok"])
            self.assertIn("invalid state", result["error"])
            start.assert_not_called()

if __name__ == "__main__":
    unittest.main()
