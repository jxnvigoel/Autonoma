import threading
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from engine import jobs
from engine.llm_client import LLMClient


class JobActivityTest(unittest.TestCase):
    def setUp(self):
        self.key = "synthetic:prd"
        self.record = {"kind": "prd", "activity": [], "current": None, "stats": {"calls": 0, "tokens": 0}}
        class Live:
            def is_alive(self):
                return True
        jobs._records[self.key] = self.record
        jobs._threads[self.key] = Live()
        jobs._paths[self.key] = "unused"
        self.addCleanup(lambda: jobs._records.pop(self.key, None))
        self.addCleanup(lambda: jobs._threads.pop(self.key, None))
        self.addCleanup(lambda: jobs._paths.pop(self.key, None))
        self.writer = patch.object(jobs, "_write")
        self.writer.start()
        self.addCleanup(self.writer.stop)

    def emit(self, phase, task, call_id=None, **kw):
        jobs.on_llm_call(dict(session_id="synthetic", phase=phase, task_id=task, role="pm", call_id=call_id, **kw))

    def test_overlapping_same_task_calls_remain_visible_until_each_finishes(self):
        self.emit("start", "prd_sec_5_F1", "a")
        self.emit("start", "prd_sec_5_F1", "b")
        self.emit("waiting", "prd_sec_5_F1", "a", reason="rate limit", wait_s=3)
        self.emit("done", "prd_sec_5_F1", "b", usage={"total_tokens": 9})
        self.assertEqual(set(self.record["active_calls"]), {"a"})
        self.assertEqual(self.record["current"]["call_id"], "a")
        self.assertEqual(self.record["current"]["phase"], "waiting")
        self.assertEqual(self.record["stats"], {"calls": 1, "tokens": 9})
        self.emit("error", "prd_sec_5_F1", "a")
        self.assertEqual(self.record["active_calls"], {})
        self.assertIsNone(self.record["current"])

    def test_legacy_distinct_tasks_keep_the_other_active(self):
        self.emit("start", "one")
        self.emit("start", "two")
        self.emit("done", "two")
        self.assertEqual(self.record["current"]["task_id"], "one")


    def test_real_client_events_keep_the_other_query_visible(self):
        client = LLMClient()
        client.add_call_listener(jobs.on_llm_call)
        started = {name: threading.Event() for name in ("A", "B")}
        release = {name: threading.Event() for name in ("A", "B")}
        def fake(**kw):
            name = kw["prompt"]
            started[name].set()
            if not release[name].wait(5):
                raise TimeoutError(name)
            return "ok"
        client.set_fake_responder(fake)
        with patch.object(client, "_check_budget"), patch.object(client, "_record_to_ledger"):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = {name: pool.submit(client.query, name, role="pm", session_id="synthetic", task_id="same") for name in ("A", "B")}
                try:
                    self.assertTrue(started["A"].wait(5) and started["B"].wait(5))
                    self.assertEqual(len(self.record["active_calls"]), 2)
                    release["B"].set()
                    self.assertEqual(futures["B"].result(timeout=5)["text"], "ok")
                    self.assertEqual(len(self.record["active_calls"]), 1)
                    self.assertEqual(self.record["current"]["task_id"], "same")
                    release["A"].set()
                    self.assertEqual(futures["A"].result(timeout=5)["text"], "ok")
                    self.assertEqual(self.record["active_calls"], {})
                    self.assertIsNone(self.record["current"])
                finally:
                    release["A"].set()
                    release["B"].set()



class InterruptedActivityTest(unittest.TestCase):
    def test_interrupted_record_clears_active_but_keeps_history(self):
        with tempfile.TemporaryDirectory() as root, patch.object(jobs, "DATA_PROJECTS_DIR", root):
            active = {"call_id": "a", "phase": "start", "task_id": "one"}
            jobs._write("crashed", "prd", {"kind": "prd", "session_id": "crashed", "status": "running",
                "current": active, "active_calls": {"a": active}, "activity": [active]})
            state = jobs.status("crashed", "prd")
            self.assertEqual(state["status"], "interrupted")
            self.assertIsNone(state["current"])
            self.assertEqual(state["active_calls"], {})
            self.assertEqual(state["activity"], [active])


class QueryEventTest(unittest.TestCase):
    def setUp(self):
        self.client = LLMClient()
        self.events = []
        self.client.add_call_listener(self.events.append)
        for method in ("_check_budget", "_record_to_ledger"):
            p = patch.object(self.client, method)
            p.start()
            self.addCleanup(p.stop)

    def test_parallel_queries_have_distinct_paired_ids(self):
        barrier = threading.Barrier(2, timeout=5)
        def fake(**kw):
            barrier.wait()
            self.client._notify("waiting", reason="test", wait_s=1)
            return "ok"
        self.client.set_fake_responder(fake)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.client.query, "hello", role="pm", session_id="synthetic", task_id="same") for _ in range(2)]
            for f in futures:
                self.assertEqual(f.result(timeout=10)["text"], "ok")
        starts = [e for e in self.events if e["phase"] == "start"]
        self.assertEqual(len(starts), 2)
        ids = {e["call_id"] for e in starts}
        self.assertEqual(len(ids), 2)
        for phase in ("waiting", "done"):
            self.assertEqual({e["call_id"] for e in self.events if e["phase"] == phase}, ids)

    def test_error_finishes_started_call_without_leaking_error_text(self):
        def fake(**kw):
            raise RuntimeError("synthetic secret")
        self.client.set_fake_responder(fake)
        with self.assertRaises(RuntimeError):
            self.client.query("hello", role="pm", session_id="synthetic", task_id="same")
        start, error = [e for e in self.events if e["phase"] in ("start", "error")]
        self.assertEqual(start["call_id"], error["call_id"])
        self.assertNotIn("synthetic secret", repr(error))

    def test_nested_query_restores_outer_context(self):
        def fake(**kw):
            if kw["prompt"] == "outer":
                self.client.query("inner", role="pm", session_id="synthetic", task_id="inner")
                self.client._notify("waiting", reason="outer", wait_s=1)
            return "ok"
        self.client.set_fake_responder(fake)
        self.client.query("outer", role="pm", session_id="synthetic", task_id="outer")
        starts = {e["task_id"]: e["call_id"] for e in self.events if e["phase"] == "start"}
        self.assertNotEqual(starts["outer"], starts["inner"])
        waiting = [e for e in self.events if e["phase"] == "waiting"][0]
        self.assertEqual((waiting["task_id"], waiting["call_id"]), ("outer", starts["outer"]))


if __name__ == "__main__":
    unittest.main()
