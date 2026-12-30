"""在 import config 前设置独立路径，避免跨工作区共享模块级数据库连接。"""

import json
import os
import threading
import time
from pathlib import Path

from .catalog import save
from .scanner import snapshot

profile = None
home = None


def prepare(file):
    global profile, home
    data = json.loads(file.read_text("utf8"))
    key = data["active"]
    profile = data["items"][key]
    home = file.parent / key
    os.environ["V2_GLOBAL_MEMORY_DIR"] = str(file.parent / "_shared")
    home.mkdir(parents=True, exist_ok=True)
    if key != "legacy":
        config = home / "profile.yaml"
        save(config, {"name": profile["name"], "docs_dirs": []})
        os.environ.update(
            V2_WORKSPACE_CONFIG=str(config),
            V2_STORAGE_DIR=str(home / "data"),
            V2_CHROMA_DIR="",
            V2_DUCKDB_PATH="",
            V2_PROMPT_FILE="",
            V2_KNOWLEDGE_BASE_DIR="",
        )
    for field in ("EMBED_PROVIDER", "EMBED_MODEL", "RERANK_PROVIDER", "RERANK_MODEL"):
        if field in profile["models"]:
            os.environ[field] = profile["models"][field]


def index_path(default, kind):
    """暂停时使用单独的活动视图。原索引保留，恢复后增量校准；记忆始终在原位置。"""
    if profile and any(not item["enabled"] for item in profile["mounts"]):
        return home / "filtered" / kind
    return default


class Monitor:
    """按目录树元数据检测变化，不读文件正文。索引锁由 Sync 统一管理。"""

    def __init__(self, index):
        self.index = index
        self.stop = threading.Event()
        self.file = home / "sync.json"
        self.logs = (
            json.loads(self.file.read_text("utf8")) if self.file.exists() else []
        )
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.issue = ""
        self.counts = {}
        self.last = None
        self.record_lock = threading.Lock()
        self.thread.start()

    def record(self):
        with self.record_lock:
            self._record()

    def _record(self):
        state = self.index.state
        if (
            state.get("status") not in ("done", "partial", "cancelled")
            or state is self.last
        ):
            return
        stats = state.get("stats", {})
        self.logs = [
            {
                "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "status": state["status"],
                "pages_without_text": state.get("pages_without_text", 0),
                "updated": sum(d.get("updated_files", 0) for d in stats.values()),
                "failed": sum(d.get("failed_files", 0) for d in stats.values()),
                "errors": [
                    k + " " + str(d.get("error", "部分文件读取失败"))
                    for k, d in stats.items()
                    if d.get("failed_files")
                ],
            }
        ] + self.logs[:49]
        save(self.file, self.logs)
        self.last = state

    def loop(self):
        previous = None
        last_record = None
        while not self.stop.is_set():
            try:
                self.record()
                # 状态面板只读取快照，避免每次轮询重复遍历整棵资料树。
                if profile["watch"] or previous is None or self.last is not last_record:
                    last_record = self.last
                    current = snapshot(profile["mounts"])
                    self.counts = {
                        m["id"]: 0 for m in profile["mounts"] if m["enabled"]
                    }
                    for source in current:
                        self.counts[source.split("/", 2)[1]] += 1
                    if (
                        profile["watch"]
                        and previous is not None
                        and previous != current
                        and self.index.submit() is None
                    ):
                        self.stop.wait(2)
                        continue
                    previous = current
                self.issue = ""
            except Exception as exc:  # noqa: BLE001 — 监听线程报告错误后继续等待下一轮
                self.issue = "监听或记录失败 · " + type(exc).__name__
            self.stop.wait(10)

    def status(self):
        self.record()
        counts = self.counts.copy()
        for m in profile["mounts"]:
            if m["enabled"] and not Path(m["path"]).is_dir():
                counts[m["id"]] = -1
        return {
            "index": self.index.report(),
            "logs": self.logs,
            "issue": self.issue,
            "counts": counts,
        }

    def close(self):
        self.stop.set()
        self.thread.join()
        self.record()
