import json
import sqlite3
import threading
import weakref
from dataclasses import dataclass
from pathlib import Path

from langchain_core.messages import messages_from_dict, messages_to_dict
from langgraph.checkpoint.sqlite import SqliteSaver


@dataclass(frozen=True)
class Session:
    user: str
    thread: str
    workspace: str = "default"

    def __post_init__(self):
        if not all(
            isinstance(x, str) and x.strip()
            for x in (self.workspace, self.user, self.thread)
        ):
            raise ValueError("empty session field")

    @property
    def owner(self):
        return json.dumps([self.workspace, self.user])

    @property
    def key(self):
        return json.dumps([self.workspace, self.user, self.thread])


_locks = weakref.WeakValueDictionary()
_guard = threading.Lock()


def thread_lock(key):
    with _guard:
        return _locks.setdefault(key, threading.Lock())


class Store:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = self.connect()
        self.saver = SqliteSaver(self.conn)
        self.conn.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS turns(seq INTEGER PRIMARY KEY, sid TEXT, rid TEXT, body TEXT, UNIQUE(sid,rid));
        CREATE TABLE IF NOT EXISTS notes(owner TEXT, k TEXT, v TEXT, PRIMARY KEY(owner,k));
        CREATE TABLE IF NOT EXISTS summaries(sid TEXT PRIMARY KEY, upto INTEGER, body TEXT);
        CREATE TABLE IF NOT EXISTS effects(k TEXT PRIMARY KEY, result TEXT);
        """)

    def connect(self):
        return sqlite3.connect(
            self.path, timeout=20, check_same_thread=False, isolation_level=None
        )

    def execute(self, sql, args=()):
        db = self.connect()
        try:
            cur = db.execute(sql, args)
            return cur.fetchall() if cur.description else cur.rowcount
        finally:
            db.close()

    def evidence(self, pairs):
        """只查指定的 (会话, 请求) 组合。批量取第一条消息，避免读取整轮工具正文。"""
        keys = list(dict.fromkeys(pairs))
        result = {}
        for start in range(0, len(keys), 400):
            batch = keys[start : start + 400]
            values = ",".join("(?,?)" for _ in batch)
            rows = self.execute(
                f"""WITH wanted(sid,rid) AS (VALUES {values})
                SELECT t.sid,t.rid,json_extract(t.body,'$[0].data.content')
                FROM wanted w JOIN turns t ON t.sid=w.sid AND t.rid=w.rid""",
                tuple(value for pair in batch for value in pair),
            )
            for sid, rid, content in rows:
                result[sid, rid] = str(content)[:800]
        return result

    def archive(self, s, rid, messages):
        self.execute(
            "INSERT OR IGNORE INTO turns(sid,rid,body) VALUES(?,?,?)",
            (s.key, rid, json.dumps(messages_to_dict(messages), ensure_ascii=False)),
        )

    def turns(self, s, after=0, limit=-1):
        rows = self.execute(
            "SELECT seq,body FROM turns WHERE sid=? AND seq>? ORDER BY seq DESC LIMIT ?",
            (s.key, after, limit),
        )
        return [(i, messages_from_dict(json.loads(body))) for i, body in reversed(rows)]

    def summary(self, s):
        return (
            self.execute("SELECT upto,body FROM summaries WHERE sid=?", (s.key,))
            or [(0, "")]
        )[0]

    def save_summary(self, s, base, upto, body):
        if base:
            return self.execute(
                "UPDATE summaries SET upto=?,body=? WHERE sid=? AND upto=?",
                (upto, body, s.key, base),
            )
        return self.execute(
            "INSERT OR IGNORE INTO summaries VALUES(?,?,?)", (s.key, upto, body)
        )

    def recent(self, s, after):
        db = self.connect()
        try:
            for i, body in db.execute(
                "SELECT seq,body FROM turns WHERE sid=? AND seq>? ORDER BY seq DESC",
                (s.key, after),
            ):
                yield i, messages_from_dict(json.loads(body))
        finally:
            db.close()
