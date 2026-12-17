"""Synthetic ownership tests for agent chat."""
import json
from unittest import mock
from test_ba_access import BAAccessTest as _Base
import llm_client

class AgentChatAccessTest(_Base):
    def setUp(self):
        super().setUp()
        self.thread = self.project / "agent_chats" / "architect.json"
        self.thread.parent.mkdir()
        self.thread.write_text(json.dumps([{"role": "user", "content": "private"}]))

    def get_chat(self, headers=None):
        return self.client.get("/agent/messages/sample/architect", headers=headers or {})

    def send_chat(self, headers=None):
        return self.client.post("/agent/message", json={"session_id": "sample", "agent": "architect", "message": "hello"}, headers=headers or {})

    def test_deny_before_read_query_and_write(self):
        owner = self.signup("owner")
        other = self.signup("other")
        before = self.thread.read_bytes()
        with mock.patch.object(llm_client, "query_llm_with_meta", return_value=("answer", {})) as query:
            for headers, code in [({}, 401), (self.hdr(other), 404)]:
                with self.subTest(code=code):
                    statuses = [self.get_chat(headers).status_code, self.send_chat(headers).status_code]
                    self.assertEqual(statuses, [code, code])
            query.assert_not_called()
            self.assertEqual(self.thread.read_bytes(), before)
            self.assertEqual(self.get_chat(self.hdr(owner)).json()["messages"][0]["content"], "private")
            self.assertEqual(self.send_chat(self.hdr(owner)).status_code, 200)
            self.assertEqual(query.call_count, 1)

    def test_legacy_no_account(self):
        with mock.patch.object(llm_client, "query_llm_with_meta", return_value=("answer", {})):
            self.assertEqual(self.get_chat().status_code, 200)
            self.assertEqual(self.send_chat().status_code, 200)
