"""只使用临时目录与合成资料，不读取本机配置。"""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from workspace.catalog import Catalog
from workspace.host import Host
from workspace.scanner import sources, validate, walk


class Workspace(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "project"
        self.root.mkdir()
        self.docs = self.base / "notes"
        self.docs.mkdir()
        self.cfg = SimpleNamespace(
            PROJECT_DIR=self.root,
            WORKSPACE_CONFIG_PATH=None,
            DATA_DIR=self.root / "data",
            CHROMA_DIR=self.root / "data" / "vectors",
            DOCS_DIRS=[self.docs],
        )
        self.item = dict(
            name="Docs",
            path=str(self.docs),
            deep=True,
            hidden=True,
            types=["md", "txt"],
            exclude="omit*;temp/*",
        )

    def test_fresh_and_legacy(self):
        self.assertFalse(Host(self.cfg).summary()["items"])
        self.cfg.DATA_DIR.mkdir()
        keep = self.cfg.DATA_DIR / "marker"
        keep.write_text("unchanged")
        (self.root / ".env").write_text("LLM_API_KEY=mock")
        cfg = self.root / "workspace.yaml"
        cfg.write_text("name: demo")
        self.cfg.WORKSPACE_CONFIG_PATH = cfg
        h = Host(self.cfg)
        self.assertEqual(h.summary()["active"], "legacy")
        h.catalog.apply("create", dict(name="Second"))
        self.assertEqual(keep.read_text(), "unchanged")
        self.assertEqual(cfg.read_text(), "name: demo")
        self.assertEqual((self.root / ".env").read_text(), "LLM_API_KEY=mock")
        self.assertNotIn("mock", h.catalog.file.read_text("utf8"))
        with self.assertRaises(ValueError):
            h.check("stale")

    def test_conflict_and_corruption(self):
        cat = Catalog(self.root)
        cat.apply("create", dict(name="A"))
        cat.file.write_bytes(b"{")
        with self.assertRaises(ValueError):
            cat.apply("rename", dict(name="B"))
        with self.assertRaises(json.JSONDecodeError):
            Catalog(self.root)
        self.assertEqual(cat.file.read_bytes(), b"{")

    def test_filters(self):
        for f in (
            "a.md",
            "omit.txt",
            "nested/b.md",
            ".git/test.txt",
            "temp/no.txt",
            "~$temp.md",
            "x.csv",
            ".hidden/a.md",
        ):
            p = self.docs / f
            p.parent.mkdir(exist_ok=True)
            p.write_text("demo")
        m = validate(self.item, [])
        self.assertEqual([k for k, p in walk(m)], ["a.md", "nested/b.md"])
        m.update(deep=False, id="demo", enabled=True)
        self.assertEqual([k for k, p in sources([m], {".md"})], ["mounts/demo/a.md"])
        m["enabled"] = False
        self.assertFalse(list(sources([m], {".md"})))

    def test_model_choices_and_rename(self):
        c = Catalog(self.root)
        c.apply("create", {"name": "one"})
        key = c.data["active"]
        c.apply("models", dict(EMBED="hash", RERANK="none"))
        c.apply("rename", {"name": "renamed"})
        c.apply("create", {"name": "two"})
        self.assertFalse(c.current["models"])
        c.apply("switch", dict(id=key))
        self.assertEqual(c.current["name"], "renamed")
        self.assertEqual(c.current["models"]["EMBED_PROVIDER"], "hash")

    def test_overlaps_and_missing(self):
        cat = Catalog(self.root)
        cat.apply("create", dict(name="one"))
        cat.apply("mount", self.item)
        with self.assertRaises(ValueError):
            cat.apply("mount", self.item)
        with self.assertRaises(ValueError):
            validate(dict(self.item, path=str(self.base)), [self.root])
        with self.assertRaises(OSError):
            validate(dict(self.item, path=str(self.base / "absent")), [])
