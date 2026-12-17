"""Backup hosts: when Groq's quota for a model is used up, the same model is called on another host."""
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))

import llm_client as lc  # noqa: E402

MODEL = "openai/gpt-oss-120b"
ROUTER = {
    "cloud_enabled": True, "tiers": {"high": [{"provider": "groq", "model": MODEL}]}, "roles": {"backend": "high"},
    "allow_tier_downgrade": False, "max_quota_wait_s": 1, "mirrors_enabled": True,
    "mirrors": [
        {"name": "aaa", "label": "AAA", "base_url": "https://aaa.test/v1", "key_env": "AAA_KEY",
         "models": {MODEL: "aaa-120b"}, "plan": "free"},
        {"name": "bbb", "label": "BBB", "base_url": "https://bbb.test/{BBB_ACCOUNT}/v1", "key_env": "BBB_KEY",
         "extra_env": ["BBB_ACCOUNT"], "models": {MODEL: "@bbb/120b"}, "plan": "free"},
        {"name": "ccc", "label": "CCC", "base_url": "https://ccc.test/v1", "key_env": "CCC_KEY",
         "models": {MODEL: "ccc-120b"}, "plan": "trial"},
    ],
}


class Resp:
    def __init__(self, status, text="", data=None):
        self.status_code, self.text, self._data, self.headers = status, text, data, {}

    def json(self):
        return self._data


