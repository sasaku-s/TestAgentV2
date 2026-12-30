"""Offline index lifecycle and read isolation tests."""

import json
import unittest
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch
from tests.test_modules import Application, Fake, Session, only, root

# isort: split
from config import DATA_DIR
from shared.sync import Sync, IndexUnavailable
from shared import index_progress as progress
from modules.knowledge import chroma_kb as kb
from modules.database.duckdb_store import DuckDBTableStore


class IndexTests(unittest.TestCase):
    def setUp(self):
        self.assertEqual(DATA_DIR.resolve(), (root / "data").resolve())
        self.path = root / self._testMethodName
        self.path.mkdir()

    def create(self, fn, kind="knowledge"):
        sync = Sync(
            SimpleNamespace(items={kind: SimpleNamespace(sync=fn, sync_order=0)})
        )
        self.addCleanup(sync.close)
        return sync

    def test_chat_and_cancel(self):
        entered, release = Event(), Event()

        def run():
            entered.set()
            release.wait(5)
            progress.tick("write")
            return {}

        model = Fake("你好")
        with Application(model, settings=only("knowledge")) as app:
            app.modules.items["knowledge"].sync = run
            task = app.index.start()
            try:
                self.assertTrue(entered.wait(2))
                self.assertIsNone(app.index.submit())
                with self.assertRaises(IndexUnavailable), app.index.edit_sources():
                    self.fail("同步期间不允许先改文件再报错")
                self.assertFalse(app.index.cancel("old"))
                events = list(app.agent.stream(Session("mock", "running"), "hello"))
                self.assertEqual(events[-1].kind, "turn_completed")
                self.assertFalse(model.names)
                self.assertIn("索引暂不可用", str(model.prompts[0]))
                with self.assertRaises(IndexUnavailable), app.index.read({"knowledge"}):
                    pass
                app.index.job.progress -= 130
                self.assertTrue(app.index.report()["stalled"])
                self.assertTrue(app.index.cancel(app.index.report()["job"]))
            finally:
                release.set()
            task.result(5)
            self.assertEqual(app.index.report()["status"], "cancelled")

    def test_document_retry(self):
        store = kb.ChromaDocumentStore(self.path / "vec")
        files = [(name, self.path / name) for name in ("one.txt", "private.txt")]
        for name, path in files:
            path.write_text(
                "模拟资料，用来检查增量同步是否跳过已经成功的文件。" * 5 + name, "utf8"
            )
        store.sources = lambda: iter(files)
        sync = self.create(store.sync)
        sync.run()
        self.assertEqual(sync.state["status"], "done", sync.report())
        files[1][1].write_text("更新后的文档内容与原始长度不同。" * 6, "utf8")
        with patch.object(kb, "load_document", side_effect=PermissionError("secret")):
            sync.run()
        report = sync.report()
        self.assertEqual(report["fallback"], ["knowledge"])
        self.assertNotIn("private", json.dumps(sync.diagnostic()))
        self.assertTrue(report["retryable"])
        with patch.object(kb, "load_document", wraps=kb.load_document) as load:
            sync.submit(retry=report["job"]).result(8)
            load.assert_called_once_with(files[1][1])
        self.assertEqual(sync.state["status"], "done")
        self.assertEqual(sync.report()["processed_files"], 1)
        self.assertGreater(sync.report()["embedded_chunks"], 0)

    def test_database_retry(self):
        db = DuckDBTableStore(self.path / "test.duckdb")
        files = [(n, self.path / n) for n in ("ok.csv", "retry.csv")]
        for _, path in files:
            path.write_text("year,count\n2023,2\n2024,5\n", "utf8")
        db._collect_tabular_files = lambda: files
        sync = self.create(db.sync, "database")
        parse = db._parse_file_sheets

        def fail(path):
            if path == files[1][1]:
                raise ValueError
            return parse(path)

        with patch.object(db, "_parse_file_sheets", side_effect=fail):
            sync.run()
        self.assertEqual(sync.report()["blocked"], ["database"])
        with patch.object(db, "_parse_file_sheets", wraps=parse) as read:
            sync.submit(retry=sync.report()["job"]).result(5)
            read.assert_called_once_with(files[1][1])
        self.assertEqual(sync.report()["status"], "done")

    def test_batch_wait(self):
        from shared import embedder

        def post(client, url, headers, payload, **kw):
            kw["emit"](
                SimpleNamespace(
                    kind="request_wait",
                    data=dict(reason="rate_limit", seconds=1, attempt=1, maximum=3),
                )
            )
            self.assertEqual(sync.report()["waits"][0]["reason"], "rate_limit")
            kw["emit"](SimpleNamespace(kind="wait_finished"))
            return {"data": [{"index": 0, "embedding": [1.0]}]}

        def run():
            progress.vectors(embedder._embed_via_api, ["a", "b"])
            return {}

        sync = self.create(run)
        with patch.multiple(
            embedder,
            post_json=post,
            EMBED_BATCH_SIZE=1,
            EMBED_MAX_CONCURRENCY=2,
            EMBED_API_BASE="https://offline.invalid",
            EMBED_API_KEY="fake",
        ):
            sync.run()
        data = sync.report()
        self.assertEqual(data["retries"], 2)
        self.assertEqual(data["waits"], [])
        self.assertEqual(data["embedded_chunks"], 2)

    def test_missing_mount(self):
        sync = self.create(lambda: {})
        with patch(
            "workspace.runtime.profile",
            {"mounts": [{"enabled": True, "path": str(self.path / "absent")}]},
        ):
            sync.run()
        report = sync.diagnostic()
        self.assertEqual(report["issues"][0]["reason"], "missing")
        self.assertFalse(report["retryable"])
        self.assertEqual(report["blocked"], ["knowledge"])

    def test_failed_retry_does_not_remove_other_files(self):
        store = kb.ChromaDocumentStore(self.path / "vec")
        files = [(name, self.path / name) for name in ("old.txt", "broken.txt")]
        for _, path in files:
            path.write_text("足够长的文档内容用于验证失败重试边界。" * 6, "utf8")
        store.sources = lambda: iter(files)
        sync = self.create(store.sync)
        sync.run()
        before = store.count()
        files[1][1].write_text("新的文档内容用于验证失败重试边界。" * 9, "utf8")
        with patch.object(kb, "load_document", side_effect=PermissionError()):
            sync.run()
        files.pop(0)
        sync.submit(retry=sync.job.id).result(8)
        self.assertEqual(sync.report()["issues"][0]["reason"], "reconcile")
        self.assertEqual(store.count(), before)
        self.assertFalse(sync.report()["retryable"])

    def test_cancel_before_publish(self):
        store = kb.ChromaDocumentStore(self.path / "vec")
        path = self.path / "cancel.txt"
        path.write_text("支持协作取消的模拟知识库文件。" * 8, "utf8")
        store.sources = lambda: iter([("cancel.txt", path)])
        sync = self.create(store.sync)

        def cancel(docs):
            sync.cancel(sync.job.id)
            return [[1]] * len(docs)

        with patch.object(kb, "embed_docs", side_effect=cancel):
            sync.run()
        self.assertEqual(sync.report()["status"], "cancelled")
        self.assertEqual(store.count(), 0)
        sync.run()
        self.assertGreater(store.count(), 0)
