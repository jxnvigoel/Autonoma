import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi import HTTPException
from engine import budget

class Gate2ProvenanceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.projects = self.root / "projects"
        self.session = "provenance-test"
        self.docs = self.projects / self.session / "docs"
        self.docs.mkdir(parents=True)
        self.plan = self.docs / "team-plan.json"
        self.estimate = self.docs / "estimate.json"
        self.plan.write_text('{"slots": []}')
        self.estimate.write_text('{"total_estimated_tokens": 1000}')
        self.state = self.projects / self.session / "gate2_state.json"
        self.db = str(self.root / "office.db")
        self.patch = patch.object(budget, "DATA_PROJECTS_DIR", str(self.projects))
        self.patch.start()
        budget.save_gate2_approval_record(self.session, "test", db_path=self.db)

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def approve(self):
        budget.approve_gate2(self.session, client_notes="test", db_path=self.db)

    def assert_blocked(self):
        state = budget.get_gate2_state(self.session, db_path=self.db)
        self.assertFalse(state["approved"])
        self.assertEqual(state["status"], "invalidated")
        self.assertTrue(state.get("invalidated_reason"))
        with self.assertRaises(HTTPException):
            budget.enforce_gate2_server_side(self.session, db_path=self.db)

    def test_unchanged_approval_stays_valid(self):
        self.approve()
        self.assertTrue(budget.get_gate2_state(self.session, db_path=self.db)["approved"])
        budget.enforce_gate2_server_side(self.session, db_path=self.db)

    def test_missing_corrupt_or_legacy_provenance_blocks_until_reapproval(self):
        for mode in ("missing", "corrupt", "legacy"):
            with self.subTest(mode=mode):
                self.approve()
                if mode == "missing":
                    self.state.unlink()
                elif mode == "corrupt":
                    self.state.write_text("{broken")
                else:
                    record = json.loads(self.state.read_text())
                    record.pop("approved_plan_sha256", None)
                    record.pop("approved_estimate_sha256", None)
                    self.state.write_text(json.dumps(record))
                self.assert_blocked()
                self.approve()
                self.assertTrue(budget.get_gate2_state(self.session, db_path=self.db)["approved"])

    def test_changed_or_missing_artifacts_invalidate(self):
        for path in (self.plan, self.estimate):
            for mode in ("changed", "missing"):
                with self.subTest(path=path.name, mode=mode):
                    original = path.read_text()
                    self.approve()
                    if mode == "changed":
                        path.write_text(original + " ")
                    else:
                        path.unlink()
                    self.assert_blocked()
                    path.write_text(original)
                    self.approve()
                    self.assertTrue(budget.get_gate2_state(self.session, db_path=self.db)["approved"])

    def test_approval_requires_both_artifacts(self):
        for path in (self.plan, self.estimate):
            with self.subTest(path=path.name):
                original = path.read_text()
                path.unlink()
                with self.assertRaises(HTTPException):
                    self.approve()
                self.assertFalse(budget.get_gate2_state(self.session, db_path=self.db)["approved"])
                path.write_text(original)


    def test_non_object_state_cannot_prove_approval(self):
        for value in ("null", "[]"):
            with self.subTest(value=value):
                self.approve()
                self.state.write_text(value)
                self.assert_blocked()
                self.assertFalse(budget.get_gate2_state(self.session, db_path=self.db)["approved"])

    def test_unreadable_hash_blocks_approval_and_use(self):
        real_hash = budget.get_file_sha256
        def fail_estimate(path):
            if str(path) == str(self.estimate):
                raise PermissionError("synthetic read failure")
            return real_hash(path)
        with patch.object(budget, "get_file_sha256", side_effect=fail_estimate):
            with self.assertRaises(HTTPException):
                self.approve()
        self.approve()
        with patch.object(budget, "get_file_sha256", side_effect=fail_estimate):
            self.assert_blocked()

    def test_restore_old_bytes_does_not_restore_approval(self):
        self.approve()
        original = self.plan.read_text()
        self.plan.write_text(original + " ")
        self.assert_blocked()
        self.plan.write_text(original)
        self.assertFalse(budget.get_gate2_state(self.session, db_path=self.db)["approved"])
        with self.assertRaises(HTTPException):
            budget.enforce_gate2_server_side(self.session, db_path=self.db)
        self.approve()
        self.assertTrue(budget.get_gate2_state(self.session, db_path=self.db)["approved"])

    def test_conflicting_db_and_state_do_not_approve(self):
        self.approve()
        with sqlite3.connect(self.db) as conn:
            conn.execute("UPDATE approvals SET status = 'changes_requested' WHERE id = ?", (f"approval_gate2_{self.session}",))
        state = budget.get_gate2_state(self.session, db_path=self.db)
        self.assertFalse(state["approved"])
        self.assertEqual(state["status"], "changes_requested")
        with self.assertRaises(HTTPException):
            budget.enforce_gate2_server_side(self.session, db_path=self.db)
        self.approve()
        record = json.loads(self.state.read_text())
        record["approved"] = False
        record["status"] = "changes_requested"
        self.state.write_text(json.dumps(record))
        self.assertFalse(budget.get_gate2_state(self.session, db_path=self.db)["approved"])
        with self.assertRaises(HTTPException):
            budget.enforce_gate2_server_side(self.session, db_path=self.db)


    def test_missing_or_unreadable_db_cannot_prove_approval(self):
        self.approve()
        with patch.object(budget.sqlite3, "connect", side_effect=sqlite3.OperationalError("synthetic database failure")):
            state = budget.get_gate2_state(self.session, db_path=self.db)
            self.assertFalse(state["approved"])
            with self.assertRaises(HTTPException):
                budget.enforce_gate2_server_side(self.session, db_path=self.db)
        with sqlite3.connect(self.db) as conn:
            conn.execute("DELETE FROM approvals WHERE id = ?", (f"approval_gate2_{self.session}",))
        self.assertFalse(budget.get_gate2_state(self.session, db_path=self.db)["approved"])
        with self.assertRaises(HTTPException):
            budget.enforce_gate2_server_side(self.session, db_path=self.db)
        self.approve()
        self.db_path = Path(self.db)
        self.db_path.unlink()
        self.assertFalse(budget.get_gate2_state(self.session, db_path=self.db)["approved"])


    def test_poll_during_approval_write_does_not_undo_approval(self):
        real_dump = json.dump
        polls = []
        def poll_then_dump(*args, **kwargs):
            polls.append(budget.get_gate2_state(self.session, db_path=self.db))
            return real_dump(*args, **kwargs)
        with patch.object(budget.json, "dump", side_effect=poll_then_dump):
            self.approve()
        self.assertEqual(len(polls), 1)
        self.assertFalse(polls[0]["approved"])
        self.assertTrue(budget.get_gate2_state(self.session, db_path=self.db)["approved"])
        budget.enforce_gate2_server_side(self.session, db_path=self.db)

if __name__ == "__main__":
    unittest.main()
