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

    def test_roundtrip(self):
        self.assertIn(b"turn_completed", self.post("chat", text="page test"))
        result = json.loads(self.post("state"))
        self.assertEqual(result["chats"]["ui"], "page test")
        self.assertIn("<strong>test</strong>", result["messages"][-1]["html"])
        self.assertNotIn("<script>", result["messages"][-1]["html"])
        self.assertNotIn("ui", json.loads(self.post("state", user="other"))["chats"])
        self.assertTrue(json.loads(self.post("online", enabled=True))["online"])
        self.post("online", enabled=False)

    def test_origin(self):
        with self.assertRaises(HTTPError) as caught:
            self.post("state", origin="https://invalid.example")
        self.assertEqual(caught.exception.code, 403)
