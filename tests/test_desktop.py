import json
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from tests.test_modules import Application, Fake, only


class BrowserAPI(unittest.TestCase):
    def setUp(self):
        from desktop import LocalServer

        app = Application(
            Fake("**test** <script>alert(1)</script>"), settings=only("web")
        )
        self.addCleanup(app.close)
        self.server = LocalServer(app)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def post(self, path, user="demo", origin=None, **data):
        req = Request(
            self.server.origin + "/" + path,
            data=json.dumps({"thread": "ui", "user": user, **data}).encode(),
            headers={"Origin": origin or self.server.origin, "X-TestAgent": "1"},
        )
        with build_opener(ProxyHandler({})).open(req, timeout=5) as response:
            return response.read()

    def test_diagnostics(self):
        from io import BytesIO
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from zipfile import ZipFile
        from shared import diagnostics as diag

        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            journal = diag.Journal(folder, "desktop")
            with patch.object(diag, "_active", journal):
                secret = "private-key-and-prompt"
                with self.assertRaises(HTTPError) as error:
                    self.post("manage/exports", user=secret, content=secret)
                ref = json.load(error.exception)["error"].split()[-1]
                self.assertRegex(ref, "^[0-9a-f]{12}$")
                diag.record("request", secret, exc=ValueError(secret))
                diag.record("tool_failed", secret, secret)
                (folder / "unrelated.log").write_text(secret)
                with (folder / "desktop.log").open("a") as f:
                    f.write(secret + "\n")
                with self.assertRaises(HTTPError) as denied:
                    self.post("diagnostics", origin="https://invalid.example")
                self.assertEqual(denied.exception.code, 403)
                with ZipFile(BytesIO(self.post("diagnostics"))) as z:
                    self.assertEqual(
                        set(z.namelist()), {"desktop.log", "environment.txt"}
                    )
                    text = z.read("desktop.log").decode()
                    self.assertIn(ref, text)
                    self.assertIn("ValueError", text)
                    self.assertNotIn(secret, text)
                with patch.object(journal, "append", side_effect=PermissionError):
                    self.assertEqual(diag.record("ready"), "")
                    with self.assertRaises(HTTPError) as rejected:
                        self.post("manage/exports")
                    self.assertEqual(rejected.exception.code, 400)

    def test_rotation(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from shared import diagnostics as diag

        with TemporaryDirectory() as tmp:
            journal = diag.Journal(Path(tmp), "worker")
            with (
                patch.object(diag, "_active", journal),
                patch.object(diag, "LIMIT", 150),
            ):
                for _ in range(12):
                    self.assertTrue(diag.record("ready"))
                self.assertEqual(
                    {p.name for p in Path(tmp).iterdir()},
                    {"worker.log", "worker.log.1"},
                )
                self.assertTrue(
                    all(p.stat().st_size <= 150 for p in Path(tmp).iterdir())
                )

    def test_delta(self):
        """增量响应包含同一份安全 HTML、计费指标和稳定导出定位。"""
        before = json.loads(self.post("state", thread="delta-test"))
        events = self.post(
            "chat", thread="delta-test", text="增量", delta=True
        ).splitlines()
        delta = json.loads(events[-1])["delta"]
        full = json.loads(self.post("state", thread="delta-test"))
        self.assertEqual(delta["previous"], before["revision"])
        self.assertEqual(delta["revision"], full["revision"])
        self.assertEqual(before["messages"] + delta["messages"], full["messages"])

    def test_roundtrip(self):
        self.assertIn(b"turn_completed", self.post("chat", text="page test"))
        result = json.loads(self.post("state"))
        self.assertEqual(result["chats"]["ui"], "page test")
        self.assertIn("<strong>test</strong>", result["messages"][-1]["html"])
        self.assertNotIn("<script>", result["messages"][-1]["html"])
        self.assertNotIn("ui", json.loads(self.post("state", user="other"))["chats"])
        self.assertTrue(json.loads(self.post("online", enabled=True))["online"])
        self.post("online", enabled=False)

    def test_stop_wait_then_resume(self):
        """用真实本机 HTTP 流验证等待票据和 checkpoint 恢复。"""
        from unittest.mock import patch

        req = Request(
            self.server.origin + "/chat",
            data=json.dumps({"thread": "retry", "user": "demo", "text": "go"}).encode(),
            headers={"Origin": self.server.origin, "X-TestAgent": "1"},
        )
        with (
            patch.object(Fake, "stream", side_effect=TimeoutError()),
            patch("agent_core.retry.delay_for", return_value=10),
            build_opener(ProxyHandler({})).open(req, timeout=5) as response,
        ):
            events = []
            for line in response:
                event = json.loads(line)
                events.append(event)
                if event["kind"] == "request_wait":
                    ticket = event["ticket"]
                    self.assertFalse(
                        json.loads(
                            self.post("cancel-wait", thread="other", ticket=ticket)
                        )["cancelled"]
                    )
                    self.assertTrue(
                        json.loads(
                            self.post("cancel-wait", thread="retry", ticket=ticket)
                        )["cancelled"]
                    )
            self.assertEqual(events[-1]["error"], "cancelled")
        self.assertIn(b"turn_completed", self.post("retry", thread="retry"))
        self.assertFalse(json.loads(self.post("state", thread="retry"))["active"])

    def test_origin(self):
        with self.assertRaises(HTTPError) as caught:
            self.post("state", origin="https://invalid.example")
        self.assertEqual(caught.exception.code, 403)
