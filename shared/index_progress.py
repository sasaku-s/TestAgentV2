"""One sync job per workspace worker. Progress is never shared with chat inference."""

import time
from contextvars import ContextVar
from threading import Event, Lock, get_ident
from uuid import uuid4

from agent_core.retry import RequestFailure

from .diagnostics import record

current = ContextVar("index_job", default=None)


class Cancelled(Exception):
    pass


class ReconcileRequired(Exception):
    """目标集合已经变化，局部重试不能负责移除其他文件。"""


def check_removals(sources):
    job = current.get()
    if (
        job
        and job.targets is not None
        and any(not s.startswith("table://") for s in sources)
    ):
        raise ReconcileRequired()


class Job:
    """每个 worker 同时只有一轮同步。并发向量批次通过复制上下文共享计数器。"""

    def __init__(self, targets=None):
        self.id = uuid4().hex
        self.targets = targets
        self.stop = Event()
        self.lock = Lock()
        self.start = self.progress = self.beat = time.monotonic()
        self.started = int(time.time())
        self.stage = ""
        self.phase = "scan"
        self.failed = {}
        self.details = []
        self.page_warnings = []
        self.pages_without_text = 0
        self.waits = {}
        self.total = self.processed = self.chunks = self.embedded = self.retries = 0
        self.changed = set()
        self.end = None
        self.issues = []
        self.timeouts = 0

    def tick(self, phase=None, advance=False):
        if self.stop.is_set():
            raise Cancelled()
        with self.lock:
            self.beat = time.monotonic()
            if phase:
                self.phase = phase
            if advance:
                self.progress = self.beat

    def snapshot(self):
        with self.lock:
            now = self.end or time.monotonic()
            return {
                "job": self.id,
                "started_at": self.started,
                "elapsed": int(now - self.start),
                "heartbeat_age": int(now - self.beat),
                "progress_age": int(now - self.progress),
                "stalled": not self.end and now - self.progress >= 120,
                "cancelling": self.stop.is_set() and not self.end,
                "phase": self.phase,
                "issues": list(self.issues),
                "page_warnings": list(self.page_warnings),
                "pages_without_text": self.pages_without_text,
                "total_files": self.total,
                "processed_files": self.processed,
                "total_chunks": self.chunks,
                "embedded_chunks": self.embedded,
                "retries": self.retries,
                "timeouts": self.timeouts,
                "waits": list(self.waits.values()),
                "failures": self.details[:100],
                "failure_count": sum(map(len, self.failed.values())),
            }

    def page_warning(self, source, count, pages):
        """仅供本机同步页展示，部分无文字页不阻止可读内容入库。"""
        with self.lock:
            self.pages_without_text += count
            if len(self.page_warnings) < 100:
                self.page_warnings.append(
                    {"source": source, "count": count, "pages": pages}
                )

    def issue(self, area, code, ref):
        with self.lock:
            self.issues.append({"stage": area, "reason": code, "ref": ref})

    def failure(self, source, exc):
        self.tick()
        reason = str(exc) if isinstance(exc, RequestFailure) else type(exc).__name__
        if reason not in {
            "auth",
            "quota",
            "network",
            "rate_limit",
            "temporary",
            "wait_budget",
            "TimeoutError",
            "PermissionError",
            "FileNotFoundError",
            "UnicodeDecodeError",
            "NoTextLayer",
            "BadZipFile",
            "ValueError",
            "RuntimeError",
            "OSError",
            "InvalidInputException",
            "IOException",
            "FileDataError",
        }:
            reason = "failed"
        ref = record("index", self.stage, reason)
        with self.lock:
            self.failed.setdefault(self.stage, set()).add(source)
        if len(self.details) < 100:
            with self.lock:
                self.details.append(
                    {
                        "stage": self.stage,
                        "source": source,
                        "reason": reason,
                        "ref": ref,
                        "phase": self.phase,
                    }
                )


def tick(phase=None, advance=False):
    job = current.get()
    if job:
        job.tick(phase, advance)


def files(rows):
    job = current.get()
    if not job:
        yield from rows
        return
    # 先取清单才能显示分母。表格存储已返回列表，不再复制。
    if isinstance(rows, list):
        items = rows
    else:
        items = []
        for row in rows:
            job.tick(advance=True)
            items.append(row)
    targets = job.targets.get(job.stage, set()) if job.targets is not None else None
    if targets is not None:
        found = {src for src, _ in items}
        # A missing failed file requires a full reconciliation, never silently accept it.
        for name in targets - found:
            if not name.startswith("table://"):
                raise ReconcileRequired()
    job.total += (
        len(items) if targets is None else sum(name in targets for name, _ in items)
    )
    for name, path in items:
        job.tick("hash")
        yield name, path
        if targets is None or name in targets:
            job.processed += 1
            job.tick("scan", True)


def selected(source):
    job = current.get()
    if not job or job.targets is None:
        return None
    return source in job.targets.get(job.stage, set())


def failure(src, exc):
    job = current.get()
    if job:
        job.failure(src, exc)


def writing():
    job = current.get()
    if job:
        job.tick("write")
        job.changed.add(job.stage)


def vectors(fn, docs):
    job = current.get()
    if not job:
        return fn(docs)
    job.tick("embed", True)
    job.chunks += len(docs)
    before = job.embedded
    result = fn(docs)
    job.embedded = before + len(result)
    job.tick("embed", True)
    return result


def api_event(event):
    job = current.get()
    if not job:
        return
    with job.lock:
        job.beat = time.monotonic()
        if event.kind == "request_wait":
            d = event.data
            job.waits[get_ident()] = {
                k: d[k] for k in ("reason", "seconds", "attempt", "maximum")
            }
            if d["reason"] != "capacity":
                job.retries += 1
        else:
            job.waits.pop(get_ident(), None)
