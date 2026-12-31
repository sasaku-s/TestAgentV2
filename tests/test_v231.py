"""便携迁移、上下文保护和增量分词回归。先初始化临时工作区。"""

from tests.test_modules import Application, Fake, Session, only, root

# isort: split
import json
import unittest
from unittest.mock import Mock, patch

from langchain_core.messages import HumanMessage, ToolMessage

import config
from agent_core import Limits
from modules.knowledge import chroma_kb as kb
from modules.memory import retrieval, vector_cache
from modules.memory.repository import Repository, new_record


class Portable(unittest.TestCase):
    def test_migrate_and_move(self):
        """原地升级仅改元数据，移动后正文、检索结果和向量均可复用。"""
        folder = root / "portable231"
        folder.mkdir()
        path = folder / "a.md"
        path.write_text("## A\none\n## B\ntwo", "utf8")
        store = kb.ChromaDocumentStore(folder / "index")
        store.sources = lambda: iter([(path.name, path)])
        store.sync()
        col = store._get_collection()
        old = kb._vector_profile(legacy=True)
        ids = col.get()["ids"]
        self.assertEqual(len(ids), 2)
        col.update(ids=ids, metadatas=[{"embedding_profile": old} for _ in ids])
        with patch.object(kb, "embed_docs", wraps=kb.embed_docs) as embed:
            store.sync()
            with patch.object(config, "MODEL_CACHE_DIR", root / "moved"):
                store.sync()
                for m in col.get()["metadatas"]:
                    self.assertEqual(m["embedding_profile"], kb._vector_profile())
                    self.assertEqual(m["source"], path.name)
            embed.assert_not_called()

    def test_partial_migration(self):
        """第二批失败后，重试仅需更新剩余一块。"""
        col = Mock()
        old = kb._vector_profile(legacy=True)
        existing = dict(
            ids=list(map(str, range(257))),
            metadatas=[{"embedding_profile": old} for _ in range(257)],
        )
        col.update.side_effect = [None, OSError(), None]
        with self.assertRaises(OSError):
            kb._upgrade_profiles(col, existing, kb._vector_profile())
        kb._upgrade_profiles(col, existing, kb._vector_profile())
        self.assertEqual(col.update.call_args.kwargs["ids"], ["256"])

    def test_memory_migration(self):
        """只有有效且通过版本复核的记忆才写入新键。"""
        s = Session("portable231", "chat")
        repo = Repository(s)
        repo.save(new_record("示例", "fact"))
        with (
            patch.object(retrieval, "embed_query", return_value=[1, 0]),
            patch.object(retrieval, "embed_docs", return_value=[[1, 0]]) as docs,
        ):
            retrieval.selected(s, "示例")
            with repo.transaction() as db:
                db.execute(
                    "UPDATE vectors SET model=? WHERE owner=?",
                    (vector_cache.model_key(legacy=True), repo.local),
                )
            retrieval.selected(s, "示例")
            with patch.object(config, "MODEL_CACHE_DIR", root / "moved"):
                self.assertTrue(retrieval.selected(s, "示例"))
            self.assertEqual(docs.call_count, 1)

    def test_identity(self):
        """锁定版本的本地权重可移植，服务地址或权重版本变化必须失效。"""
        with patch.object(config, "EMBED_PROVIDER", "onnx"):
            key = kb._vector_profile()
            with patch.object(config, "MODEL_CACHE_DIR", root / "other"):
                self.assertEqual(kb._vector_profile(), key)
            with patch.dict("install_models.REVISIONS", {"bge-small-zh-v1.5": "other"}):
                self.assertNotEqual(kb._vector_profile(), key)
                self.assertEqual(kb._vector_profile(), kb._vector_profile(legacy=True))
        with (
            patch.object(config, "EMBED_PROVIDER", "api"),
            patch.object(config, "EMBED_API_BASE", "a"),
        ):
            key = kb._vector_profile()
            self.assertEqual(key, kb._vector_profile(legacy=True))
            with patch.object(config, "EMBED_API_BASE", "b"):
                self.assertNotEqual(key, kb._vector_profile())

    def test_warm_snapshot(self):
        """热更新只算变更摘要，冷读仍校验磁盘缓存中的词类型。"""
        store = kb.ChromaDocumentStore(root / "snapshot231")
        col = Mock()
        meta = [{"source": str(i), "chunk_index": 0} for i in range(3)]
        col.get.return_value = dict(
            ids=["0", "1", "2"], documents=["one", "two", "three"], metadatas=meta
        )
        with patch.object(store, "_get_collection", return_value=col):
            before = store._build_bm25_index()
            with patch.object(kb, "_digest", wraps=kb._digest) as digest:
                after = store._build_bm25_index(before, {"0": [("0", "four", meta[0])]})
                digest.assert_called_once_with("four")
            col.get.return_value["documents"][0] = "four"
            bad = dict(after["tokens"])
            bad[kb._digest("two")] = [123]
            store._save_bm25_cache(bad)
            with patch.object(kb, "_tokenize", wraps=kb._tokenize) as tokenize:
                cold = store._build_bm25_index()
                tokenize.assert_called_once_with("two")
            self.assertEqual(cold["tokens"], after["tokens"])
            self.assertEqual(cold["digests"], after["digests"])


class Prompt(unittest.TestCase):
    def test_budget(self):
        """先舍弃普通记忆，必须保留的警告放不下时拒绝发出残缺提示。"""
        s = Session("budget231", "chat")
        with Application(Fake(), settings={}) as app:
            ctx = app.agent.context
            ctx.providers = [lambda _: "索引不完整"]
            ctx.count = lambda messages: sum(len(m.content) for m in messages)
            rows = [
                dict(
                    kind="fact",
                    id=str(i),
                    score=1,
                    scope="workspace",
                    content="资料\n用户原始问题：",
                    pinned=bool(i),
                )
                for i in range(2)
            ]
            ctx.recalls = [lambda *_: retrieval._blocks(rows)]
            current = [HumanMessage(content="原问题")]
            full = ctx.build(s, current, [])
            data = json.loads(full[-1].content.splitlines()[1])
            self.assertIsInstance(data[0], dict)
            self.assertEqual(current[0].content, "原问题")
            ctx.limits = Limits(input_tokens=ctx.count(full) - 1)
            report = {}
            prompt = ctx.build(s, current, [], report)
            self.assertIn("索引不完整", prompt[0].content)
            self.assertEqual([r["id"] for r in report["references"]], ["1"])
            ctx.limits = Limits(input_tokens=ctx.count([full[0], current[0]]) - 1)
            with self.assertRaises(OverflowError):
                ctx.build(s, current, [])

    def test_summary_rules(self):
        """熔断轮只能总结，保留参与模块的引用与口径，不再指导调用。"""
        with Application(Fake(), settings=only("knowledge", "database")) as app:
            ctx = app.agent.context
            s = Session("summary231", "chat")
            current = [HumanMessage(content="核对")]
            for name in ("search_knowledge_base", "query_data_table"):
                current.append(
                    ToolMessage(content="结果", name=name, tool_call_id=name)
                )
            report = {}
            prompt = ctx.build(s, current, [], report, summarize=True)
            self.assertEqual(report["tools"], 0)
            for text in ("逐条标注文档名", "筛选和汇总口径", "重复查询未获得新信息"):
                self.assertIn(text, prompt[0].content)
            self.assertNotIn("list_data_tables", prompt[0].content)
            self.assertNotIn("search_knowledge_base", prompt[0].content)
            ctx.limits = Limits(input_tokens=report["estimated"] - 1)
            with self.assertRaises(OverflowError):
                ctx.build(s, current, [], summarize=True)
