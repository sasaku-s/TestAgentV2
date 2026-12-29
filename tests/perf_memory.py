"""Run from the repository root, using the isolated fixtures from test_modules."""

from tests.test_modules import Session, root

# isort: split
import json
import sqlite3
from types import SimpleNamespace as Obj
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage

from agent_core import Limits, context
from agent_core.session import Store
from management import manage
from modules.memory import retrieval
from modules.memory.repository import Repository, new_record
from modules.memory.store import get_memory_store
from shared.identity import owner


def main():
    s = Session("sample", "bench")
    repo = Repository(s)
    store = get_memory_store()
    store.save(owner(s), "sample old", "fact")
    with repo.transaction() as db:
        db.executemany(
            "INSERT INTO records VALUES(?,?,?)",
            [
                (
                    repo.local,
                    str(i),
                    json.dumps(
                        new_record(
                            f"sample {i}", "fact", id=str(i), created_at=1, updated=1
                        )
                    ),
                )
                for i in range(1000)
            ],
        )
    import shared.embedder as emb

    q = emb.embed_query("sample old")
    with (
        patch.object(
            retrieval, "embed_docs", side_effect=lambda texts: [q] * len(texts)
        ) as encode,
        patch.object(store, "entries", wraps=store.entries) as entries,
        patch.object(sqlite3, "connect", wraps=sqlite3.connect) as conn,
    ):
        for label in ("first", "repeat", "cold ram"):
            if label == "cold ram" and hasattr(retrieval, "_vectors"):
                retrieval._vectors.clear()
            blocks = retrieval.blocks(s, "sample old")
            assert blocks
            if hasattr(repo, "snapshot"):
                assert sum(len(c.args[0]) for c in encode.call_args_list) == (
                    1000 if label == "first" else 0
                )
                assert entries.call_count == 1 and conn.call_count <= 2
            print(
                label,
                "texts",
                sum(len(c.args[0]) for c in encode.call_args_list),
                "entries",
                entries.call_count,
                "connections",
                conn.call_count,
            )
            for mock in (encode, entries, conn):
                mock.reset_mock()
    db = Store(root / "bench.db")
    for i in range(100):
        db.archive(s, str(i), [HumanMessage(content="hello"), AIMessage(content="ok")])

    def manager(s, data):
        return {"items": [dict(thread=s.thread, request=str(i)) for i in range(100)]}

    app = Obj(modules=Obj(services={"memory_manager": manager}), agent=Obj(store=db))
    with patch.object(db, "execute", wraps=db.execute) as sql:
        result = manage("/manage/memory", app, s, {})
        assert all(r["evidence"] == "hello" for r in result["items"])
        if hasattr(db, "evidence"):
            assert sql.call_count == 1
        print("evidence queries", sql.call_count)
    ctx = context.Context(db, Limits(), "prompt", (), None, None)
    with patch.object(
        context, "count_tokens_approximately", wraps=context.count_tokens_approximately
    ) as counter:
        prompt = ctx.build(s, [HumanMessage(content="last")], [])
        assert len(prompt) == 202
        visits = sum(len(c.args[0]) for c in counter.call_args_list)
        if hasattr(ctx, "_history"):
            assert visits < 300
        print("counted messages", visits)
    ctx.pool.shutdown()
    db.conn.close()


if __name__ == "__main__":
    main()
