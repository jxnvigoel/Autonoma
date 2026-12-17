import json
import tempfile
import unittest
from unittest import mock

from engine import agent_runtime, build_loop, sandbox

class TaskFitIntegrationTest(unittest.TestCase):
    def test_real_developer_task_reaches_render_with_feedback_and_guidance(self):
        with tempfile.TemporaryDirectory() as root:
            loop = build_loop.BuildLoop("offline", projects_dir=root, parallelism=1)
            loop.repo = root
            loop.allow = {"commands": {}}
            loop.state = {"stories": {"S1": {"skills": {"guide": "Use the existing route module."}}}}
            story = {"id": "S1", "title": "Widget", "refs": {"ac": ["AC-001", "x" * 8000]}}
            task = loop.dev_task_text(story, "story-branch", "fix", "Fix the failing AC-001 assertion.")
            box = sandbox.Sandbox(root, "backend", {}, log_dir=root)
            runner = agent_runtime.AgentRunner("offline", "dev", "backend", box, max_rounds=1)
            reply = {"text": json.dumps({"final": {"status": "blocked", "handoff_notes": "test"}}), "usage": {}}
            budgets = {level[1]: 4500 for level in agent_runtime._FIT_LEVELS}
            with mock.patch.object(agent_runtime, "TASK_BUDGET", budgets), \
                 mock.patch.object(agent_runtime.default_llm_client, "request_token_limit", return_value=None), \
                 mock.patch.object(agent_runtime.default_llm_client, "query", return_value=reply) as query, \
                 mock.patch.object(runner, "_branch_files", return_value=""):
                runner.run(task, "", "offline-task")
            prompt = query.call_args.kwargs["prompt"]
            self.assertIn("AC-001", prompt)
            self.assertIn("[task truncated]", prompt)
            self.assertIn("Use the existing route module.", prompt)
            self.assertIn("Fix the failing AC-001 assertion.", prompt)

if __name__ == "__main__":
    unittest.main()
