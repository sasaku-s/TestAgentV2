import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
root = Path(tmp.name)
docs = root / "docs"
docs.mkdir()
(root / "test.yaml").write_text("name: demo", "utf8")
os.environ.update(
    TESTAGENT_V2_ISOLATED="1",
    V2_STORAGE_DIR=str(root / "data"),
    V2_GLOBAL_MEMORY_DIR=str(root / "shared"),
    V2_KNOWLEDGE_BASE_DIR=str(docs),
    V2_WORKSPACE_CONFIG=str(root / "test.yaml"),
    V2_CHROMA_DIR="",
    V2_DUCKDB_PATH="",
    EMBED_PROVIDER="hash",
    RERANK_PROVIDER="none",
    ANONYMIZED_TELEMETRY="False",
    LLM_API_KEY="mock",
    LLM_BASE_URL="https://offline.invalid",
    V2_PROMPT_FILE=str(root / "prompt.txt"),
)
from langchain_core.messages import AIMessage, AIMessageChunk

from agent_core import Session
from app import Application
from registry import Modules


class Fake:
    def __init__(self, *steps):
        self.steps = iter(steps)
        self.names = []
        self.prompts = []

    def bind_tools(self, tools):
        self.names = [t["function"]["name"] for t in tools]
        return self

    def stream(self, messages):
        self.prompts.append(messages)
        response = next(self.steps)
        if isinstance(response, str):
            yield AIMessageChunk(content=response)
        else:
            name, args = response
            yield AIMessageChunk(
                content="", tool_calls=[dict(name=name, args=args, id="c1")]
            )

    def invoke(self, messages):
        return AIMessage(content="蓝杉仓库")


def only(*names):
    return {n: {"enabled": True} for n in names}


class TestModules(unittest.TestCase):
    def setUp(self):
        self.s = Session("demo", self._testMethodName)

    def run_tool(self, name, **args):
        model = Fake((name, args), "done")
        with Application(model) as app:
            events = list(app.agent.stream(self.s, "自然语言"))
            self.assertIn("tool_succeeded", [e.kind for e in events], events)
            return model.prompts[-1][-1].content

    def test_all(self):
        m = Modules(Fake())
        self.assertEqual(sum(len(x.tools) for x in m.items.values()), 10)
        for name in m.items:
            self.assertEqual(list(Modules(Fake(), only(name)).items), [name])

    def test_off(self):
        model = Fake("你好", "再见")
        with Application(model, settings={}) as app:
            for text in ["任意自然输入", "也是那里"]:
                self.assertEqual(
                    list(app.agent.stream(self.s, text))[-1].kind, "turn_completed"
                )
            self.assertFalse(model.names)
            self.assertEqual(len(app.agent.history(self.s)), 4)

    def test_web(self):
        model = Fake(("web_search_tool", {"query": "example"}), "done", "yes")
        with Application(model, settings=only("web")) as app:
            with patch("modules.web.webtools.web_search") as search:
                events = list(app.agent.stream(self.s, "hi"))
                self.assertIn("tool_failed", [e.kind for e in events])
                self.assertFalse(model.names)
                search.assert_not_called()
                app.modules.commands["/web"](self.s, "on 1")
                list(app.agent.stream(self.s, "hey"))
                self.assertEqual(len(model.names), 2)
                app.modules.commands["/web"](self.s, "off")

    def test_export(self):
        self.run_tool(
            "export_document_tool", title="示例", content="测试正文", fmt="md"
        )
        self.assertTrue(list(root.rglob("*.md")))

    def test_database(self):
        (docs / "sample.csv").write_text("item,count\nA,5\nB,7\n", "utf8")
        m = Modules(Fake(), only("database"))
        stats = m.sync()
        self.assertGreater(stats["database"]["total_tables"], 0)
        self.assertIn("sample", self.run_tool("list_data_tables"))
        self.assertIn(
            "12",
            self.run_tool(
                "query_data_table",
                source="local",
                sql='SELECT SUM("count") FROM sample',
            ),
        )

    def test_knowledge(self):
        (docs / "intro.txt").write_text(
            "蓝杉仓库位于南边的码头附近，每周六上午进行一次物资清点。", "utf8"
        )
        Modules(Fake(), only("knowledge")).sync()
        self.assertIn("码头", self.run_tool("search_knowledge_base", query="蓝杉仓库"))

    def test_memory(self):
        self.run_tool("remember_user_fact", content="喜欢蓝杉")
        self.assertIn("蓝杉", self.run_tool("recall_user_facts", query="喜欢蓝杉"))
        with Application(
            Fake(("clear_my_memories", {})), settings=only("memory")
        ) as app:
            pending = list(app.agent.stream(self.s, "清空"))[-1]
            self.assertEqual(pending.kind, "tool_waiting_approval")
        with Application(Fake("ok"), settings=only("memory")) as app:
            events = list(app.agent.resume(self.s, pending.data["approval_id"], True))
            self.assertIn("tool_succeeded", [e.kind for e in events], events)
        self.assertNotIn("蓝杉", self.run_tool("recall_user_facts", query="喜欢蓝杉"))

    def test_crag(self):
        content = self.run_tool("search_knowledge_base", query="完全虚构的空查询")
        self.assertIn("supplement", content)

    def test_sql_failure(self):
        with Application(
            Fake(
                ("query_data_table", {"source": "local", "sql": "DELETE FROM demo"}),
                "ok",
            ),
            settings=only("database"),
        ) as app:
            events = list(app.agent.stream(self.s, "test"))
            self.assertIn("tool_failed", [e.kind for e in events])

    def test_combined_sync(self):
        (docs / "combo.csv").write_text("item,qty\nA,1\nB,2\n", "utf8")
        stats = Modules(Fake()).sync()
        self.assertGreaterEqual(stats["database"]["total_tables"], 1)
        self.assertGreaterEqual(stats["knowledge"]["total_tables"], 1)
        self.assertEqual(stats["knowledge"]["failed_files"], 0)

    def test_web_ui(self):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file(
            str(Path(__file__).resolve().parents[1] / "web_ui.py"), default_timeout=30
        ).run()
        self.assertFalse(at.exception)
        self.assertTrue(at.chat_input)

    def test_bad_config(self):
        with self.assertRaises(ValueError):
            Modules(Fake(), {"memory": {"enabled": "false"}})
        Modules(Fake(), {"nonexistent": {"enabled": False}})
