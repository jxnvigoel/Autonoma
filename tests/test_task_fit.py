import unittest

from engine.task_fit import DEFAULT_NOTE, FEEDBACK_HEADER, GUIDE_HEADER, developer_task, fit_task

class TaskFitTest(unittest.TestCase):
    def test_short_task_text_is_unchanged(self):
        task = developer_task("Story AC-1", "Use the existing module.", "Fix the test.")
        expected = "Story AC-1\n" + GUIDE_HEADER + "Use the existing module.\n" + FEEDBACK_HEADER + "Fix the test."
        self.assertEqual(task, expected)
        self.assertEqual(fit_task(task, 4500), expected)

    def test_general_task_keeps_existing_truncation_even_with_headings(self):
        task = "a" * 5000 + GUIDE_HEADER + "quoted"
        self.assertEqual(fit_task(task, 4500), task[:4500] + DEFAULT_NOTE)

    def test_late_guidance_and_feedback_survive(self):
        task = developer_task("Story AC-1\n" + "x" * 6000, "Use the existing module.", "Fix failing AC-1 test.")
        result = fit_task(task, 4500)
        self.assertLessEqual(len(result), 4500)
        self.assertTrue(result.startswith("Story AC-1"))
        self.assertIn("[task truncated]", result)
        self.assertIn(GUIDE_HEADER + "Use the existing module.", result)
        self.assertIn(FEEDBACK_HEADER + "Fix failing AC-1 test.", result)

    def test_oversized_sections_are_explicitly_clipped(self):
        task = developer_task("Head " + "b" * 6000, "g" * 3000, "f" * 5000)
        result = fit_task(task, 4500)
        self.assertLessEqual(len(result), 4500)
        for marker in ("[task truncated]", "[skill guidance truncated]", "[feedback truncated]"):
            self.assertIn(marker, result)

    def test_single_section_and_small_caps(self):
        task = developer_task("Head " + "x" * 2000, feedback="Fix it.")
        self.assertIn(FEEDBACK_HEADER + "Fix it.", fit_task(task, 512))
        for cap in (0, 1, 40, 100, 511):
            self.assertLessEqual(len(fit_task(task, cap)), cap)
        self.assertIn("[task including guidance/feedback truncated]", fit_task(task, 100))

    def test_embedded_headings_do_not_change_section_boundaries(self):
        guide = "Guide text." + FEEDBACK_HEADER + "Quoted heading."
        feedback = "First issue." + FEEDBACK_HEADER + "Second issue."
        task = developer_task("Head " + "x" * 6000, guide, feedback)
        result = fit_task(task, 4500)
        self.assertIn(guide, result)
        self.assertIn(feedback, result)

if __name__ == "__main__":
    unittest.main()
