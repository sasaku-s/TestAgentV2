"""Two physical stores, one record format. ATTACH keeps scope moves transactional."""

import json
import time
from hashlib import sha256
from uuid import uuid4

import config
from shared.identity import owner

from .database import transaction
from .schemas import KINDS, MAX_CONTENT, MODES, STATES, MemoryRecord
from .schemas import new_record as new_record
from .vector_cache import read_cache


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

    transaction = staticmethod(transaction)

    def _bump(self, db, scope):
        table = "main" if scope == "workspace" else "shared"
        db.execute(
            f"INSERT INTO {table}.revisions VALUES(?,1) ON CONFLICT(owner) DO UPDATE SET version=version+1",
            (self.keys[scope],),
        )

    def changed(self):
        """兼容 Chroma 与 recall.json 写入，哪个用户变化就只失效该用户的本区缓存。"""
        with self.transaction() as db:
            self._bump(db, "workspace")

    def _revision(self, db):
        return db.execute(
            """SELECT
            COALESCE((SELECT version FROM main.revisions WHERE owner=?),0),
            COALESCE((SELECT version FROM shared.revisions WHERE owner=?),0)""",
            (self.local, self.user),
        ).fetchone()

    def revision(self):
        with self.transaction() as db:
            return self._revision(db)

    def _policy(self, db):
        row = db.execute(
            "SELECT body FROM policies WHERE owner=?", (self.local,)
        ).fetchone()
        policy = json.loads(row[0]) if row else {"mode": "suggest", "shared": True}
        if policy["mode"] not in MODES or type(policy["shared"]) is not bool:
            raise ValueError("invalid memory policy")
        return policy

    def policy(self):
        with self.transaction() as db:
            return self._policy(db)

    def configure(self, mode, shared):
        if mode not in MODES or type(shared) is not bool:
            raise ValueError("invalid memory policy")
        with self.transaction() as db:
            db.execute(
                "INSERT OR REPLACE INTO policies VALUES(?,?)",
                (self.local, json.dumps({"mode": mode, "shared": shared})),
            )
            self._bump(db, "workspace")

    def _rows(self, db, shared, ids=None):
        for scope, table in self.tables.items():
            if scope == "global" and not shared:
                continue
            sql = f"SELECT body FROM {table} WHERE owner=?"
            params = [self.keys[scope]]
            if ids is not None:
                sql += " AND id IN (SELECT value FROM json_each(?))"
                params.append(json.dumps(ids))
            for (body,) in db.execute(sql, params):
                yield json.loads(body)

    def records(self, shared=True, ids=None):
        with self.transaction() as db:
            return list(self._rows(db, shared, ids))

    def snapshot(self):
        """只在取快照时保留读事务，不跨越外部向量请求。"""
        with self.transaction() as db:
            db.execute("BEGIN")
            version = self._revision(db)
            shared = self._policy(db)["shared"]
            rows = [
                r
                for r in self._rows(db, shared)
                if r["active"] and not r["review"] and r["state"] != "archived"
            ]
            counts = dict(
                db.execute(
                    "SELECT id,hits FROM recall_counts WHERE owner=?", (self.local,)
                )
            )
            pending = self._pending(db)
            return version, rows, counts, pending, read_cache(db, self.keys, shared)

    def finish_recall(self, version, ids, vectors):
        """慢查询返回后核对版本。期间若有编辑，不写回过期向量或使用次数。"""
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE" if ids or vectors else "BEGIN")
            if self._revision(db) != version:
                return False
            if ids:
                db.executemany(
                    "INSERT INTO recall_counts VALUES(?,?,1) ON CONFLICT(owner,id) DO UPDATE SET hits=hits+1",
                    [(self.local, key) for key in ids],
                )
            for scope, values in vectors.items():
                schema = "main" if scope == "workspace" else "shared"
                db.executemany(
                    f"INSERT OR REPLACE INTO {schema}.vectors VALUES(?,?,?,?,?)", values
                )
            return True

    def _pending(self, db):
        return [
            key
            for (key,) in db.execute(
                "SELECT id FROM legacy_cleanup WHERE owner=?", (self.local,)
            )
        ]

    def recover(self, store, ids=None):
        """删除按用户及稳定 ID 限定，可在清理成功、日志尚未清除时安全重试。"""
        if ids is None:
            with self.transaction() as db:
                ids = self._pending(db)
        if ids:
            store.delete_ids(self.local, ids)
            with self.transaction() as db:
                db.executemany(
                    "DELETE FROM legacy_cleanup WHERE owner=? AND id=?",
                    [(self.local, key) for key in ids],
                )

    def save(self, record: MemoryRecord, previous=None, *, legacy=False):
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
            or not 0 < len(record["content"].strip()) <= MAX_CONTENT
        ):
            raise ValueError("invalid record")
        now = int(time.time())
        item = dict(record, updated=now)
        item.setdefault("created_at", now)
        item.setdefault("id", uuid4().hex)
        item.setdefault("origin", self.origin)
        with self.transaction() as db:
            if previous:
                self._remove(
                    db,
                    previous,
                    keep_vector=(
                        previous["scope"] == scope
                        and previous["content"] == item["content"]
                    ),
                )
            db.execute(
                f"INSERT INTO {self.tables[scope]} VALUES(?,?,?)",
                (self.keys[scope], item["id"], json.dumps(item, ensure_ascii=False)),
            )
            self._bump(db, scope)
            if legacy:
                db.execute(
                    "INSERT OR IGNORE INTO legacy_cleanup VALUES(?,?)",
                    (self.local, item["id"]),
                )
                self._bump(db, "workspace")
        return item

    def _remove(self, db, item, *, keep_vector=False):
        scope = item["scope"]
        if not db.execute(
            f"DELETE FROM {self.tables[scope]} WHERE owner=? AND id=?",
            (self.keys[scope], item["id"]),
        ).rowcount:
            raise ValueError("stale memory")
        table = "main" if scope == "workspace" else "shared"
        # 改重要度、置顶或暂停时正文未变，复用已生成的向量。
        if not keep_vector:
            db.execute(
                f"DELETE FROM {table}.vectors WHERE owner=? AND id=?",
                (self.keys[scope], item["id"]),
            )
        self._bump(db, scope)

    def delete(self, item):
        with self.transaction() as db:
            self._remove(db, item)
            db.execute(
                "DELETE FROM recall_counts WHERE owner=? AND id=?",
                (self.local, item["id"]),
            )

    def clear_local(self, legacy_ids=()):
        with self.transaction() as db:
            for table in ("records", "vectors", "recall_counts"):
                db.execute(f"DELETE FROM main.{table} WHERE owner=?", (self.local,))
            db.executemany(
                "INSERT OR IGNORE INTO legacy_cleanup VALUES(?,?)",
                [(self.local, k) for k in legacy_ids],
            )
            self._bump(db, "workspace")
