"""Single-flight indexing with per-module read leases. No network work under the condition."""

import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from threading import Condition

from shared import index_progress as progress
from shared.diagnostics import record


class Sync:
    def __init__(self, modules):
        self.modules = modules
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="index")
        self.lock = Condition()
        self.state = {"status": "idle"}
        self.task = self.job = None
        self.names = {n for n, m in modules.items.items() if m.sync}
        self.blocked = set()
        self.verified = set()
        self.fallback = set()
        self.readers = 0
        self.previous = {}
        self.empty = set()
        self.closed = False

    def bind(self, name, tool):
        if name not in self.names:
            return tool
        # visible 决定当轮给模型的工具，lease 防止模型返回前恰好开始同步。
        return replace(
            tool,
            visible=lambda s: (
                name not in self.blocked and name not in self.empty and tool.visible(s)
            ),
            lease=lambda: self.read({name}),
        )

    @contextmanager
    def read(self, names):
        with self.lock:
            if self.blocked.intersection(names):
                raise IndexUnavailable()
            self.readers += 1
        try:
            yield
        finally:
            with self.lock:
                self.readers -= 1
                self.lock.notify_all()

    def context(self, s):
        with self.lock:
            parts = []
            for name, label in (
                ("knowledge", "文档知识库"),
                ("database", "表格数据库"),
            ):
                if name in self.blocked:
                    parts.append(label + "索引暂不可用，请说明限制，不得声称已检索。")
                elif name in self.fallback:
                    parts.append(label + "正在使用上次完整索引，引用时请提示可能过期。")
            # 部分页可读时仍允许检索，提示模型不能据此断言全文没有相关条款。
            if self.state.get("pages_without_text") and "knowledge" not in self.blocked:
                parts.append("部分 PDF 页面未提取到文字，引用时请说明检索范围有限。")
            return "".join(parts)

    def report(self):
        with self.lock:
            return dict(
                self.state,
                blocked=sorted(self.blocked),
                fallback=sorted(self.fallback),
                retryable=self._retryable(),
                **(self.job.snapshot() if self.job else {}),
            )

    def diagnostic(self):
        # 报告只包含数字和固定分类。文件相对路径仅在本机同步页展示。
        report = self.report()
        report.pop("stats", None)
        report.pop("page_warnings", None)
        report["app_version"] = "2.3.1"
        report["failures"] = [
            {k: v for k, v in row.items() if k != "source"}
            for row in report.get("failures", [])
        ]
        return report

    def _retryable(self):
        return bool(
            self.state["status"] == "partial"
            and self.job
            and self.job.failed
            and all(
                not d.get("failed_files") or n in self.job.failed and not d.get("error")
                for n, d in self.previous.items()
            )
        )

    @contextmanager
    def edit_sources(self):
        """在改动上传目录前预留同步入口，避免写入后才发现另一个任务正在运行。"""
        with self.lock:
            if self.closed or self.state["status"] == "running":
                raise IndexUnavailable()
            # Condition 的可重入锁允许调用方在释放前 submit；等待结果必须在锁外。
            yield

    def start(self):
        if self.task is None and self.names:
            self.submit()
        return self.task

    def submit(self, force=None, retry=None):
        with self.lock:
            if self.closed or self.state["status"] == "running":
                return None
            targets = None
            if retry is not None:
                if not self._retryable() or retry != self.job.id:
                    return None
                targets = self.job.failed
            self.job = progress.Job(targets)
            # 先关闭新读取入口，再由工作线程等待已获准的读者完成。
            self.blocked = set(self.names)
            self.fallback = set()
            self.state = {"status": "running", "completed": [], "stage": "scan"}
            self.task = self.pool.submit(self._execute, self.job, force)
            return self.task

    def cancel(self, key):
        with self.lock:
            if self.state["status"] != "running" or self.job.id != key:
                return False
            self.job.stop.set()
            self.lock.notify_all()
            return True

    def run(self, force=None):
        task = self.submit(force)
        if not task:
            raise IndexUnavailable()
        return task.result()

    def _execute(self, job, force):
        from agent_core.rate_limit import background

        priority = background.set(True)
        token = progress.current.set(job)
        record("index", "workspace", "starting")
        results = {}
        status = "partial"
        try:
            from config import DOCS_DIRS, PROJECT_DIR
            from workspace import runtime

            with self.lock:
                while self.readers:
                    job.tick("readers")
                    self.lock.wait(0.5)
            job.tick("scan")
            missing = runtime.profile and any(
                m["enabled"] and not Path(m["path"]).is_dir()
                for m in runtime.profile["mounts"]
            )
            if missing or any(
                not p.is_dir() and p != PROJECT_DIR / "docs" for p in DOCS_DIRS
            ):
                ref = record("index", "workspace", "missing")
                job.issue("workspace", "missing", ref)
                results["mounts" if missing else "sources"] = {
                    "failed_files": 1,
                    "error": "资料目录不可用，旧索引已保留 " + ref,
                }
                return results
            for name, module in sorted(
                self.modules.items.items(), key=lambda x: x[1].sync_order
            ):
                if not module.sync:
                    continue
                job.tick("scan", True)
                job.stage = name
                with self.lock:
                    self.state = {
                        "status": "running",
                        "stage": name,
                        "completed": list(results),
                    }
                try:
                    if (
                        job.targets is not None
                        and name not in job.targets
                        and name != "knowledge"
                    ):
                        stats = dict(
                            self.previous[name], updated_files=0, deleted_files=0
                        )
                    else:
                        stats = (
                            module.reindex(force)
                            if force and module.reindex
                            else module.sync()
                        )
                    stats["failed_files"] = max(
                        stats.get("failed_files", 0), len(job.failed.get(name, ()))
                    )
                    results[name] = stats
                    job.tick("finish", True)
                    with self.lock:
                        if not stats["failed_files"]:
                            # 只相信成功同步给出的确定空值。未知、初次启动和外部数据源保持可见。
                            from config import EXTERNAL_DATABASES

                            empty = (
                                name == "knowledge"
                                and stats.get("document_chunks") == 0
                            ) or (
                                name == "database"
                                and not EXTERNAL_DATABASES
                                and stats.get("total_tables") == 0
                            )
                            if empty:
                                self.empty.add(name)
                            else:
                                self.empty.discard(name)
                            self.verified.add(name)
                            self.blocked.discard(name)
                        elif (
                            name in self.verified
                            and name not in job.changed
                            and name in job.failed
                        ):
                            # Only a previously verified, entirely untouched generation is safe.
                            self.fallback.add(name)
                            self.blocked.discard(name)
                        else:
                            self.verified.discard(name)
                except progress.Cancelled:
                    raise
                except Exception as exc:  # noqa: BLE001 — 隔离模块异常并阻止读取半成品
                    self.verified.discard(name)
                    ref = record("index", name, exc=exc)
                    job.issue(
                        name,
                        "reconcile"
                        if isinstance(exc, progress.ReconcileRequired)
                        else "failed",
                        ref,
                    )
                    results[name] = {
                        "failed_files": 1,
                        "error": type(exc).__name__ + " " + ref,
                    }
            status = (
                "partial"
                if job.pages_without_text
                or any(x.get("failed_files") for x in results.values())
                else "done"
            )
        except progress.Cancelled:
            status = "cancelled"
        except Exception as exc:  # noqa: BLE001 — 任务边界统一转为脱敏失败报告
            ref = record("index", "workspace", exc=exc)
            job.issue("workspace", "failed", ref)
            results["workspace"] = {"failed_files": 1, "error": "扫描失败 " + ref}
        finally:
            progress.current.reset(token)
            background.reset(priority)
            record(
                "index",
                "workspace",
                {"done": "ok", "cancelled": "cancelled"}.get(status, "failed"),
            )
            with self.lock:
                job.end = time.monotonic()
                self.verified.difference_update(self.blocked)
                self.previous = results

                self.state = {
                    "status": status,
                    "finished": int(time.time()),
                    "stats": results,
                    "pages_without_text": job.pages_without_text,
                }
                self.lock.notify_all()
        return results

    def close(self):
        with self.lock:
            self.closed = True
            if self.job:
                self.job.stop.set()
        self.pool.shutdown(wait=True)


class IndexUnavailable(RuntimeError):
    pass
