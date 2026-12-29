"""针对本次存储、并发和计数改动的离线回归。先加载临时目录夹具。"""

from tests.test_modules import Session, root

# isort: split
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import Mock, patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from agent_core import Limits
from agent_core.context import Context, estimate
from agent_core.session import Store
from modules.memory import retrieval
from modules.memory.database import lock
from modules.memory.manage import manage
from modules.memory.repository import Repository, new_record
from modules.memory.store import get_memory_store


class MemoryPerformance(unittest.TestCase):
    def setUp(self):
        self.s = Session(self._testMethodName, "t", "a")
        self.repo = Repository(self.s)
        self.store = get_memory_store()

    def test_disk_vectors_and_invalidation(self):
        row = self.repo.save(new_record("示例", "fact"))
        with (
            patch.object(retrieval, "embed_query", return_value=[1, 0]),
            patch.object(retrieval, "embed_docs", return_value=[[1, 0]]) as docs,
        ):
            for _ in range(2):
                self.assertEqual(retrieval.selected(self.s, "示例")[0]["id"], row["id"])
            self.assertEqual(docs.call_count, 1)
            with patch("config.EMBED_MODEL", "alternate"):
                retrieval.selected(self.s, "示例")
            retrieval.selected(self.s, "示例")
            self.repo.save(dict(row, importance=0.6), row)
            retrieval.selected(self.s, "示例")
            self.assertEqual(docs.call_count, 2)
            updated = self.repo.save(dict(row, content="已修改"), row)
            retrieval.selected(self.s, "示例")
            docs.assert_called_with(["已修改"])
            self.repo.delete(updated)
            with self.repo.transaction() as db:
                self.assertFalse(
                    db.execute(
                        "SELECT id FROM vectors WHERE owner=?", (self.repo.local,)
                    ).fetchall()
                )

    def test_revisions_follow_owner_and_scope(self):
        b = Repository(Session(self.s.user, "t", "b"))
        other = Repository(Session("different", "t", "a"))
        before = (b.revision(), other.revision())
        self.repo.save(new_record("本地", "profile"))
        self.assertEqual((b.revision(), other.revision()), before)
        self.repo.save(new_record("姓名", "profile", scope="global"))
        self.assertNotEqual(b.revision(), before[0])
        self.assertEqual(other.revision(), before[1])

    def test_edit_during_embedding(self):
        row = self.repo.save(new_record("过期文本", "fact"))

        def edit(_):
            manage(self.s, {"op": "toggle", "id": row["id"], "enabled": False})
            return [[1, 0]]

        with (
            patch.object(retrieval, "embed_query", return_value=[1, 0]),
            patch.object(retrieval, "embed_docs", side_effect=edit),
        ):
            self.assertFalse(retrieval.selected(self.s, "过期文本"))
        self.assertFalse(self.repo.snapshot()[-1])

    def test_interrupted_move_and_replay(self):
        key = self.store.save(self.repo.local, "旧记录", "fact")
        with (
            patch.object(self.store, "delete_ids", side_effect=OSError("offline")),
            self.assertRaises(OSError),
        ):
            manage(self.s, dict(op="edit", id=key, type="profile", content="已修改"))
        self.assertTrue(self.store.find(self.repo.local, key))
        self.assertEqual(self.repo.records()[0]["content"], "已修改")
        self.assertEqual([r["id"] for r in manage(self.s, {})["items"]], [key])
        self.assertIsNone(self.store.find(self.repo.local, key))
        self.assertFalse(self.repo.snapshot()[3])

    def test_replay_clear_after_external_delete(self):
        key = self.store.save(self.repo.local, "旧记录", "fact")
        self.repo.save(new_record("本地", "profile"))
        self.repo.save(new_record("共享", "profile", scope="global"))
        self.repo.clear_local([key])
        self.store.delete_ids(self.repo.local, [key])
        self.assertEqual([r["content"] for r in manage(self.s, {})["items"]], ["共享"])
        self.assertFalse(self.repo.snapshot()[3])

    def test_only_requested_visible_references(self):
        visible = self.repo.save(new_record("可见", "profile"))
        hidden = self.repo.save(new_record("候选", "fact", review=True))
        self.repo.save(new_record("未请求", "profile"))
        legacy = self.store.save(self.repo.local, "历史", "fact")
        foreign = self.store.save("other", "别人的", "fact")
        req = dict(op="references", ids=[visible["id"], hidden["id"], legacy, foreign])
        result = manage(self.s, req)
        self.assertEqual({r["content"] for r in result["items"]}, {"历史", "可见"})
        manage(self.s, dict(op="preference", enabled=False))
        self.assertFalse(manage(self.s, req)["items"])

    def test_legacy_embedding_does_not_hold_store_lock(self):
        self.store.save(self.repo.local, "旧测试", "fact")

        def available():
            with lock, self.store.lock:
                return True

        with ThreadPoolExecutor(max_workers=1) as pool:
            from shared.embedder import embed_query

            def query(text):
                self.assertTrue(pool.submit(available).result(timeout=2))
                return embed_query(text)

            with patch("modules.memory.chroma_memory.embed_query", side_effect=query):
                self.assertTrue(self.store.recall(self.repo.local, "旧测试"))


