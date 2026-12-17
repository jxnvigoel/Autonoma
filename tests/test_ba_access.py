import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from fastapi.testclient import TestClient
import auth
import main

class BAAccessTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "projects"
        self.project = self.root / "sample"
        (self.project / "docs").mkdir(parents=True)
        (self.project / "intake.json").write_text(json.dumps({"project_name": "Sample"}))
        (self.project / "docs" / "requirements.md").write_text("private requirements")
        self.patches = [
            mock.patch.object(auth, "DEFAULT_DB_PATH", str(Path(self.tmp.name) / "office.db")),
            mock.patch.object(auth, "DATA_PROJECTS_DIR", str(self.root)),
            mock.patch.object(main, "DATA_PROJECTS_DIR", str(self.root)),
        ]
        for p in self.patches: p.start()
        self.addCleanup(self.tmp.cleanup)
        for p in self.patches: self.addCleanup(p.stop)
        self.client = TestClient(main.app)

    def signup(self, name):
        return self.client.post("/auth/signup", json={"name": name, "email": name + "@example.com", "password": "pw-123456"}).json()["token"]

    def hdr(self, token):
        return {"Authorization": "Bearer " + token}

    def message(self, headers=None):
        return self.client.post("/ba/message", json={"session_id": "sample", "message": "hello"}, headers=headers or {})

    def test_non_owner_and_anonymous_are_denied_before_reads_or_mutation(self):
        owner = self.signup("owner")
        other = self.signup("other")
        with mock.patch.object(main, "query_llm", return_value="next") as query:
            for headers, code in [({}, 401), (self.hdr(other), 404)]:
                with self.subTest(code=code):
                    self.assertEqual(self.client.get("/ba/requirements/sample", headers=headers).status_code, code)
                    self.assertEqual(self.message(headers).status_code, code)
            query.assert_not_called()
        self.assertFalse((self.project / "qa_log.json").exists())
        self.assertFalse((self.project / "session_state.json").exists())
        self.assertEqual(self.client.get("/ba/requirements/sample", headers=self.hdr(owner)).json()["content"], "private requirements")

    def test_non_owner_message_does_not_query_or_write(self):
        self.signup("owner")
        other = self.signup("other")
        with mock.patch.object(main, "query_llm", return_value="next") as query:
            self.assertEqual(self.message(self.hdr(other)).status_code, 404)
            query.assert_not_called()
        self.assertFalse((self.project / "qa_log.json").exists())

    def test_owner_and_no_account_legacy_can_use_both_routes(self):
        with mock.patch.object(main, "query_llm", return_value="next") as query:
            self.assertEqual(self.client.get("/ba/requirements/sample").status_code, 200)
            self.assertEqual(self.message().status_code, 200)
            owner = self.signup("owner")
            self.assertEqual(self.client.get("/ba/requirements/sample", headers=self.hdr(owner)).status_code, 200)
            self.assertEqual(self.message(self.hdr(owner)).status_code, 200)
            self.assertEqual(query.call_count, 2)

    def test_non_owner_cannot_trigger_lazy_requirements_generation(self):
        self.signup("owner")
        other = self.signup("other")
        (self.project / "docs" / "requirements.md").unlink()
        (self.project / "session_state.json").write_text(json.dumps({"ready_for_requirements": True}))
        with mock.patch.object(main, "generate_requirements_doc", return_value="generated") as generate:
            r = self.client.get("/ba/requirements/sample", headers=self.hdr(other))
            self.assertEqual(r.status_code, 404)
            generate.assert_not_called()

if __name__ == "__main__":
    unittest.main()
