"""API keys a user brings: tested before saving, stored only in .env, never returned."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))

import api_keys
import main
from test_ba_access import BAAccessTest as _Base

GOOD, BAD = "gsk_good_key_123456", "gsk_bad_key_1234567"


class Reply:
    def __init__(self, code):
        self.status_code = code


class ApiKeysTest(_Base):
    def setUp(self):
        super().setUp()
        self.root = tempfile.mkdtemp()
        self.env_file = os.path.join(self.root, ".env")
        with open(self.env_file, "w") as f:
            f.write("OTHER=keep\n")
        self.calls = []

        def get(url, headers=None, timeout=None):
            self.calls.append((url, headers["Authorization"]))
            if self.code == "offline":
                raise api_keys.requests.ConnectionError("no network")
            return Reply(self.code or (200 if "good" in headers["Authorization"] else 401))

        self.code = None
        for p in (mock.patch.object(main, "PROJECT_ROOT", self.root),
                  mock.patch.dict(os.environ, {}),
                  mock.patch.object(main.default_llm_client, "get_api_key", lambda: os.environ.get("GROQ_API_KEY", "")),
                  mock.patch.object(api_keys.requests, "get", side_effect=get),
                  mock.patch.dict(api_keys._cache, {}, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("GROQ_API_KEY", None)
        os.environ.pop("OPENROUTER_API_KEY", None)
        self.hd = self.hdr(self.signup("owner"))

    def env(self):
        with open(self.env_file) as f:
            return f.read()

    def save(self, key, service="groq"):
        return self.client.post(f"/settings/keys/{service}", json={"key": key}, headers=self.hd)

    def states(self):
        r = self.client.get("/settings/keys", headers=self.hd)
        self.assertEqual(r.status_code, 200, r.text)
        return {k["id"]: k["state"] for k in r.json()["keys"]}

    def test_a_working_key_is_saved_and_never_returned(self):
        self.assertEqual(self.states(), {"groq": "missing", "openrouter": "missing"})
        main.default_llm_client.rates.block("some-model", 500)
        r = self.save(f"  {GOOD}\n")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn(GOOD, r.text)
        self.assertEqual(self.env(), f"OTHER=keep\nGROQ_API_KEY={GOOD}\n")
        self.assertEqual(os.stat(self.env_file).st_mode & 0o777, 0o600)
        self.assertEqual(self.states()["groq"], "ok")
        self.assertLess(main.default_llm_client.rates.wait_needed("some-model", 0, 0), 1)

    def test_a_refused_or_untested_key_does_not_replace_the_saved_one(self):
        self.save(GOOD)
        before = self.env()
        self.assertEqual(self.save(BAD).status_code, 400)
        for code in ("offline", 500, 403):
            self.code = code
            self.assertEqual(self.save("gsk_new_good_key").status_code, 503)
        self.assertEqual(self.env(), before)

    def test_text_that_is_not_a_key_is_never_sent_out(self):
        for text in ("two words", "line\nEVIL=1", "ключ"):
            self.assertEqual(self.save(text).status_code, 400)
        self.assertEqual(self.calls, [])

    def test_an_expired_saved_key_is_reported_and_no_network_is_not_a_rejection(self):
        os.environ["OPENROUTER_API_KEY"] = "sk-or-expired"
        self.assertEqual(self.states()["openrouter"], "rejected")
        os.environ["OPENROUTER_API_KEY"] = "sk-or-another"
        self.code = "offline"
        self.assertEqual(self.states()["openrouter"], "unknown")

    def test_each_key_goes_only_to_its_own_service(self):
        self.save(GOOD)
        self.save("sk-or-good-key", "openrouter")
        for url, sent in self.calls:
            self.assertEqual("groq.com" in url, "gsk_" in sent)

    def test_removing_a_key(self):
        self.save(GOOD)
        self.assertEqual(self.save("").status_code, 200)
        self.assertEqual(self.env(), "OTHER=keep\n")
        self.assertEqual(self.states()["groq"], "missing")

    def test_needs_a_login_and_a_known_service(self):
        self.assertEqual(self.client.get("/settings/keys").status_code, 401)
        self.assertEqual(self.client.post("/settings/keys/groq", json={"key": GOOD}).status_code, 401)
        self.assertEqual(self.save(GOOD, "nope").status_code, 404)


for _name in [n for n in dir(_Base) if n.startswith("test_")]:
    setattr(ApiKeysTest, _name, None)  # the base class's own tests run in test_ba_access
del _Base

if __name__ == "__main__":
    unittest.main()