class ContextPerformance(unittest.TestCase):
    def setUp(self):
        self.s = Session("sample", self._testMethodName)
        self.db = Store(root / "context-perf.db")
        self.addCleanup(self.db.conn.close)

    def context(self, limit, fast=None, count=estimate):
        ctx = Context(
            self.db,
            Limits(input_tokens=limit, keep_turns=1, summarize_after=1),
            "说明",
            (),
            None,
            fast,
            count=count,
        )
        self.addCleanup(ctx.pool.shutdown)
        return ctx

    def test_same_prompt_and_report_as_full_count(self):
        for i in range(20):
            self.db.archive(
                self.s, str(i), [HumanMessage(content="题" * i), AIMessage(content="a")]
            )
        current = [
            HumanMessage(content="  原文 "),
            AIMessage(content="", tool_calls=[dict(id="c", name="query", args={})]),
            ToolMessage(content="大" * 1000, tool_call_id="c"),
        ]
        for limit in (0, 350, 400, 800, 16000):
            results = []
            for count in (estimate, lambda msgs: estimate(msgs)):
                report = {}
                prompt = self.context(limit, count=count).build(
                    self.s, current, [{"name": "query"}], report
                )
                results.append((prompt, report))
            self.assertEqual(*results)

    def test_coalesce_while_busy(self):
        ctx = self.context(0, Mock())
        started, release = Event(), Event()

        def worker(_):
            started.set()
            release.wait(timeout=3)

        with patch.object(ctx, "_compress", side_effect=worker) as work:
            ctx.submit(self.s)
            self.assertTrue(started.wait(timeout=2))
            for _ in range(10):
                ctx.submit(self.s)
            release.set()
            ctx.pool.shutdown()
            self.assertEqual(work.call_count, 2)
            self.assertFalse(ctx.busy or ctx.pending)

    def test_fragment_failure_does_not_advance(self):
        msg = "很长的对话" * 1000
        self.db.archive(self.s, "a", [HumanMessage(content=msg)])
        self.db.archive(self.s, "b", [HumanMessage(content="近期")])
        fast = Mock()
        ok = AIMessage(content=json.dumps({"summary": "摘要"}))
        fast.invoke.side_effect = [ok, TimeoutError()]
        ctx = self.context(900, fast)
        with self.assertLogs("agent_core.context", level="WARNING"):
            ctx._compress(self.s)
        self.assertEqual(self.db.summary(self.s), (0, ""))
        fast.invoke.side_effect = None
        fast.invoke.return_value = ok
        ctx._compress(self.s)
        rows = self.db.turns(self.s)
        self.assertEqual(self.db.summary(self.s)[0], rows[0][0])
        self.assertEqual(rows[0][1][0].content, msg)
        self.assertTrue(
            all(estimate(c.args[0]) <= 900 for c in fast.invoke.call_args_list)
        )

    def test_batched_sources_cannot_cross_sessions(self):
        other = Session(self.s.user, "other")
        self.db.archive(self.s, "same", [HumanMessage(content="本会话")])
        self.db.archive(other, "same", [HumanMessage(content="另一会话")])
        pairs = [(self.s.key, "same")] + [(self.s.key, str(i)) for i in range(800)]
        with patch.object(self.db, "execute", wraps=self.db.execute) as sql:
            self.assertEqual(self.db.evidence(pairs), {pairs[0]: "本会话"})
            self.assertEqual(sql.call_count, 3)
