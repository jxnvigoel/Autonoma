"""Fit developer tasks without concealing omitted guidance or feedback."""

FEEDBACK_HEADER = "\n# FEEDBACK TO ADDRESS (from CI / Tech Lead / QA / Judge)\n"
GUIDE_HEADER = "\n# SKILL LIBRARY\n"
DEFAULT_NOTE = "\n...(shortened to fit the model's request limit; read the files with read_file)"

class DeveloperTask(str):
    """A string with explicit source sections for prompt fitting."""
    pass

def developer_task(head: str, guide: str = "", feedback: str = "") -> DeveloperTask:
    """Keep the rendered text identical while retaining section boundaries."""
    text = head
    if guide:
        text += "\n" + GUIDE_HEADER + guide
    if feedback:
        text += "\n" + FEEDBACK_HEADER + feedback
    task = DeveloperTask(text)
    task.task_fit_sections = (head, guide or None, feedback or None)
    return task

def _clip(value: str, limit: int, label: str) -> str:
    """Fit a section and make any omission visible."""
    limit = max(0, limit)
    if len(value) <= limit:
        return value
    note = f"\n[{label} truncated]"
    if len(note) >= limit:
        return note[:limit]
    return value[:limit - len(note)] + note

def fit_task(task: str, cap: int) -> str:
    """Preserve a bounded story head and late guidance/feedback when long."""
    if len(task) <= cap:
        return task
    sections = getattr(task, "task_fit_sections", None)
    if not sections or (sections[1] is None and sections[2] is None):
        return task[:cap] + DEFAULT_NOTE
    if cap < 512:
        return _clip(task, cap, "task including guidance/feedback")
    base, guide, feedback = sections
    guide_header = "\n" + GUIDE_HEADER if guide is not None else ""
    feedback_header = "\n" + FEEDBACK_HEADER if feedback is not None else ""
    guide_size = len(guide_header) + len(guide or "")
    feedback_size = len(feedback_header) + len(feedback or "")
    guide_budget = min(guide_size, cap // 6)
    feedback_budget = min(feedback_size, cap // 3)
    # Give any unused head budget to feedback first, then guidance.
    slack = max(0, cap - len(base) - guide_budget - feedback_budget)
    extra = min(slack, feedback_size - feedback_budget)
    feedback_budget += extra
    slack -= extra
    guide_budget += min(slack, guide_size - guide_budget)
    tail = ""
    if guide is not None:
        tail += guide_header + _clip(guide, guide_budget - len(guide_header), "skill guidance")
    if feedback is not None:
        tail += feedback_header + _clip(feedback, feedback_budget - len(feedback_header), "feedback")
    return _clip(base, cap - len(tail), "task") + tail
