import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
import budget
import llm_client

class BudgetAccountingFailureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "sample").mkdir()
        self.db = self.root / "ledger.sqlite"
        for module in (budget, llm_client):
            patch = mock.patch.object(module, "DATA_PROJECTS_DIR", str(self.root))
            patch.start()
            self.addCleanup(patch.stop)

    def check(self):
        return budget.check_budget_guard("sample", budget_limit_tokens=1000, db_path=str(self.db))

    def test_corrupt_ledger_is_unknown_and_paused(self):
        self.db.write_bytes(b"not a sqlite database")
        result = self.check()
        self.assertEqual(result["status"], "unavailable")
        self.assertFalse(result["accounting_available"])
        self.assertTrue(result["pause_100"])
        self.assertIsNone(result["spent_tokens"])
        self.assertIn("accounting", result["message"].lower())

    def test_locked_ledger_is_not_zero_spend(self):
        self.db.touch()
        with mock.patch.object(budget.sqlite3, "connect", side_effect=sqlite3.OperationalError("database is locked")):
            result = self.check()
        self.assertEqual(result["status"], "unavailable")
        self.assertTrue(result["pause_100"])

    def test_empty_valid_db_and_real_totals(self):
        with sqlite3.connect(self.db) as conn:
            pass
        result = self.check()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["spent_tokens"], 0)
        with sqlite3.connect(self.db) as conn:
            conn.execute("CREATE TABLE llm_calls (project_id TEXT, input_tokens INTEGER, output_tokens INTEGER, cost_usd REAL)")
            conn.execute("INSERT INTO llm_calls VALUES ('sample', 300, 200, 0.1)")
        result = self.check()
        self.assertTrue(result["accounting_available"])
        self.assertEqual(result["spent_tokens"], 500)

    def test_guard_exception_stops_project_call(self):
        client = object.__new__(llm_client.LLMClient)
        client.budget_guard_enabled = True
        with mock.patch.object(budget, "check_budget_guard", side_effect=RuntimeError("broken")):
            with self.assertRaises(llm_client.BudgetExhaustedError) as raised:
                client._check_budget("sample")
        self.assertIn("accounting", str(raised.exception).lower())
