"""仅使用临时目录、模拟凭据和本机回环地址，测试不发起 API 请求。"""

import tempfile
import unittest
from pathlib import Path

from dotenv import dotenv_values
from shared import onboarding
from shared.model_settings import InvalidSettings


class FirstRun(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / ".env"
        self.values = dict(
            LLM_BASE_URL="http://127.0.0.1:1/v1",
            LLM_MODEL="demo",
            LLM_API_KEY="mock",
            EMBED_PROVIDER="onnx",
            RERANK_PROVIDER="onnx",
        )

    def test_modes(self):
        for mode, rank in [
            ("onnx", "onnx"),
            ("api", "api"),
            ("hash", "none"),
            ("local", "api"),
        ]:
            root = self.root / mode
            data = dict(self.values, EMBED_PROVIDER=mode, RERANK_PROVIDER=rank)
            for key in ("EMBED", "RERANK"):
                data[key + "_API_BASE"] = "http://127.0.0.1:2"
                data[key + "_API_KEY"] = "mock-other"
                data[key + "_MODEL"] = "demo"
            onboarding.create(data, root)
            saved = dotenv_values(root / ".env")
            self.assertEqual(saved["RERANK_PROVIDER"], rank)
            self.assertEqual(saved["EMBED_PROVIDER"], mode)
            self.assertEqual("EMBED_API_KEY" in saved, mode == "api")
            self.assertFalse(onboarding.status(root)["needed"])

    def test_already_exists(self):
        for original in (b"", b"invalid=\xff", b"# local\r\nLLM_API_KEY=mock\r\n"):
            self.path.write_bytes(original)
            self.assertEqual(onboarding.status(self.root), {"needed": False})
            with self.assertRaises(InvalidSettings):
                onboarding.create(self.values, self.root)
            self.assertEqual(self.path.read_bytes(), original)

    def test_created_after_page_open(self):
        self.assertTrue(onboarding.status(self.root, self.root)["needed"])
        self.path.write_bytes(b"my settings")
        with self.assertRaises(InvalidSettings):
            onboarding.create(self.values, self.root)
        self.assertEqual(self.path.read_bytes(), b"my settings")

    def test_invalid(self):
        for changes in (
            dict(LLM_API_KEY=""),
            dict(LLM_BASE_URL="http://external.invalid"),
            dict(EMBED_PROVIDER="api"),
            dict(RERANK_PROVIDER="bad"),
        ):
            with self.assertRaises(InvalidSettings):
                onboarding.create(self.values | changes, self.root)
            self.assertFalse(self.path.exists())

    def test_weights(self):
        p = self.root / onboarding.ONNX["EMBED"]
        p.mkdir()
        for name in ("tokenizer.json", "model_quantized.onnx"):
            (p / name).touch()
        self.assertEqual(
            onboarding.status(self.root, self.root)["onnx"],
            dict(EMBED=True, RERANK=False),
        )
