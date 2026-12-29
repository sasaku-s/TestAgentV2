"""Offline export regression. Import the isolated fixture before application modules."""

import unittest
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from tests.test_modules import Application, Fake, Session, only, root

# isort: split
from config import DATA_DIR
from desktop import view
from management import InvalidSettings, manage
from modules.export.catalog import Catalog
from shared.identity import owner

BODY = "# 示例\n\n|标题|数据|\n|---|---|\n|项目|123|\n\n```py\nprint(123)\n```\n"


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.assertEqual(DATA_DIR.resolve(), (root / "data").resolve())
        self.s = Session(self._testMethodName, "thread")
        self.fast = Fake()
        self.app = Application(
            Fake(BODY, "另一个回答"), fast=self.fast, settings=only("export")
        )
        self.addCleanup(self.app.__exit__, None, None, None)
        for rid in ("one", "two"):
            list(self.app.agent.stream(self.s, "问", request_id=rid))
        self.loc = view(self.app, self.s)["messages"][1]["locator"]
        self.cat = Catalog(owner(self.s))

    def call(self, op="generate", **data):
        return manage(
            "/manage/exports", self.app, self.s, {**self.loc, "op": op, **data}
        )

    def test_formats(self):
        with patch.object(self.fast, "invoke", wraps=self.fast.invoke) as model:
            for fmt in ("md", "docx", "pdf"):
                item = self.call(format=fmt)
                text = self.call("preview", id=item["id"])["text"]
                self.assertIn("123", text)
                if fmt == "md":
                    self.assertEqual(text, BODY)
            model.assert_not_called()
            with self.assertRaises(InvalidSettings):
                self.call(mode="smart")
            item = self.call(mode="smart", confirm=True, format="md")
            model.assert_called_once()
            self.assertEqual(model.call_args.args[0][1].content, BODY)
            self.assertIn("蓝杉仓库", self.call("preview", id=item["id"])["text"])

    def test_scope(self):
        with self.assertRaises(InvalidSettings):
            self.call(message_index=0)
        with self.assertRaises(InvalidSettings):
            manage(
                "/manage/exports",
                self.app,
                Session("other", "thread"),
                dict(self.loc, op="generate"),
            )
        item = self.call(format="md")
        with self.assertRaises(InvalidSettings):
            manage(
                "/manage/exports",
                self.app,
                Session("other", "thread"),
                dict(op="preview", id=item["id"]),
            )

    def test_legacy(self):
        self.cat.prepare()
        p = self.cat.folder / "旧文件.md"
        p.write_bytes(BODY.encode())
        old = self.call("list")["items"][0]
        self.assertEqual(old["mode"], "legacy")
        new = self.call("convert", id=old["id"], format="docx")
        with self.assertRaises(InvalidSettings):
            self.call("rename", id=new["id"], title="../demo")
        ids = [old["id"], new["id"]]
        self.assertEqual(len(ZipFile(BytesIO(self.cat.batch(ids))).namelist()), 2)
        with self.assertRaises(InvalidSettings):
            self.call("delete", ids=ids)
        self.assertEqual(p.read_bytes(), BODY.encode())
        self.assertEqual(self.call("delete", ids=ids, confirm=True)["items"], [])

    def test_recovery(self):
        key = self.call(format="md")["id"]
        with (
            patch.object(Catalog, "_finish", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.call("rename", id=key, title="恢复")
        self.assertEqual(self.call("list")["items"][0]["filename"], "恢复.md")
        self.assertEqual(self.call("preview", id=key)["text"], BODY)

    def test_busy_cancel(self):
        item = self.call(format="md")
        with (
            patch("modules.export.catalog._move", side_effect=PermissionError),
            self.assertRaises(InvalidSettings),
        ):
            self.call("rename", id=item["id"], title="占用")
        self.assertEqual(self.cat.items()[0]["filename"], item["filename"])

    def test_custom(self):
        item = self.call(
            format="md", title="报告", options={"date": True, "source": True}
        )
        text = self.call("preview", id=item["id"])["text"]
        self.assertTrue(text.startswith("# 报告\n\n" + BODY))
        self.assertIn("来源对话 thread", text)
        other = self.call(format="md", title="报告")
        self.assertNotEqual(other["filename"], item["filename"])
        self.call("rename", id=other["id"], title="同名")
        with self.assertRaises(InvalidSettings):
            self.call("rename", id=item["id"], title="同名")
        self.assertEqual(len(self.cat.items()), 2)

    def test_replaced(self):
        item = self.call(format="md")
        path = self.cat.folder / item["filename"]
        path.write_bytes(b"replacement")
        with self.assertRaises(InvalidSettings):
            self.call("delete", ids=[item["id"]], confirm=True)
        self.assertEqual(path.read_bytes(), b"replacement")
        self.assertEqual(self.cat.items()[0]["mode"], "legacy")

    def test_download_routes(self):
        import json
        from threading import Thread
        from urllib.request import ProxyHandler, Request, build_opener

        from desktop import LocalServer

        with LocalServer(self.app) as server:
            worker = Thread(target=server.serve_forever)
            worker.start()

            def post(path, **data):
                raw = json.dumps(
                    dict(data, user=self.s.user, thread=self.s.thread)
                ).encode()
                req = Request(
                    server.origin + path,
                    data=raw,
                    headers={"Origin": server.origin, "X-TestAgent": "1"},
                )
                with build_opener(ProxyHandler({})).open(req, timeout=10) as response:
                    return response.read()

            try:
                item = json.loads(
                    post("/manage/exports", op="generate", format="md", **self.loc)
                )
                self.assertEqual(
                    post("/download", name=item["filename"]), BODY.encode()
                )
                archive = post("/manage/file-zip", ids=[item["id"]])
                with ZipFile(BytesIO(archive)) as z:
                    self.assertEqual(z.read(item["filename"]), BODY.encode())
            finally:
                server.shutdown()
                worker.join()

    def test_interrupted_publish(self):
        with (
            patch.object(Catalog, "_finish", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.call(format="md")
        (item,) = self.cat.items()
        self.assertEqual(self.call("preview", id=item["id"])["text"], BODY)
        with (
            patch.object(Catalog, "_finish", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.call("delete", ids=[item["id"]], confirm=True)
        self.assertEqual(self.cat.items(), [])

    def test_natural_language(self):
        s = Session("mock_export", "natural")
        model = Fake(
            ("export_document_tool", dict(title="模拟", content=BODY, fmt="md")),
            "已完成",
        )
        with Application(model, settings=only("export")) as app:
            list(app.agent.stream(s, "请导出为 Markdown", request_id="natural"))
            (item,) = Catalog(owner(s)).items()
            self.assertEqual(item["source"]["request"], "natural")
            messages = view(app, s)["messages"]
            self.assertEqual(messages[-1]["locator"]["message_index"], 3)
