"""隔离回归：缓存隔离、变更粒度、动态能力和协议边界。"""

import gzip
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from tests.test_modules import Application, Fake, Session, only, root

# isort: split
from langchain_core.messages import HumanMessage

from agent_core.context_block import ContextBlock
from agent_core.rate_limit import Gate, background
from modules.database.duckdb_store import DuckDBTableStore
from modules.knowledge import chroma_kb as kb
from shared import embedder, neural


class Performance(unittest.TestCase):
    def test_incremental(self):
        """头部插入会移动旧 ID，仍按正文复用。删除后冷、热快照应一致。"""
        folder = root / "incremental"
        folder.mkdir()
        path = folder / "test.md"
        path.write_text("## A\none\n## B\ntwo", "utf8")
        store = kb.ChromaDocumentStore(folder / "index")
        store.sources = lambda: iter([(path.name, path)])
        self.assertEqual(store.sync()["total_chunks"], 2)
        path.write_text("## C\nthree\n## A\none\n## B\ntwo", "utf8")
        with (
            patch.object(kb, "_tokenize", wraps=kb._tokenize) as tok,
            patch.object(kb, "embed_docs", wraps=kb.embed_docs) as emb,
        ):
            self.assertEqual(store.sync()["total_chunks"], 3)
            self.assertEqual(tok.call_count, 1)
            self.assertEqual(len(emb.call_args.args[0]), 1)
        data = store._get_collection().get(include=["documents", "embeddings"])
        np.testing.assert_allclose(
            data["embeddings"], kb.embed_docs(data["documents"]), atol=1e-6
        )
        path.write_text("## B\ntwo", "utf8")
        store.sync()
        self.assertEqual(
            store._get_bm25_index()["docs"], store._build_bm25_index()["docs"]
        )
        self.assertEqual(len(store._get_bm25_index()["tokens"]), 1)
        cache = store._bm25_cache_path()
        for raw in (gzip.compress(b'{"schema_version":1}'), b"bad"):
            cache.write_bytes(raw)
            self.assertEqual(len(store._build_bm25_index()["docs"]), 1)
            payload = json.loads(gzip.decompress(cache.read_bytes()))
            self.assertNotIn("docs", payload)
            self.assertEqual(payload["schema_version"], 2)
        store.sources = lambda: iter([])
        store.sync()
        self.assertFalse(store._get_bm25_index()["ids"])

    def test_query(self):
        """重复并发只计算一次，返回值不能修改缓存；异常不能污染后续请求。"""
        entered, release = Event(), Event()

        def compute(_):
            entered.set()
            release.wait(3)
            return [1.0]

        def lookup():
            return embedder.embed_query("probe", scope="a")

        with (
            patch.object(embedder, "_compute_query", side_effect=compute) as fn,
            ThreadPoolExecutor(2) as pool,
        ):
            first = pool.submit(lookup)
            self.assertTrue(entered.wait(2))
            second = pool.submit(lookup)
            release.set()
            first.result()[0] = 7
            self.assertEqual(second.result(), [1.0])
            self.assertEqual(lookup(), [1.0])
            self.assertEqual(fn.call_count, 1)
            embedder.embed_query("probe", scope="b")
            self.assertEqual(fn.call_count, 2)
        with patch.object(
            embedder, "_compute_query", side_effect=[TimeoutError(), [3.0]]
        ):
            with self.assertRaises(TimeoutError):
                embedder.embed_query("retry", scope="a")
            self.assertEqual(embedder.embed_query("retry", scope="a"), [3.0])

    def test_prefix(self):
        s = Session("prefix", "same")
        with Application(Fake(), settings={}) as app:
            ctx = app.agent.context
            ctx.recalls = (
                lambda _, q: ContextBlock("记忆", q + "资料", ({"id": "r"},)),
            )
            original = HumanMessage(content="甲")
            a = ctx.build(s, [original], [])
            b = ctx.build(s, [HumanMessage(content="乙")], [])
            self.assertEqual(a[0].content, b[0].content)
            self.assertIn("甲资料", a[-1].content)
            self.assertEqual(original.content, "甲")
            self.assertEqual(len(a), 2)

    def test_empty(self):
        model = Fake("first", "second")
        with Application(model, settings=only("knowledge", "database")) as app:
            rows = {"document_chunks": 0}
            app.modules.items["knowledge"].sync = lambda: dict(rows)
            app.modules.items["database"].sync = lambda: {"total_tables": 0}
            s = Session("empty", "chat")
            app.index.run()
            list(app.agent.stream(s, "a"))
            self.assertEqual(model.names, [])
            rows["document_chunks"] = 1
            app.index.run()
            list(app.agent.stream(s, "b"))
            self.assertEqual(model.names, ["search_knowledge_base"])

    def test_read_then_write(self):
        """读游标关闭后可切换写模式，异常和交错读取不污染后续查询。"""
        db = DuckDBTableStore(root / "switch" / "data.duckdb")
        db._collect_tabular_files = list
        self.addCleanup(db.close)
        with ThreadPoolExecutor(4) as pool:
            for _ in range(3):
                tasks = [pool.submit(db.query, f"SELECT {i}") for i in range(8)]
                write = pool.submit(db.sync)
                self.assertEqual(
                    [t.result(10)["rows"][0][0] for t in tasks], list(range(8))
                )
                self.assertEqual(write.result(10)["failed_files"], 0)
        with db._lock, db._cursor() as cur:
            self.assertFalse(
                cur.execute(
                    "SELECT current_setting('enable_external_access')"
                ).fetchone()[0]
            )

    def test_reservation(self):
        gate = Gate(0, 2)
        token = background.set(True)
        try:
            self.assertEqual(gate.reserve(0), 0)
            self.assertGreater(gate.reserve(0), 0)
        finally:
            background.reset(token)
        self.assertEqual(gate.reserve(0), 0)
        gate.release()
        gate.release()

    def test_buckets(self):
        """模拟编码器和推理，校验排序还原与实际 padding 数量。"""
        widths = []

        class SessionMock:
            def get_inputs(self):
                return [SimpleNamespace(name="input_ids")]

            def run(self, _, arrays):
                x = arrays["input_ids"]
                widths.append(x.size)
                return [x[:, :1]]

        tok = SimpleNamespace(encode=lambda n: SimpleNamespace(ids=[n] * n))
        items = [2, 50] * 8
        with patch.object(neural, "_load", return_value=(tok, SessionMock())):
            values = np.concatenate(list(neural.infer(neural.RANK, items)))
        self.assertEqual(values.flatten().tolist(), items)
        self.assertEqual(sum(widths), 416)
