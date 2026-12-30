"""使用临时文档、模拟模型和模拟套接字验证 v2.2.4 的边界。"""

import io
import json
import socket
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pymupdf as fitz

from tests.test_modules import Fake, Session, root

# isort: split
from agent_core.tools import Registry
from modules.database.duckdb_store import DuckDBTableStore
from modules.knowledge import chroma_kb as kb
from modules.knowledge.loaders import load_document
from modules.knowledge.module import register
from modules.web import webtools as web
from shared.sync import Sync


class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.path = root / self._testMethodName
        self.path.mkdir()

    def test_short_sections(self):
        """标题不能被合并到其他章节，长段尾部也不能丢。"""
        path = self.path / "rule.md"
        path.write_text("## 周期\n每周一次。\n## 期限\n14天。", "utf8")
        chunks = kb.split_sections_to_chunks("制度", load_document(path))
        self.assertEqual([x["section"] for x in chunks], ["周期", "期限"])
        self.assertIn("14天", chunks[1]["text"])
        self.assertIn("结束", kb._recursive_split("a" * 64 + "\n结束", 64, 0)[-1])

    def test_pdf_replacement(self):
        """混合 PDF 报页码，纯无文字 PDF 更新失败后仍可恢复旧内容。"""
        path = self.path / "private.pdf"
        store = kb.ChromaDocumentStore(self.path / "vec")
        store.sources = lambda: iter([(path.name, path)])
        module = SimpleNamespace(sync=store.sync, sync_order=0)
        sync = Sync(SimpleNamespace(items={"knowledge": module}))
        self.addCleanup(sync.close)
        with fitz.open() as doc:
            doc.new_page().insert_text((50, 50), "draft")
            doc.new_page()
            path.write_bytes(doc.tobytes())
        sync.run()
        self.assertEqual(sync.report()["page_warnings"][0]["pages"], [2])
        self.assertNotIn("private", json.dumps(sync.diagnostic()))
        with fitz.open() as doc:
            doc.new_page()
            path.write_bytes(doc.tobytes())
        sync.run()
        self.assertEqual(sync.report()["failures"][0]["reason"], "NoTextLayer")
        self.assertEqual(sync.report()["fallback"], ["knowledge"])
        self.assertIn("draft", store.search("draft")[0]["content"])

    def _open(self, *paths):
        """创建新的存储实例和同步控制器，仅复用临时目录中的持久化索引。"""
        store = kb.ChromaDocumentStore(self.path / "vec")
        store.sources = lambda: iter((path.name, path) for path in paths)
        module = SimpleNamespace(sync=store.sync, sync_order=0)
        sync = Sync(SimpleNamespace(items={"knowledge": module}))
        self.addCleanup(sync.close)
        return store, sync

    def test_table_rollback_is_private(self):
        """替换旧表途中失败时恢复目录和表，错误详情不能进入日志。"""
        path = self.path / "secret.csv"
        path.write_text("year,count\n2023,10\n2024,20\n", "utf8")
        db = DuckDBTableStore(self.path / "test.duckdb")
        db._collect_tabular_files = lambda: [(path.name, path)]
        module = SimpleNamespace(sync=db.sync, sync_order=0)
        sync = Sync(SimpleNamespace(items={"database": module}))
        self.addCleanup(sync.close)
        sync.run()
        original = db.list_tables()
        self.assertTrue(original)
        path.write_text("year,count\n2025,123\n2026,456\n2027,789\n", "utf8")
        with (
            patch(
                "modules.database.duckdb_store._make_table_name",
                side_effect=ValueError("secret-detail"),
            ),
            self.assertNoLogs("rag_agent", level="WARNING"),
        ):
            sync.run()
        self.assertEqual(sync.report()["blocked"], ["database"])
        self.assertNotIn("secret", json.dumps(sync.diagnostic()))
        self.assertEqual(db.list_tables(), original)
        sync.submit(retry=sync.job.id).result(10)
        self.assertEqual(sync.report()["status"], "done")
        self.assertNotEqual(db.list_tables(), original)

    def test_tail_delete_interruption(self):
        """模拟新首块落库后删除尾块失败，普通同步必须主动修复混合版本。"""
        path = self.path / "private.md"
        path.write_text("## 第一节\n旧内容\n## 第二节\n过期条款", "utf8")
        store, sync = self._open(path)
        sync.run()
        self.assertEqual(store.count(), 2)
        path.write_text("## 第一节\n新条款", "utf8")
        with (
            patch.object(
                type(store._get_collection()),
                "delete",
                side_effect=OSError("private-detail"),
            ),
            self.assertNoLogs("rag_agent", level="WARNING"),
        ):
            sync.run()
        self.assertEqual(sync.report()["blocked"], ["knowledge"])
        self.assertNotIn("private", json.dumps(sync.diagnostic()))
        reopened, restarted = self._open(path)
        restarted.run()
        self.assertEqual(restarted.report()["status"], "done")
        self.assertEqual(reopened.count(), 1)
        self.assertIn("新条款", reopened.search("新条款")[0]["content"])
        with patch.object(kb, "embed_docs") as embed:
            self.assertEqual(restarted.run()["knowledge"]["skipped_files"], 1)
            embed.assert_not_called()

    def test_partial_insert_then_retry(self):
        """若新文件只写入了前半，哈希相同也不能按完整文件跳过。"""
        path = self.path / "new.md"
        path.write_text("## 甲\n第一条\n## 乙\n第二条", "utf8")
        store, sync = self._open(path)
        col = store._get_collection()
        upsert = col.upsert

        def interrupted(**kwargs):
            upsert(**{key: value[:1] for key, value in kwargs.items()})
            raise RuntimeError("simulated interruption")

        with patch.object(type(col), "upsert", side_effect=interrupted):
            sync.run()
        self.assertEqual(store.count(), 1)
        self.assertTrue(sync.report()["retryable"])
        reopened, restarted = self._open(path)
        self.assertEqual(restarted.run()["knowledge"]["updated_files"], 1)
        self.assertEqual(reopened.count(), 2)
        # 模拟首块丢失，下一轮不能把残存块当成完整文件。
        col.delete(ids=[path.name + "#c0"])
        self.assertEqual(restarted.run()["knowledge"]["updated_files"], 1)
        self.assertEqual(reopened.count(), 2)

    def test_pdf_warning_replay(self):
        """完整同步、重新打开、局部重试都保留页码，补齐文字后告警消失。"""
        path = self.path / "private.pdf"
        other = self.path / "other.txt"
        other.write_text("初版", "utf8")

        def save_pdf(second):
            with fitz.open() as doc:
                doc.new_page().insert_text((50, 50), "first")
                page = doc.new_page()
                if second:
                    page.insert_text((50, 50), second)
                path.write_bytes(doc.tobytes())

        save_pdf("")
        _, sync = self._open(path, other)
        sync.run()
        store, reopened = self._open(path, other)
        with (
            patch.object(kb, "load_document") as parse,
            patch.object(kb, "embed_docs") as embed,
        ):
            reopened.run()
            parse.assert_not_called()
            embed.assert_not_called()
        self.assertEqual(reopened.report()["status"], "partial")
        self.assertFalse(reopened.report()["retryable"])
        self.assertEqual(reopened.report()["blocked"], [])
        self.assertEqual(reopened.report()["page_warnings"][0]["pages"], [2])
        self.assertIn("检索范围有限", reopened.context(None))
        self.assertNotIn("private", json.dumps(reopened.diagnostic()))
        other.write_text("改版后内容", "utf8")
        with patch.object(kb, "load_document", side_effect=PermissionError()):
            reopened.run()
        reopened.submit(retry=reopened.job.id).result(10)
        self.assertEqual(reopened.report()["pages_without_text"], 1)
        self.assertEqual(reopened.report()["failure_count"], 0)
        save_pdf("now complete")
        reopened.run()
        self.assertEqual(reopened.report()["status"], "done")
        reopened.run()
        self.assertEqual(reopened.report()["page_warnings"], [])
        self.assertEqual(store.count(), 3)

    def test_profile_upgrade(self):
        """旧文件内容不变时也要重切一次，随后恢复增量跳过。"""
        path = self.path / "rules.md"
        path.write_text("## 条款\n保留。", "utf8")
        store = kb.ChromaDocumentStore(self.path / "vec")
        store.sources = lambda: iter([(path.name, path)])
        with patch.object(kb, "CHUNK_PROFILE", "r1:400:60:20"):
            self.assertEqual(store.sync()["updated_files"], 1)
        self.assertEqual(store.sync()["updated_files"], 1)
        self.assertEqual(store.sync()["skipped_files"], 1)

    def test_empty_text(self):
        """主动清空的文本仍应清除过期块。"""
        path = self.path / "a.txt"
        store = kb.ChromaDocumentStore(self.path / "vec")
        store.sources = lambda: iter([(path.name, path)])
        path.write_text("OK", "utf8")
        self.assertEqual(store.sync()["total_chunks"], 1)
        path.write_text("", "utf8")
        self.assertEqual(store.sync()["total_chunks"], 0)

    def test_supplement_lease(self):
        """模拟改写期间同步开始，随后验证可读时补搜受租约保护。"""
        model = Fake()
        module = register(model, {})
        sync = Sync(SimpleNamespace(items={"knowledge": module}))
        self.addCleanup(sync.close)
        tool = sync.bind("knowledge", module.tools[0])
        registry = Registry([tool], SimpleNamespace(turns=lambda *a, **kw: []))

        def run():
            call = {"name": tool.action.name, "args": {"query": "原词"}}
            result = registry.run(
                Session("mock", "read"), "id", call, [SimpleNamespace(content="问题")]
            )
            self.assertTrue(result.ok, result)
            return result.data

        def rewrite(messages):
            self.assertEqual(sync.readers, 0)
            sync.blocked.add("knowledge")
            return SimpleNamespace(text="补充")

        def search(**kw):
            self.assertEqual(sync.readers, 1)
            return []

        with (
            patch("modules.knowledge.tools.get_document_store") as first,
            patch("modules.knowledge.crag.get_document_store") as second,
        ):
            first.return_value.search.side_effect = search
            model.invoke = rewrite
            result = run()
            self.assertIn("supplement_skipped", result)
            self.assertIn("没有找到", result["content"])
            second.assert_not_called()
            sync.blocked.clear()
            model.invoke = Fake().invoke
            second.return_value.search.side_effect = search
            self.assertIn("supplement", run())
            self.assertEqual(sync.readers, 0)


