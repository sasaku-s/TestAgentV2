import unittest
import tempfile
from pathlib import Path
from threading import Barrier
from tests.test_modules import Application, Fake, only, Session, docs
from tests.test_core import Replay, call
from agent_core import Tool, tool
from agent_core.metrics import measure, totals
from langchain_core.messages import AIMessage


class Upgrade(unittest.TestCase):
    def test_parallel_and_barriers(self):
        barrier = Barrier(2, timeout=5)
        completed = []

        @tool
        def read(n: int):
            """Independent query."""
            barrier.wait()
            completed.append(n)
            return n

        @tool
        def write(n: int):
            """Serial operation."""
            return len(completed)

        model = Replay(
            [call(1, "read", "one"), call(2, "read", "two"), call(3, "write", "three")],
            "done",
        )
        with Application(
            model,
            settings={},
            extra_tools=[
                Tool(read, parallel=True),
                Tool(write, writes=True, parallel=True),
            ],
        ) as app:
            events = list(app.agent.stream(Session("demo", "parallel"), "run"))
            self.assertEqual(events[-1].kind, "turn_completed", events)
            self.assertEqual(
                [m.tool_call_id for m in model.prompts[-1][-3:]],
                ["one", "two", "three"],
            )
            self.assertIn('"data": 2', model.prompts[-1][-1].content)
            self.assertEqual(sum(e.kind == "tool_succeeded" for e in events), 3)
            self.assertIn("turn_metrics", [e.kind for e in events])

    def test_model_switch(self):
        from unittest.mock import patch
        from modules.memory.chroma_memory import ChromaMemoryStore
        from tests.test_modules import root

        with patch("modules.memory.chroma_memory.EMBED_MODEL", "old"):
            store = ChromaMemoryStore(root / "switched")
            key = store.save("user", "周末开会", "habit")
        self.assertEqual(store.recall("user", "周末开会")[0]["id"], key)
        store.save("user", "周一开会", "habit", record=store.find("user", key))
        self.assertEqual(len(store.entries("user")), 1)
        self.assertEqual(store.recall("user", "周一开会")[0]["content"], "周一开会")
        store.set_active("user", key, False)
        self.assertEqual(store.recall("user", "周一开会"), [])
        store.forget_all("user")
        self.assertEqual(store.entries("user"), [])

    def test_metrics(self):
        m = AIMessage(
            content="ok",
            usage_metadata={
                "input_tokens": 40,
                "output_tokens": 10,
                "total_tokens": 50,
                "input_token_details": {"cache_read": 25},
            },
        )
        m.response_metadata["measurement"] = measure(m, 0.25)
        result = totals([m, m], 0.75)
        self.assertEqual(
            (result["cached"], result["model_ms"], result["elapsed_ms"]), (50, 500, 750)
        )
        self.assertIsNone(measure(AIMessage(content="no usage"), 1)["cached"])

    def test_no_key_echo(self):
        from shared.model_settings import settings, InvalidSettings

        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / ".env"
            p.write_text("LLM_MODEL=mock\nLLM_API_KEY=simulated\nEXTRA=kept\n", "utf8")
            self.assertNotIn("simulated", str(settings(path=p)))
            settings({"LLM_MODEL": "after", "LLM_API_KEY": ""}, p)
            self.assertIn("LLM_API_KEY=simulated", p.read_text("utf8"))
            self.assertIn("EXTRA=kept", p.read_text("utf8"))
            self.assertEqual(settings(path=p)["values"]["LLM_MODEL"], "after")
            with self.assertRaises(InvalidSettings):
                settings({"LLM_BASE_URL": "https://new.invalid"}, p)
            p.write_text("LLM_MODEL='broken", "utf8")
            with self.assertRaises(InvalidSettings):
                settings({"LLM_MODEL": "replacement"}, p)
            self.assertEqual(p.read_text("utf8"), "LLM_MODEL='broken")

    def test_evidence(self):
        from management import manage

        s = Session("origin", "alpha")
        with Application(
            Fake(("remember_user_fact", {"content": "喜欢短答"}), "已记住"),
            settings=only("memory"),
        ) as app:
            list(app.agent.stream(s, "以后简短回答"))
            records = manage("/manage/memory", app, Session("origin", "beta"), {})
            self.assertEqual(records["items"][0]["evidence"], "以后简短回答")

    def test_manual_memory(self):
        from management import manage

        with Application(Fake(), settings=only("memory")) as app:

            def invoke(op, user="mgr", **kwargs):
                return manage(
                    "/manage/memory", app, Session(user, "t"), dict(op=op, **kwargs)
                )["items"]

            m = invoke("add", type="habit", content="周五写总结")[0]
            self.assertEqual(invoke("list", "different"), [])
            invoke("edit", id=m["id"], type="habit", content="周四写总结")
            self.assertIn("周四", invoke("list")[0]["content"])
            svc = app.modules.items["memory"]
            self.assertIn("周四", svc.recall(Session("mgr", "another"), "周四写总结"))
            invoke("toggle", id=m["id"], enabled=False)
            self.assertFalse(svc.recall(Session("mgr", "t"), "周四写总结"))
            with self.assertRaises(ValueError):
                invoke("clear")
            self.assertEqual(invoke("delete", id=m["id"], confirm=True), [])

    def test_startup_and_reindex(self):
        from management import manage

        s = Session("demo", "index")
        (docs / "check.txt").write_text(
            "星港周报的负责人每周四下午四点检查所有楼层的配电设备。", "utf8"
        )
        with Application(Fake(), settings=only("knowledge")) as app:
            self.assertEqual(app.index.start().result()["knowledge"]["failed_files"], 0)
            self.assertGreater(app.index.run()["knowledge"]["skipped_files"], 0)
            self.assertEqual(
                app.index.run("check.txt")["knowledge"]["updated_files"], 1
            )
            items = manage("/manage/library", app, s, {})["items"]
            self.assertTrue(
                any(r["source"] == "check.txt" and r["count"] for r in items)
            )
            hits = manage(
                "/manage/search", app, s, {"query": "星港周报", "source": "check.txt"}
            )["hits"]
            self.assertEqual(hits[0]["source"], "check.txt")
            self.assertNotIn("query_data_table", app.agent.context.prompt)
