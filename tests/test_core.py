import tempfile
import unittest
from pathlib import Path

from langchain_core.messages import AIMessage, AIMessageChunk

from agent_core import Agent, Limits, Session, Tool, tool

S = Session("demo", "alpha")


def call(n=2, name="double", cid="a"):
    return dict(name=name, args={"n": n}, id=cid, type="tool_call")


class Replay:
    def __init__(self, *steps):
        self.steps = iter(steps)
        self.prompts = []

    def bind_tools(self, tools):
        return self

    def stream(self, messages):
        self.prompts.append(messages)
        step = next(self.steps)
        if isinstance(step, Exception):
            yield AIMessageChunk(content="partial")
            raise step
        if isinstance(step, list):
            yield AIMessageChunk(content="", tool_calls=step)
        else:
            yield AIMessageChunk(content=step)

    def invoke(self, messages):
        return AIMessage(content='{"summary":"摘要"}')


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "test.db"
        self.done = []

        @tool
        def double(n: int) -> int:
            """Double an integer."""
            self.done.append(n)
            return n * 2

        self.action = double

    def agent(self, *steps, **opts):
        model = Replay(*steps)
        self.model = model
        return Agent(model, db=self.db, tools=opts.pop("tools", [self.action]), **opts)

    def test_loop(self):
        with self.agent([call()], "ok") as a:
            events = list(a.stream(S, "你好"))
            self.assertEqual(events[-1].kind, "turn_completed", events)
            self.assertEqual(self.done, [2])
            self.assertEqual(
                [m.type for m in a.history(S)], ["human", "ai", "tool", "ai"]
            )

    def test_restart(self):
        tools = [Tool(self.action, approval=True)]
        with self.agent([call()], tools=tools) as a:
            events = list(a.stream(S, "execute"))
            self.assertEqual(events[-1].kind, "tool_waiting_approval", events)
        with self.agent("done", tools=tools) as a:
            pending = a.status(S)["pending"]
            self.assertEqual(self.done, [])
            with self.assertRaises(ValueError):
                list(a.resume(S, "wrong", True))
            events = list(a.resume(S, pending["approval_id"], True))
            self.assertEqual(events[-1].kind, "turn_completed", events)
            self.assertEqual(self.done, [2])
            with self.assertRaises(ValueError):
                list(a.resume(S, pending["approval_id"], True))

    def test_long_turn(self):
        with self.agent(*[[call(i)] for i in range(11)], "done") as a:
            events = list(a.stream(S, "original"))
            self.assertEqual(events[-1].kind, "turn_completed", events)
            prompt = self.model.prompts[-1]
            self.assertEqual(prompt[1].content, "original")
            self.assertEqual(len(prompt), 24)

    def test_denied(self):
        with self.agent([call()], "no", tools=[Tool(self.action, approval=True)]) as a:
            pending = list(a.stream(S, "x"))[-1]
            with self.assertRaises(RuntimeError):
                list(a.stream(S, "new"))
            with self.assertRaises(TypeError):
                list(a.resume(S, pending.data["approval_id"], "yes"))
            result = list(a.resume(S, pending.data["approval_id"], False))
            self.assertIn("tool_cancelled", [e.kind for e in result])
            self.assertFalse(self.done)

    def test_idempotency(self):
        with self.agent(
            [call(), call(cid="b")], "done", tools=[Tool(self.action, writes=True)]
        ) as a:
            list(a.stream(S, "x", request_id="same"))
            self.assertEqual(self.done, [2])
            with self.assertRaises(ValueError):
                list(a.stream(S, "x", request_id="same"))

    def test_retry(self):
        with self.agent([call()], TimeoutError("sensitive")) as a:
            result = list(a.stream(S, "x"))
            self.assertEqual(result[-1].kind, "turn_failed")
            self.assertNotIn("sensitive", str(result))
        with self.agent("ok") as a:
            events = list(a.retry(S))
            self.assertEqual(events[-1].kind, "turn_completed", events)
            self.assertEqual(self.done, [2])
            self.assertEqual(a.history(S)[-1].content, "ok")

    def test_limits(self):
        with self.agent([call()], [call()], limits=Limits(max_steps=2)) as a:
            events = list(a.stream(S, "x"))
            self.assertEqual(events[-1].kind, "turn_stopped")
            self.assertEqual(len(self.done), 2)

    def test_validation(self):
        with self.agent([call("bad"), call(name="missing", cid="b")], "ok") as a:
            events = list(a.stream(S, "x"))
            self.assertEqual(
                [e.data["error"] for e in events if e.kind == "tool_failed"],
                ["invalid_arguments", "unknown_tool"],
            )
            self.assertFalse(self.done)

    def test_permissions(self):
        with self.agent(
            [call()], "done", tools=[Tool(self.action, allowed=lambda s, args: False)]
        ) as a:
            events = list(a.stream(S, "x"))
            self.assertIn("permission_denied", str(events))
            self.assertFalse(self.done)

    def test_memory(self):
        other = Session("demo", "beta")
        with self.agent("one", "two", memory=True, tools=[]) as a:
            a.memory.remember(S, "style", "brief")
            list(a.stream(S, "hello"))
            list(a.stream(other, "hi"))
            self.assertIn("brief", self.model.prompts[-1][0].content)
            self.assertEqual(len(a.history(other)), 2)
            for stranger in (
                Session("other", "alpha"),
                Session("demo", "alpha", "new"),
            ):
                self.assertEqual(a.memory.recall(stranger), {})
                self.assertEqual(a.history(stranger), [])
            self.assertTrue(a.memory.forget(other, "style"))

    def test_summary(self):
        with self.agent(
            "one", "two", limits=Limits(keep_turns=1, summarize_after=1)
        ) as a:
            list(a.stream(S, "hello"))
            list(a.stream(S, "hi"))
        with self.agent("next") as a:
            list(a.stream(S, "again"))
            self.assertIn("摘要", self.model.prompts[0][0].content)
            self.assertEqual(len(a.history(S)), 6)

    def test_budget(self):
        def count(msgs):
            return sum(len(m.content) for m in msgs)

        with self.agent(
            "a", "b", tools=[], count_tokens=count, limits=Limits(input_tokens=60)
        ) as a:
            list(a.stream(S, "x" * 25))
            list(a.stream(S, "y" * 25))
            self.assertEqual(
                [m.type for m in self.model.prompts[-1]], ["system", "human"]
            )

    def test_repeated_failure(self):
        @tool
        def fail(n: int):
            """Simulate a read failure."""
            self.done.append(n)
            raise TimeoutError("private")

        with self.agent(
            *[[call(name="fail")] for _ in range(3)], "end", tools=[fail]
        ) as a:
            events = list(a.stream(S, "x"))
            self.assertEqual(self.done, [2, 2])
            self.assertIn("repeated_failure", str(events))
            self.assertNotIn("private", str(events))

    def test_abandon(self):
        with self.agent("ok", tools=[], limits=Limits(input_tokens=60)) as a:
            events = list(a.stream(S, "x" * 500))
            self.assertEqual(events[-1].kind, "turn_failed")
            a.abandon(S, a.status(S)["request_id"])
            self.assertEqual(list(a.stream(S, "go"))[-1].kind, "turn_completed")

    def test_scope(self):
        from agent_core import current_session

        @tool
        def identity(n: int):
            """Read the caller from the host."""
            self.done.append(current_session())
            return n

        with self.agent([call(name="identity")], "ok", tools=[identity]) as a:
            list(a.stream(S, "who"))
            self.assertEqual(self.done, [S])

    def test_summary_failure(self):
        class Broken:
            def invoke(self, messages):
                raise TimeoutError()

        with self.assertLogs("agent_core.context", level="WARNING"):
            with self.agent(
                "a",
                "b",
                fast_model=Broken(),
                limits=Limits(keep_turns=1, summarize_after=1),
            ) as a:
                list(a.stream(S, "one"))
                list(a.stream(S, "two"))
        with self.agent("c") as a:
            self.assertEqual(len(a.history(S)), 4)
            self.assertEqual(a.store.summary(S), (0, ""))

    def test_fold(self):
        @tool
        def large(n: int):
            """Read long content."""
            return "y" * 12000

        with self.agent(
            [call(name="large")], "ok", tools=[large], limits=Limits(input_tokens=1000)
        ) as a:
            self.assertEqual(list(a.stream(S, "x"))[-1].kind, "turn_completed")
            self.assertIn("已折叠", self.model.prompts[-1][-1].content)
            self.assertGreater(len(a.history(S)[2].content), 12000)

    def test_unknown_outcome(self):
        @tool
        def uncertain(n: int):
            """Simulate an interrupted write."""
            self.done.append(n)
            raise TimeoutError()

        with self.agent(
            [call(name="uncertain")],
            [call(name="uncertain")],
            "done",
            tools=[Tool(uncertain, writes=True)],
        ) as a:
            events = list(a.stream(S, "go"))
            self.assertIn("outcome_unknown", str(events))
            self.assertEqual(self.done, [2])

    def test_busy(self):
        with self.agent("first") as a:
            stream = a.stream(S, "hello")
            next(stream)
            with self.assertRaises(RuntimeError):
                list(a.stream(S, "second"))
            stream.close()
            self.assertEqual(list(a.stream(S, "new"))[-1].kind, "turn_completed")
