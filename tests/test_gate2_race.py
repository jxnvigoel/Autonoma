import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from engine import budget

class Gate2RaceTest(unittest.TestCase):
    def test_poll_during_approval_does_not_invalidate_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            projects = root / "projects"
            session = "race"
            docs = projects / session / "docs"
            docs.mkdir(parents=True)
            (docs / "team-plan.json").write_text('{"slots": []}')
            (docs / "estimate.json").write_text('{"total_estimated_tokens": 1000}')
            db = str(root / "office.db")
            with patch.object(budget, "DATA_PROJECTS_DIR", str(projects)):
                budget.save_gate2_approval_record(session, "test", db_path=db)
                entered, release = threading.Event(), threading.Event()
                states, errors = [], []
                real_dump = budget.json.dump
                def delayed_dump(obj, fp, *args, **kwargs):
                    if isinstance(obj, dict) and obj.get("approved") is True:
                        entered.set()
                        if not release.wait(3):
                            raise TimeoutError("approval stalled")
                    return real_dump(obj, fp, *args, **kwargs)
                def writer():
                    try:
                        budget.approve_gate2(session, client_notes="test", db_path=db)
                    except Exception as exc:
                        errors.append(exc)
                def reader():
                    try:
                        states.append(budget.get_gate2_state(session, db_path=db))
                    except Exception as exc:
                        errors.append(exc)
                with patch.object(budget.json, "dump", side_effect=delayed_dump):
                    writer_thread = threading.Thread(target=writer)
                    writer_thread.start()
                    try:
                        self.assertTrue(entered.wait(2))
                        reader_thread = threading.Thread(target=reader)
                        reader_thread.start()
                        reader_thread.join(0.3)
                    finally:
                        release.set()
                        writer_thread.join(3)
                    reader_thread.join(3)
                self.assertFalse(writer_thread.is_alive())
                self.assertFalse(reader_thread.is_alive())
                self.assertEqual(errors, [])
                self.assertTrue(states[0]["approved"])
                self.assertTrue(budget.get_gate2_state(session, db_path=db)["approved"])
