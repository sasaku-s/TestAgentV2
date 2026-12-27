"""Serialize startup and manual sync. The chat service stays reachable during indexing."""

from concurrent.futures import ThreadPoolExecutor
from threading import Lock
import time


class Sync:
    def __init__(self, modules):
        self.modules = modules
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="index")
        self.lock = Lock()
        self.state = {"status": "idle"}
        self.task = None

    def start(self):
        if self.task is None and any(m.sync for m in self.modules.items.values()):
            self.state = {"status": "running"}
            self.task = self.pool.submit(self.run)
        return self.task

    def run(self, force=None):
        with self.lock:
            # Missing external drives must not look like an empty source tree.
            from config import DOCS_DIRS, PROJECT_DIR

            if any(
                not path.is_dir() and path != PROJECT_DIR / "docs" for path in DOCS_DIRS
            ):
                error = {
                    "sources": {
                        "failed_files": 1,
                        "error": "资料目录不可用，已保留旧索引",
                    }
                }
                self.state = {"status": "partial", "stats": error}
                return error
            self.state = {"status": "running"}
            results = {}
            for name, module in sorted(
                self.modules.items.items(), key=lambda item: item[1].sync_order
            ):
                if not module.sync:
                    continue
                try:
                    results[name] = (
                        module.reindex(force)
                        if force and module.reindex
                        else module.sync()
                    )
                except Exception as exc:
                    # Avoid persisting connection strings, file contents or API errors.
                    results[name] = {"failed_files": 1, "error": type(exc).__name__}
            failed = any(x.get("failed_files") for x in results.values())
            self.state = {
                "status": "partial" if failed else "done",
                "finished": int(time.time()),
                "stats": results,
            }
            return results

    def close(self):
        self.pool.shutdown(wait=True)