def ok(text):
    return Resp(200, data={"choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                           "usage": {"prompt_tokens": 10, "completion_tokens": 5}})


class MirrorTest(unittest.TestCase):
    def setUp(self):
        env = {"GROQ_API_KEY": "gsk_test_only_key", "AAA_KEY": "a", "BBB_KEY": "b", "BBB_ACCOUNT": "acct42", "CCC_KEY": "c"}
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()
        mock.patch.object(lc, "load_dotenv", lambda *a, **k: None).start()  # never the real .env
        self.client = lc.LLMClient()
        self.router = mock.patch.object(lc.LLMClient, "router", new_callable=mock.PropertyMock, return_value=ROUTER)
        self.router.start()
        self.calls = []

    def tearDown(self):
        mock.patch.stopall()

    def fake_post(self, url, headers=None, json=None, timeout=None):
        self.calls.append((url, json["model"], headers["Authorization"]))
        if "groq.com" in url:
            return Resp(429, "Rate limit reached on tokens per day (TPD): Limit 200000. Please try again in 30m0s.")
        if "aaa.test" in url:
            return Resp(401, "invalid key")
        if "bbb.test" in url:
            return ok("answer from bbb")
        return ok("answer from ccc")

    def test_mirror_list_needs_every_key_and_fills_the_url(self):
        eps = self.client.mirror_endpoints(MODEL)
        self.assertEqual([e["name"] for e in eps], ["aaa", "bbb", "ccc"])
        self.assertEqual(eps[1]["base_url"], "https://bbb.test/acct42/v1")
        os.environ.pop("BBB_ACCOUNT")
        self.assertEqual([e["name"] for e in self.client.mirror_endpoints(MODEL)], ["aaa", "ccc"])
        self.assertEqual(self.client.mirror_endpoints("other-model"), [])

    def test_used_up_groq_moves_to_the_first_working_host_of_the_same_model(self):
        with mock.patch.object(lc.requests, "post", side_effect=self.fake_post), \
                mock.patch.object(lc.LLMClient, "_record_to_ledger") as ledger, \
                mock.patch.object(lc.LLMClient, "fetch_groq_models", return_value=[{"id": MODEL}]):
            res = self.client.query("hi", role="backend")
        self.assertEqual(res["text"], "answer from bbb")
        self.assertEqual(res["model"], MODEL)
        self.assertEqual(res["provider"], "bbb")
        self.assertEqual(res["cost_usd"], 0.0)
        self.assertFalse(res["is_degraded"])
        self.assertEqual(ledger.call_args.kwargs["provider"], "bbb")
        hosts = [c[0].split("/")[2] for c in self.calls]
        self.assertEqual(hosts, ["api.groq.com", "aaa.test", "bbb.test"])
        self.assertEqual(self.calls[2][1], "@bbb/120b")
        # The host that refused the key rests; the next call skips it and Groq (still blocked) entirely.
        self.calls.clear()
        with mock.patch.object(lc.requests, "post", side_effect=self.fake_post), \
                mock.patch.object(lc.LLMClient, "_record_to_ledger"), \
                mock.patch.object(lc.LLMClient, "fetch_groq_models", return_value=[{"id": MODEL}]):
            self.client.query("again", role="backend")
        self.assertEqual([c[0].split("/")[2] for c in self.calls], ["bbb.test"])
        status = {m["name"]: m for m in self.client.mirror_status()}
        self.assertGreater(status["aaa"]["resting_s"], 3600)
        self.assertIn("401", status["aaa"]["last_error"])
        self.assertNotIn("a", [v for v in status["aaa"].values() if isinstance(v, str) and v == "a"])

    def test_a_host_out_of_quota_rests_and_the_next_one_answers(self):
        def post(url, headers=None, json=None, timeout=None):
            if "bbb.test" in url:
                return Resp(429, "You exceeded your daily quota")
            if "ccc.test" in url:
                return ok("ccc")
            return Resp(401, "no")
        with mock.patch.object(lc.requests, "post", side_effect=post):
            res = self.client._try_mirrors(MODEL, "p", None, 0.2, 500, "backend", None, 10)
        self.assertEqual(res["provider"], "ccc")
        self.assertGreater(self.client.rates.wait_needed("bbb:@bbb/120b", 0, 0), 60)

    def test_mirrors_can_be_switched_off(self):
        off = dict(ROUTER, mirrors_enabled=False)
        with mock.patch.object(lc.LLMClient, "router", new_callable=mock.PropertyMock, return_value=off):
            self.assertEqual(self.client.mirror_endpoints(MODEL), [])


PRIMARY = {"enabled": True, "name": "openrouter", "label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1",
           "key_env": "OPENROUTER_API_KEY", "roles": {"backend": "qwen/qwen3-coder", "pm": "deepseek/deepseek-v4-flash"},
           "default_model": "deepseek/deepseek-v4-flash", "max_usd_per_day": 3.0, "max_usd_total": 11.5,
           "fallback_to_groq": True}


class PrimaryProviderTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()
        mock.patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_only_key", "OPENROUTER_API_KEY": "or-key"}).start()
        mock.patch.object(lc, "load_dotenv", lambda *a, **k: None).start()  # never the real .env
        mock.patch.object(lc, "SPEND_FILE", os.path.join(self.tmp, "spend.json")).start()
        router = dict(ROUTER, mirrors=[], primary=PRIMARY, roles={"backend": "high", "pm": "high"})
        mock.patch.object(lc.LLMClient, "router", new_callable=mock.PropertyMock, return_value=router).start()
        mock.patch.object(lc.LLMClient, "fetch_groq_models", return_value=[{"id": MODEL}]).start()
        self.ledger = mock.patch.object(lc.LLMClient, "_record_to_ledger").start()
        self.client = lc.LLMClient()
        self.calls = []
        self.openrouter = lambda: Resp(200, data={"choices": [{"message": {"content": "from openrouter"},
                                                               "finish_reason": "stop"}],
                                                  "usage": {"prompt_tokens": 1000, "completion_tokens": 100,
                                                            "cost": 0.0004}})

    def tearDown(self):
        mock.patch.stopall()

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append((url.split("/")[2], json["model"], json.get("usage")))
        if "openrouter.ai" in url:
            return self.openrouter()
        return ok("from groq")

    def test_each_role_uses_its_model_and_the_real_cost_is_counted(self):
        with mock.patch.object(lc.requests, "post", side_effect=self.post):
            dev = self.client.query("write code", role="backend")
            pm = self.client.query("write prd", role="pm")
        self.assertEqual((dev["provider"], dev["model"], dev["text"]), ("openrouter", "qwen/qwen3-coder", "from openrouter"))
        self.assertEqual(pm["model"], "deepseek/deepseek-v4-flash")
        self.assertEqual(self.calls[0], ("openrouter.ai", "qwen/qwen3-coder", {"include": True}))
        self.assertEqual(dev["cost_usd"], 0.0004)
        self.assertEqual(self.ledger.call_args.kwargs["provider"], "openrouter")
        self.assertFalse(dev["is_degraded"])
        st = self.client.primary_status()
        self.assertAlmostEqual(st["spent_total"], 0.0008)
        self.assertTrue(st["configured"])

    def test_no_credit_falls_back_to_groq_and_shows_the_error(self):
        self.openrouter = lambda: Resp(402, "Insufficient credits")
        with mock.patch.object(lc.requests, "post", side_effect=self.post):
            res = self.client.query("write code", role="backend")
        self.assertEqual((res["provider"], res["text"]), ("groq", "from groq"))
        self.assertIn("402", self.client.primary_status()["last_error"])

    def test_spending_cap_and_missing_key_go_straight_to_groq(self):
        with open(lc.SPEND_FILE, "w") as f:
            json.dump({"total": 11.6, "days": {}}, f)
        with mock.patch.object(lc.requests, "post", side_effect=self.post):
            self.client.query("x", role="backend")
        self.assertEqual([c[0] for c in self.calls], ["api.groq.com"])
        os.remove(lc.SPEND_FILE)
        os.environ.pop("OPENROUTER_API_KEY")
        self.calls.clear()
        with mock.patch.object(lc.requests, "post", side_effect=self.post):
            self.client.query("x", role="backend")
        self.assertEqual([c[0] for c in self.calls], ["api.groq.com"])


if __name__ == "__main__":
    unittest.main()