class FetchTests(unittest.TestCase):
    """所有域名和连接均模拟，禁止外部请求。"""

    @staticmethod
    def rows(ip):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 80))]

    def test_direct_connection(self):
        sock = Mock()
        sock.makefile.return_value = io.BytesIO(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 9\r\n\r\n<p>OK</p>"
        )
        with (
            patch.object(
                socket, "getaddrinfo", return_value=self.rows("1.1.1.1")
            ) as dns,
            patch.object(socket, "socket", return_value=sock),
        ):
            self.assertIn("OK", web.fetch_page("http://test.invalid/"))
            dns.assert_called_once()
            sock.connect.assert_called_once_with(("1.1.1.1", 80))
            self.assertIn(b"Host: test.invalid", sock.sendall.call_args.args[0])

    def test_redirect_denied(self):
        sock = Mock()
        sock.makefile.return_value = io.BytesIO(
            b"HTTP/1.1 302 Found\r\nLocation: https://next.invalid/\r\nContent-Length: 0\r\n\r\n"
        )
        with (
            patch.object(
                socket,
                "getaddrinfo",
                side_effect=[self.rows("1.1.1.1"), self.rows("127.0.0.1")],
            ),
            patch.object(socket, "socket", return_value=sock),
        ):
            self.assertEqual(
                web.fetch_page("http://test.invalid/").error, "web_url_rejected"
            )
            self.assertEqual(sock.connect.call_count, 1)

    def test_tls_hostname(self):
        """直连不改变证书要验证的原始域名。"""
        sock = Mock()
        context = web.ssl.create_default_context()
        conn = web._direct(web.http.client.HTTPSConnection)(
            "test.invalid", context=context
        )
        self.addCleanup(conn.close)
        with (
            patch.object(socket, "getaddrinfo", return_value=self.rows("1.1.1.1")),
            patch.object(socket, "socket", return_value=sock),
            patch.object(context, "wrap_socket") as wrap,
        ):
            conn.connect()
            wrap.assert_called_once_with(sock, server_hostname="test.invalid")
            self.assertTrue(context.check_hostname)

    def test_network_errors(self):
        with patch.object(socket, "getaddrinfo", side_effect=socket.gaierror()):
            self.assertEqual(
                web.fetch_page("https://test.invalid").error, "web_dns_failed"
            )
        with (
            patch.object(
                socket,
                "getaddrinfo",
                return_value=self.rows("1.1.1.1") + self.rows("127.0.0.1"),
            ),
            patch.object(socket, "socket") as sock,
        ):
            self.assertEqual(
                web.fetch_page("http://test.invalid").error, "web_url_rejected"
            )
            sock.assert_not_called()
