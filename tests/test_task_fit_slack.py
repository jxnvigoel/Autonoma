import unittest
from engine.task_fit import developer_task, fit_task

class TaskFitSlackTest(unittest.TestCase):
    def test_short_head_uses_spare_space_for_single_feedback(self):
        head = "Story AC-1\n"
        result = fit_task(developer_task(head, feedback="f" * 3000), 1024)
        self.assertTrue(result.startswith(head))
        self.assertEqual(len(result), 1024)
        self.assertGreater(result.count("f"), 700)
        self.assertIn("[feedback truncated]", result)

    def test_short_head_uses_spare_space_for_single_guide(self):
        head = "Story AC-1\n"
        result = fit_task(developer_task(head, guide="g" * 3000), 1024)
        self.assertTrue(result.startswith(head))
        self.assertEqual(len(result), 1024)
        self.assertGreater(result.count("g"), 700)
        self.assertIn("[skill guidance truncated]", result)

    def test_short_head_keeps_both_sections_and_spends_slack(self):
        head = "Story AC-1\n"
        result = fit_task(developer_task(head, "g" * 3000, "f" * 3000), 1024)
        self.assertTrue(result.startswith(head))
        self.assertEqual(len(result), 1024)
        self.assertGreater(result.count("g"), 50)
        self.assertGreater(result.count("f"), 500)
        self.assertIn("[skill guidance truncated]", result)
        self.assertIn("[feedback truncated]", result)
