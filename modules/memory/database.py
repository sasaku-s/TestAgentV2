"""SQLite 连接只属于当前操作。主库、共享库在同一事务内切换记录范围。"""

import sqlite3
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from threading import RLock

import config

lock = RLock()


@lru_cache(maxsize=16)
def _initialize(local: Path, shared: Path):
    local.parent.mkdir(parents=True, exist_ok=True)
    shared.parent.mkdir(parents=True, exist_ok=True)
    with _open(local, shared) as db:
        for schema in ("main", "shared"):
            db.execute(
                f"CREATE TABLE IF NOT EXISTS {schema}.records(owner TEXT,id TEXT,body TEXT NOT NULL,PRIMARY KEY(owner,id))"
            )
            db.execute(f"""CREATE TABLE IF NOT EXISTS {schema}.vectors(
                owner TEXT,id TEXT,model TEXT,digest TEXT,vector BLOB NOT NULL,
                PRIMARY KEY(owner,id,model))""")
            db.execute(
                f"CREATE TABLE IF NOT EXISTS {schema}.revisions(owner TEXT PRIMARY KEY,version INTEGER NOT NULL)"
            )
        db.execute(
            "CREATE TABLE IF NOT EXISTS policies(owner TEXT PRIMARY KEY,body TEXT NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS recall_counts(owner TEXT,id TEXT,hits INTEGER, PRIMARY KEY(owner,id))"
        )
        # 与结构化写入同步提交。中断后仅重放仍待清理的旧库 ID。
        db.execute(
            "CREATE TABLE IF NOT EXISTS legacy_cleanup(owner TEXT,id TEXT, PRIMARY KEY(owner,id))"
        )


@contextmanager
def _open(local, shared):
    db = sqlite3.connect(local, timeout=10)
    try:
        db.execute("ATTACH DATABASE ? AS shared", (str(shared),))
        with db:
            yield db
    finally:
        db.close()


@contextmanager
def transaction():
    local = config.DATA_DIR / "memory.sqlite"
    shared = config.GLOBAL_MEMORY_DIR / "profiles.sqlite"
    with lock:
        if not local.exists() or not shared.exists():
            _initialize.cache_clear()
        _initialize(local, shared)
    with _open(local, shared) as db:
        yield db
