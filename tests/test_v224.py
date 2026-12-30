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
