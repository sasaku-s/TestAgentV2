"""python -m tests.perf_v230。临时库、散列向量、合成负载，无外部服务。"""

from tests.test_modules import Session, root

# isort: split
import json
import sqlite3
from statistics import median
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage

from agent_core import Limits
from agent_core.context import Context
from agent_core.session import Store
from desktop import conversations
from modules.knowledge import chroma_kb as kb
from modules.memory.repository import Repository, new_record
from modules.memory.retrieval import Recall
from workspace.scanner import snapshot


def elapsed(fn):
    """毫秒中位数，避免把单次调度抖动当作性能收益。"""
    samples = []
    for _ in range(5):
        start = perf_counter()
        fn()
        samples.append((perf_counter() - start) * 1000)
    return round(median(samples), 2)


def chat():
    store = Store(root / "chat.db")
    ctx = Context(store, Limits(), "base", [], None, None, recalls=[Recall()])
    for n, turns in [(0, 10), (100, 50), (1000, 100)]:
        s = Session(str(n), "bench")
        repo = Repository(s)
        with repo.transaction() as db:
            db.executemany(
                "INSERT INTO records VALUES(?,?,?)",
                [
                    (
                        repo.local,
                        str(i),
                        json.dumps(
                            new_record(
                                f"sample {i}",
                                "fact",
                                id=str(i),
                                created_at=1,
                                updated=1,
                            )
                        ),
                    )
                    for i in range(n)
                ],
            )
        for i in range(turns):
            store.archive(
                s, str(i), [HumanMessage(content="hello"), AIMessage(content="hi")]
            )

        def build(s=s):
            ctx.release(s)
            ctx.build(s, [HumanMessage(content="sample 1")], [])

        build()
        with patch.object(sqlite3, "connect", wraps=sqlite3.connect) as c:
            build()
            print(
                "memory",
                n,
                turns,
                sum(str(a.args[0]).endswith("memory.sqlite") for a in c.call_args_list),
            )
        print("build_ms", elapsed(build))
    for i in range(1000):
        s = Session("bench", str(i))
        store.archive(
            s, "id", [HumanMessage(content="question"), AIMessage(content="answer")]
        )
        if i in (99, 999):
            print(
                "titles",
                i + 1,
                elapsed(lambda s=s: conversations(SimpleNamespace(store=store), s)),
            )
    ctx.pool.shutdown()


def desktop_turn():
    """同一个工作区和一百轮合成历史，对比整页刷新与末轮渲染。"""
    import desktop
    from tests.test_modules import Application, Fake

    with Application(Fake(), settings={}, db=root / "desktop.db") as app:
        s = Session("panel", "demo")
        for i in range(100):
            app.agent.store.archive(
                s,
                str(i),
                [HumanMessage(content="问题"), AIMessage(content="**模拟回答**" * 10)],
            )

        def full():
            return desktop.encode(desktop.view(app, s))

        print("full", len(full()), elapsed(full))
        if hasattr(desktop, "latest_turn"):

            def delta():
                return desktop.encode(desktop.latest_turn(app, s, "99"))

            print("delta", len(delta()), elapsed(delta))


def queries():
    """只比较本地固定 SQL，排除外部数据库连接和真实数据。"""
    from modules.database.duckdb_store import DuckDBTableStore

    db = DuckDBTableStore(root / "probe.duckdb")
    db._ensure_db_initialized()
    print("duck_ms", elapsed(lambda: db.query("SELECT 42")))
    if hasattr(db, "close"):
        db.close()


def index():
    folder = root / "files"
    folder.mkdir()
    mount = {
        "path": str(folder.resolve()),
        "enabled": True,
        "deep": True,
        "hidden": True,
        "types": ["md"],
        "id": "mock",
        "exclude": "",
    }
    files = []
    for i in range(5000):
        p = folder / f"{i}.md"
        p.write_text(
            "".join(f"## section{j}\n示例规则 {i} number {j}\n" for j in range(5)),
            "utf8",
        )
        files.append((p.name, p))
        if len(files) in (1000, 5000):
            print("scan", len(files), elapsed(lambda: snapshot([mount])))
    for n in (200, 1000, 2000):
        store = kb.ChromaDocumentStore(root / str(n))
        store.sources = lambda n=n: iter(files[:n])
        stats = store.sync()
        assert stats["total_chunks"] == n * 5, stats
        p = files[n - 1][1]
        p.write_text(p.read_text("utf8") + "changed", "utf8")
        with (
            patch.object(kb, "_tokenize", wraps=kb._tokenize) as t,
            patch.object(kb, "embed_docs", wraps=kb.embed_docs) as e,
        ):
            start = perf_counter()
            assert store.sync()["updated_files"] == 1
            print(
                "delta",
                n * 5,
                t.call_count,
                sum(len(a.args[0]) for a in e.call_args_list),
                round(1000 * (perf_counter() - start), 2),
            )


if __name__ == "__main__":
    chat()
    desktop_turn()
    queries()
    index()
