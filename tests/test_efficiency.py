"""v2.1 回归测试。只用模拟工具、离线模型和临时 SQLite。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from langchain_core.messages import AIMessageChunk

from agent_core import Agent, Session, Tool, tool
from agent_core.rate_limit import Gate
from agent_core.retry import RequestFailure, cancel_wait, classify, delay_for, request
from tests.test_core import Replay, S, call


def http_error(code, body=None, headers=None):
    req = httpx.Request("POST", "https://offline.invalid")
    response = httpx.Response(code, request=req, json=body or {}, headers=headers)
    return httpx.HTTPStatusError("mock", request=req, response=response)


class Budgets(unittest.TestCase):
    def test_window_concurrency_and_shared_cooldown(self):
        now = [0]
        gate = Gate(2, 1, 10, clock=lambda: now[0])
        self.assertEqual(gate.reserve(7), 0)
        self.assertGreater(gate.reserve(1), 0)
        gate.release()
        self.assertEqual(gate.reserve(4), 60)
        self.assertEqual(gate.reserve(3), 0)
        gate.release()
        self.assertEqual(gate.reserve(0), 60)
        now[0] = 60
        gate.cool(8)
        gate.cool(2)
        self.assertEqual(gate.reserve(5), 8)
        now[0] = 68
        self.assertEqual(gate.reserve(5), 0)

    def test_fail_fast(self):
        for code, reason in [
            (400, "invalid_request"),
            (401, "auth"),
            (403, "auth"),
            (429, "quota"),
        ]:
            exc = http_error(code, {"error": {"code": "insufficient_quota"}})
            self.assertEqual(classify(exc), reason)
            with self.assertRaisesRegex(RequestFailure, reason):
                request(lambda: (_ for _ in ()).throw(exc), None)

    def test_retry_after_and_deadline(self):
        exc = http_error(429, headers={"Retry-After": "90"})
        self.assertEqual(delay_for(exc, 0), 90)
        with self.assertRaisesRegex(RequestFailure, "wait_budget"):
            request(lambda: (_ for _ in ()).throw(exc), None, seconds=1)

    def test_cancel_is_scoped_and_expires(self):
        tickets = []

        def emit(event):
            if event.kind == "request_wait":
                ticket = event.data["ticket"]
                tickets.append(ticket)
                self.assertFalse(cancel_wait(Session("other", "alpha"), ticket))
                self.assertTrue(cancel_wait(S, ticket))

        with self.assertRaisesRegex(RequestFailure, "cancelled"):
            request(
                lambda: (_ for _ in ()).throw(TimeoutError()),
                None,
                emit=emit,
                session=S,
            )
        self.assertFalse(cancel_wait(S, tickets[0]))

    def test_limited_attempts(self):
        calls = []

        def fail():
            calls.append(1)
            raise http_error(503)

        with patch("agent_core.retry.delay_for", return_value=0):
            with self.assertRaisesRegex(RequestFailure, "temporary"):
                request(fail, None, retries=2)
        self.assertEqual(len(calls), 3)


class ToolsAndRecovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "temp.db"
        self.calls = []

        @tool
        def double(n: int):
            """Mock read."""
            self.calls.append(n)
            return n * 2

        self.read = double

    def test_default_parameters_are_equivalent(self):
        @tool
        def inventory(source: str = "all"):
            """Read the same scope with or without explicit defaults."""
            self.calls.append(source)
            return "visible"

        one = dict(name="inventory", args={}, id="one", type="tool_call")
        two = {**one, "id": "two", "args": {"source": "all"}}
        with Agent(
            Replay([one], [two], "done"),
            db=self.db,
            tools=[Tool(inventory, cacheable=True)],
        ) as agent:
            events = list(agent.stream(S, "go"))
            self.assertEqual(events[-1].kind, "turn_completed")
            self.assertEqual(self.calls, ["all"])
            self.assertEqual(sum(e.kind == "tool_cached" for e in events), 1)

    def test_tool_result_budget_preserves_archive(self):
        @tool
        def big(n: int):
            """Large read."""
            return "z" * 7500

        model = Replay([call(name="big")], "done")
        with Agent(model, db=self.db, tools=[big]) as agent:
            list(agent.stream(S, "read"))
            self.assertIn("truncated", model.prompts[-1][-1].content)
            self.assertIn("z" * 7500, agent.history(S)[2].content)

    def test_mock_http_limit_then_stream(self):
        """覆盖真实 SDK 错误包装、HTTP 等待提示、累计用量与重试次数。"""
        import json
        from agent_core.models import UsageChatOpenAI

        requests = []

        def handle(req):
            requests.append(req)
            if len(requests) == 1:
                return httpx.Response(
                    429,
                    json={"error": {"message": "busy", "code": "rate_limit_exceeded"}},
                    headers={"Retry-After": "0.1"},
                )
            body = ""
            for n in (1, 2):
                packet = {
                    "object": "chat.completion.chunk",
                    "model": "demo",
                    "id": "test",
                    "created": 1,
                    "choices": [
                        {
                            "index": 0,
                            "delta": {"content": "a"},
                            "finish_reason": "stop" if n == 2 else None,
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 12,
                        "completion_tokens": n,
                        "total_tokens": 12 + n,
                    },
                }
                body += "data: " + json.dumps(packet) + "\n\n"
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text=body + "data: [DONE]\n\n",
            )

        with httpx.Client(transport=httpx.MockTransport(handle)) as client:
            model = UsageChatOpenAI(
                model="demo",
                api_key="mock",
                base_url="https://mock.invalid/v1",
                max_retries=0,
                http_client=client,
                http_socket_options=(),
            )
            with Agent(model, db=self.db) as agent:
                events = list(agent.stream(S, "hello"))
                self.assertEqual(events[-1].kind, "turn_completed", events)
                self.assertEqual(len(requests), 2)
                self.assertEqual(
                    next(e.data["reason"] for e in events if e.kind == "request_wait"),
                    "rate_limit",
                )
                m = next(e.data for e in events if e.kind == "turn_metrics")
                self.assertEqual((m["input"], m["output"], m["retries"]), (12, 2, 1))

    def test_cached_and_no_progress(self):
        model = Replay([call()], [call(cid="b")], [call(cid="c")], "ok", [call()], "ok")
        with Agent(model, db=self.db, tools=[Tool(self.read, cacheable=True)]) as agent:
            events = list(agent.stream(S, "go"))
            self.assertIn("no_progress", [e.kind for e in events])
            metrics = next(e.data for e in events if e.kind == "turn_metrics")
            self.assertEqual(metrics["tool_hits"], 2)
            self.assertEqual(self.calls, [2])
            list(agent.stream(S, "new task"))
            self.assertEqual(self.calls, [2, 2])

    def test_denied_on_cache_hit(self):
        model = Replay([call()], [call(cid="b")], "ok")
        spec = Tool(self.read, cacheable=True, allowed=lambda s, args: not self.calls)
        with Agent(model, db=self.db, tools=[spec]) as agent:
            events = list(agent.stream(S, "go"))
            self.assertTrue(
                any(
                    e.kind == "tool_failed" and e.data["error"] == "permission_denied"
                    for e in events
                )
            )
            self.assertNotIn("tool_cached", [e.kind for e in events])

    def test_write_breaks_cache(self):
        @tool
        def edit(n: int):
            """Mock change."""
            return n

        for option in ("writes", "approval"):
            with self.assertRaises(ValueError):
                Tool(edit, cacheable=True, **{option: True})
        model = Replay([call(), call(name="edit", cid="b"), call(cid="c")], "ok")
        with Agent(
            model,
            db=self.db,
            tools=[Tool(self.read, cacheable=True), Tool(edit, writes=True)],
        ) as agent:
            list(agent.stream(S, "go"))
            self.assertEqual(self.calls, [2, 2])

    def test_stream_failure_resume_no_duplicate_write(self):
        model = Replay([call()], TimeoutError(), "done")
        with Agent(model, db=self.db, tools=[Tool(self.read, writes=True)]) as agent:
            events = list(agent.stream(S, "go"))
            self.assertEqual(events[-1].data["error"], "network")
            self.assertNotIn("request_wait", [e.kind for e in events])
            self.assertEqual(list(agent.retry(S))[-1].data["text"], "done")
            self.assertEqual(self.calls, [2])

    def test_automatic_retry_only_failed_model_step(self):
        class Flaky(Replay):
            first = True

            def stream(self, messages):
                if self.first and messages[-1].type == "tool":
                    self.first = False
                    raise http_error(429)
                yield from super().stream(messages)

        with (
            patch("agent_core.retry.delay_for", return_value=0),
            Agent(
                Flaky([call()], "done"),
                db=self.db,
                tools=[Tool(self.read, writes=True)],
            ) as agent,
        ):
            events = list(agent.stream(S, "go"))
            self.assertEqual(events[-1].data["text"], "done")
            metrics = next(e.data for e in events if e.kind == "turn_metrics")
            self.assertEqual((metrics["requests"], metrics["retries"]), (2, 1))
            self.assertEqual(self.calls, [2])

    def test_cumulative_stream_usage(self):
        class Cumulative:
            def stream(self, messages):
                for n in (1, 2, 3):
                    yield AIMessageChunk(
                        content="a",
                        usage_metadata={
                            "input_tokens": 100,
                            "output_tokens": n,
                            "total_tokens": 100 + n,
                        },
                    )

        with Agent(Cumulative(), db=self.db) as agent:
            metrics = next(
                e.data for e in agent.stream(S, "go") if e.kind == "turn_metrics"
            )
            self.assertEqual((metrics["input"], metrics["output"]), (100, 3))
