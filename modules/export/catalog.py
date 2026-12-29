"""每个 owner 一个索引。索引记录来源和原始 Markdown，文件操作只接受在册 ID。"""

import json
import os
import sqlite3
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import RLock
from uuid import uuid4
from weakref import WeakValueDictionary
from zipfile import ZIP_DEFLATED, ZipFile

from config import DATA_DIR

EXPORT_FORMATS = {"md", "docx", "pdf"}


def user_export_dir(user_id):
    return DATA_DIR / "users" / user_id / "exports"


_guard = RLock()
_locks = WeakValueDictionary()
MAX_ZIP_BYTES = 128 * 1024 * 1024


class FileError(ValueError):
    """可直接展示的错误，不包含绝对路径或文档正文。"""


def _digest(path):
    result = sha256()
    with path.open("rb") as f:
        for part in iter(lambda: f.read(65536), b""):
            result.update(part)
    return result.hexdigest()


def _move(src, dst):
    # 在同一卷发布，目标已存在时禁止覆盖。Unix 用硬链接保证排他创建。
    if os.name == "nt":
        src.rename(dst)
    else:
        os.link(src, dst)
        src.unlink()


class Catalog:
    def __init__(self, uid):
        # 同一用户的目录变更串行，不阻塞其他用户，也不永久保留历史用户的锁。
        with _guard:
            self.lock = _locks.setdefault(uid, RLock())
        self.folder = user_export_dir(uid)
        self.index = self.folder.parent / "export_index.sqlite"

    def _path(self, name):
        if not name or Path(name).name != name or name in (".", "..") or ":" in name:
            raise FileError("无效文件名")
        p = self.folder / name
        if p.is_symlink() or getattr(p, "is_junction", lambda: False)():
            raise FileError("不支持链接文件")
        return p

    def prepare(self):
        with self.lock:
            if (
                self.folder.is_symlink()
                or self.folder.parent.is_symlink()
                or self.index.is_symlink()
            ):
                raise FileError("导出目录不可用")
            self.folder.mkdir(parents=True, exist_ok=True)
            if (
                self.folder.resolve()
                != self.folder.parent.parent.resolve()
                / self.folder.parent.name
                / "exports"
            ):
                raise FileError("导出目录不可用")

    @contextmanager
    def session(self):
        with self.lock:
            self.prepare()
            db = sqlite3.connect(self.index, timeout=10)
            db.row_factory = sqlite3.Row
            try:
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS files(
                        id TEXT PRIMARY KEY, name TEXT UNIQUE, meta TEXT NOT NULL,
                        body TEXT, size INTEGER, stamp INTEGER);
                    CREATE TABLE IF NOT EXISTS pending(
                        id TEXT PRIMARY KEY, op TEXT, src TEXT, dst TEXT, digest TEXT,
                        meta TEXT, body TEXT);
                """)
                for job in db.execute("SELECT * FROM pending").fetchall():
                    self._finish(db, job)
                self._sync(db)
                yield db
            finally:
                db.close()

    def _sync(self, db):
        """旧文件按现有名称登记。外部替换过的文件不能沿用原回答的正文或来源。"""
        known = {
            r["name"]: r for r in db.execute("SELECT id,name,size,stamp FROM files")
        }
        with db:
            for p in self.folder.iterdir():
                if (
                    p.suffix[1:].lower() not in EXPORT_FORMATS
                    or p.is_symlink()
                    or not p.is_file()
                ):
                    continue
                st = p.stat()
                old = known.pop(p.name, None)
                if old and (old["size"], old["stamp"]) == (st.st_size, st.st_mtime_ns):
                    continue
                meta = dict(
                    title=p.stem, created=st.st_mtime, mode="legacy", chars=None
                )
                db.execute(
                    "INSERT OR REPLACE INTO files VALUES(?,?,?,?,?,?)",
                    (
                        uuid4().hex,
                        p.name,
                        json.dumps(meta),
                        None,
                        st.st_size,
                        st.st_mtime_ns,
                    ),
                )
            db.executemany(
                "DELETE FROM files WHERE id=?", [(r["id"],) for r in known.values()]
            )

    def _finish(self, db, job):
        """日志先提交，再移动文件，最后原子更新索引。重放时用摘要避免误删同名替换件。"""
        src = self._path(job["src"])
        dst = self._path(job["dst"]) if job["dst"] else None
        if src.exists() and _digest(src) != job["digest"]:
            raise FileError("文件已被外部修改，已停止恢复，请核对导出目录。")
        if dst is None:
            src.unlink(missing_ok=True)
        elif dst.exists():
            if src.exists() and not src.samefile(dst):
                raise FileError("同名文件已存在，请移走冲突文件后重试。")
            if _digest(dst) != job["digest"]:
                raise FileError("文件与恢复记录不一致，请核对目录。")
            src.unlink(missing_ok=True)
        elif src.exists():
            _move(src, dst)
        else:
            raise FileError("待恢复的文档缺失，请核对导出目录。")
        with db:
            if dst is None:
                db.execute("DELETE FROM files WHERE id=?", (job["id"],))
            else:
                st = dst.stat()
                db.execute(
                    "INSERT OR REPLACE INTO files VALUES(?,?,?,?,?,?)",
                    (
                        job["id"],
                        dst.name,
                        job["meta"],
                        job["body"],
                        st.st_size,
                        st.st_mtime_ns,
                    ),
                )
            db.execute("DELETE FROM pending WHERE id=?", (job["id"],))

    def _queue(self, db, jobs):
        with db:
            db.executemany(
                "INSERT INTO pending VALUES(:id,:op,:src,:dst,:digest,:meta,:body)",
                jobs,
            )
        for i, job in enumerate(jobs):
            try:
                self._finish(db, job)
            except PermissionError as exc:
                # 文件仍在原位时取消尚未执行的请求。不能在用户关闭 Word 后偷偷继续删除。
                if job["op"] != "create" and self._path(job["src"]).exists():
                    with db:
                        db.executemany(
                            "DELETE FROM pending WHERE id=?",
                            [(j["id"],) for j in jobs[i:]],
                        )
                    raise FileError(
                        f"文件被占用或权限不足。已处理 {i} 项，请刷新后重试。"
                    ) from exc
                raise

    def publish(self, temp, name, meta, body):
        key = uuid4().hex
        with self.session() as db:
            if self._path(name).exists():
                raise FileError("文件名冲突，请重试。")
            job = dict(
                id=key,
                op="create",
                src=temp.name,
                dst=name,
                digest=_digest(temp),
                meta=json.dumps(meta, ensure_ascii=False),
                body=body,
            )
            self._queue(db, [job])
        return key

    def items(self):
        with self.session() as db:
            result = []
            for r in db.execute("SELECT id,name,meta,size FROM files"):
                result.append(
                    dict(
                        json.loads(r["meta"]),
                        id=r["id"],
                        filename=r["name"],
                        size=r["size"],
                        format=Path(r["name"]).suffix[1:].lower(),
                    )
                )
            return sorted(result, key=lambda x: x["created"], reverse=True)

    @staticmethod
    def _get(db, key):
        record = db.execute("SELECT * FROM files WHERE id=?", (key,)).fetchone()
        if not record:
            raise FileError("文件已变更，请刷新文件中心。")
        return record

    def read(self, key):
        with self.session() as db:
            r = self._get(db, key)
            return self._path(r["name"]), json.loads(r["meta"]), r["body"]

    def rename(self, key, title):
        with self.session() as db:
            r = self._get(db, key)
            p = self._path(r["name"])
            name = title + p.suffix
            if name == p.name:
                return
            if self._path(name).exists() or Path(name).is_reserved():
                raise FileError("该名称已被占用或被系统保留。")
            meta = json.loads(r["meta"])
            self._queue(
                db,
                [
                    dict(
                        id=key,
                        op="rename",
                        src=p.name,
                        dst=name,
                        digest=_digest(p),
                        meta=json.dumps(meta, ensure_ascii=False),
                        body=r["body"],
                    )
                ],
            )

    def batch(self, ids, delete=False):
        if (
            not isinstance(ids, list)
            or not ids
            or not all(isinstance(i, str) for i in ids)
        ):
            raise FileError("请先选择文件。")
        with self.session() as db:
            files = [
                (k, self._path(self._get(db, k)["name"])) for k in dict.fromkeys(ids)
            ]
            if delete:
                self._queue(
                    db,
                    [
                        dict(
                            id=k,
                            op="delete",
                            src=p.name,
                            dst=None,
                            digest=_digest(p),
                            meta=None,
                            body=None,
                        )
                        for k, p in files
                    ],
                )
                return
            if sum(p.stat().st_size for _, p in files) > MAX_ZIP_BYTES:
                raise FileError("批量下载单次上限 128 MB，请分批下载。")
            # 先获取一致快照，压缩时不占用用户目录锁。
            entries = [(p.name, p.read_bytes()) for _, p in files]
        result = BytesIO()
        with ZipFile(result, "w", compression=ZIP_DEFLATED) as archive:
            for name, data in entries:
                archive.writestr(name, data)
        return result.getvalue()
