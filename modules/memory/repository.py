"""Two physical stores, one record format. ATTACH keeps scope moves transactional."""

import json
import sqlite3
import time
from contextlib import contextmanager
from hashlib import sha256
from threading import RLock
from uuid import uuid4

import config
from shared.identity import owner

lock = RLock()
KINDS = ("profile", "preference", "habit", "fact", "project", "episode")
STATES = ("active", "pending", "completed", "deferred", "archived")
MODES = ("manual", "suggest", "auto")


def enabled(s):
    path = config.DATA_DIR / "users" / owner(s) / "recall.json"
    if not path.exists():
        return True
    value = json.loads(path.read_text("utf8"))["enabled"]
    if type(value) is not bool:
        raise ValueError("invalid memory preference")
    return value


class Repository:
    def __init__(self, session):
        self.local = owner(session)
        self.user = sha256(session.user.encode()).hexdigest()
        self.origin = sha256(
            (str(config.DATA_DIR.resolve()) + self.local).encode()
        ).hexdigest()
        self.keys = {"workspace": self.local, "global": self.user}
        self.tables = {"workspace": "main.records", "global": "shared.records"}

    @contextmanager
    def transaction(self):
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        config.GLOBAL_MEMORY_DIR.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(config.DATA_DIR / "memory.sqlite", timeout=10)
        try:
            db.execute(
                "ATTACH DATABASE ? AS shared",
                (str(config.GLOBAL_MEMORY_DIR / "profiles.sqlite"),),
            )
            with db:
                for table in self.tables.values():
                    db.execute(
                        f"CREATE TABLE IF NOT EXISTS {table}(owner TEXT,id TEXT,body TEXT NOT NULL,PRIMARY KEY(owner,id))"
                    )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS policies(owner TEXT PRIMARY KEY, body TEXT NOT NULL)"
                )
                yield db
        finally:
            db.close()

    def frequencies(self, ids):
        # Retrieval frequency is local even for shared records. Never record queries.
        with self.transaction() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS recall_counts(owner TEXT, id TEXT, hits INTEGER, PRIMARY KEY(owner,id))"
            )
            if ids:
                db.executemany(
                    "INSERT INTO recall_counts VALUES(?,?,1) ON CONFLICT(owner,id) DO UPDATE SET hits=hits+1",
                    [(self.local, key) for key in ids],
                )
                return {}
            return dict(
                db.execute(
                    "SELECT id,hits FROM recall_counts WHERE owner=?", (self.local,)
                )
            )

    def policy(self):
        with self.transaction() as db:
            row = db.execute(
                "SELECT body FROM policies WHERE owner=?", (self.local,)
            ).fetchone()
        policy = json.loads(row[0]) if row else {"mode": "suggest", "shared": True}
        if policy["mode"] not in MODES or type(policy["shared"]) is not bool:
            raise ValueError("invalid memory policy")
        return policy

    def configure(self, mode, shared):
        if mode not in MODES or type(shared) is not bool:
            raise ValueError("invalid memory policy")
        with self.transaction() as db:
            db.execute(
                "INSERT OR REPLACE INTO policies VALUES(?,?)",
                (self.local, json.dumps(dict(mode=mode, shared=shared))),
            )

    def records(self, shared=True):
        with self.transaction() as db:
            return [
                json.loads(body)
                for scope, table in self.tables.items()
                if scope == "workspace" or shared
                for (body,) in db.execute(
                    f"SELECT body FROM {table} WHERE owner=?", (self.keys[scope],)
                )
            ]

    def save(self, record, previous=None):
        scope = record["scope"]
        if (
            scope not in self.tables
            or record["kind"] not in KINDS
            or record["state"] not in STATES
        ):
            raise ValueError("invalid record")
        if scope == "global" and (
            record["kind"] in ("project", "episode") or record.get("review")
        ):
            raise ValueError("workspace only")
        if (
            not 0 <= record["importance"] <= 1
            or not 0 < len(record["content"].strip()) <= 2000
        ):
            raise ValueError("invalid record")
        now = int(time.time())
        item = dict(record, updated=now)
        item.setdefault("created_at", now)
        item.setdefault("id", uuid4().hex)
        item.setdefault("origin", self.origin)
        with self.transaction() as db:
            if previous:
                self._remove(db, previous)
            db.execute(
                f"INSERT INTO {self.tables[scope]} VALUES(?,?,?)",
                (self.keys[scope], item["id"], json.dumps(item, ensure_ascii=False)),
            )
        return item

    def _remove(self, db, item):
        scope = item["scope"]
        if not db.execute(
            f"DELETE FROM {self.tables[scope]} WHERE owner=? AND id=?",
            (self.keys[scope], item["id"]),
        ).rowcount:
            raise ValueError("stale memory")

    def delete(self, item):
        with self.transaction() as db:
            self._remove(db, item)

    def clear_local(self):
        with self.transaction() as db:
            db.execute("DELETE FROM main.records WHERE owner=?", (self.local,))
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='recall_counts'"
            ).fetchone():
                db.execute("DELETE FROM recall_counts WHERE owner=?", (self.local,))


def new_record(content, kind, **fields):
    item = dict(
        content=content,
        kind=kind,
        scope="workspace",
        state="active",
        importance=0.5,
        pinned=False,
        review=False,
        active=True,
        manual=False,
    )
    return {**item, **fields}
