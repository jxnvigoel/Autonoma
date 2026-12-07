"""
A build that was running when the engine stopped resumes when the engine starts, with no app window open; stale,
paused and finished builds do not. No network, no model calls.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))

import main


class BuildAutoResumeTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def _project(self, sid, status, hours_ago):
        os.makedirs(os.path.join(self.root, sid))
        at = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()
        with open(os.path.join(self.root, sid, "build_state.json"), "w") as f:
            json.dump({"status": status, "updated_at": at, "stories": {}}, f)

    def test_only_recent_running_builds_resume(self):
        self._project("p-running", "running", 30)
        self._project("p-stale", "running", 200)
        self._project("p-done", "done", 1)
        os.makedirs(os.path.join(self.root, "p-no-build"))
        with mock.patch.object(main, "DATA_PROJECTS_DIR", self.root), \
                mock.patch.object(main, "start_build_stage_endpoint") as start:
            self.assertEqual(main.resume_interrupted_builds(), ["p-running:build"])
        start.assert_called_once_with("p-running")

    def test_a_build_that_fails_a_gate_stays_paused(self):
        self._project("p1", "running", 1)
        with mock.patch.object(main, "DATA_PROJECTS_DIR", self.root), \
                mock.patch.object(main, "start_build_stage_endpoint", side_effect=RuntimeError("gate")):
            self.assertEqual(main.resume_interrupted_builds(), [])

    def test_it_can_be_turned_off(self):
        self._project("p1", "running", 1)
        router = dict(main.default_llm_client.router, auto_resume={"enabled": True, "builds": False})
        with mock.patch.object(main, "DATA_PROJECTS_DIR", self.root), \
                mock.patch.object(type(main.default_llm_client), "router", new_callable=mock.PropertyMock,
                                  return_value=router), \
                mock.patch.object(main, "start_build_stage_endpoint") as start:
            self.assertEqual(main.resume_interrupted_builds(), [])
        start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
