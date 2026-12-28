"""Stable loopback URL, one active workspace worker. Never mutate a live module singleton."""

import copy

import http.client
import os
import subprocess
import sys
import threading
from contextlib import contextmanager
from uuid import uuid4
from .catalog import Catalog, save


def pick():
    # 独立 Tk 进程，避免把 GUI 事件循环放到 HTTP 工作线程。
    command = """import tkinter as tk
from tkinter.filedialog import askdirectory
root=tk.Tk()
root.withdraw()
root.attributes('-topmost',True)
print(askdirectory(parent=root,mustexist=True,title='选择资料目录'))
root.destroy()"""
    return subprocess.check_output(
        [sys.executable, "-X", "utf8", "-c", command],
        encoding="utf8",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).strip()


def drain(pipe):
    with pipe:
        while pipe.read(65536):
            pass


class Host:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.RLock()
        self.busy = 0
        self.version = uuid4().hex
        self.worker = None
        root = cfg.PROJECT_DIR / ".workspace"
        legacy = (
            cfg.WORKSPACE_CONFIG_PATH
            or (cfg.DATA_DIR.is_dir() and any(cfg.DATA_DIR.iterdir()))
            or any(p.is_dir() and any(p.iterdir()) for p in cfg.DOCS_DIRS)
        )
        self.catalog = Catalog(
            root, legacy, [cfg.PROJECT_DIR, cfg.DATA_DIR, cfg.CHROMA_DIR]
        )
        if legacy and not self.catalog.file.exists():
            save(self.catalog.file, self.catalog.data)
            self.catalog.original = self.catalog.file.read_bytes()

    def summary(self):
        return dict(
            **self.catalog.data,
            version=self.version,
            legacy_dirs=[str(p) for p in self.cfg.DOCS_DIRS]
            if self.catalog.data["active"] == "legacy"
            else [],
        )

    def close(self):
        if self.worker:
            if self.worker.poll() is None:
                self.worker.stdin.close()
                self.worker.wait()
            self.worker = None

    def start(self):
        if self.worker and self.worker.poll() is None:
            return
        proc = subprocess.Popen(
            [sys.executable, "-B", "-X", "utf8", "desktop.py", "--managed", "--worker"],
            cwd=self.cfg.PROJECT_DIR,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={**os.environ, "V2_DESKTOP_CATALOG": str(self.catalog.file)},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.worker = proc
        ready = proc.stdout.readline().decode().strip()
        if not ready.startswith("READY http://127.0.0.1:"):
            self.close()
            raise ValueError("工作区启动失败。请核对配置，原始数据已保留。")
        self.port = int(ready.rsplit(":", 1)[1])
        # 后续输出不参与协议，持续排空防止子进程阻塞。
        threading.Thread(target=drain, args=(proc.stdout,), daemon=True).start()

    @contextmanager
    def lease(self, version):
        with self.lock:
            self.check(version)
            self.start()
            self.busy += 1
        try:
            yield
        finally:
            with self.lock:
                self.busy -= 1

    def check(self, version):
        if version != self.version:
            raise ValueError("工作区已切换，请刷新当前页面。")

    def handle(self, h, d, raw):
        action = h.path
        if action in ("/setup/status", "/setup/create"):
            from shared import onboarding

            if action == "/setup/status":
                return h.send(onboarding.status())
            with self.lock:
                if self.busy:
                    raise ValueError("请等待工作区请求完成。")
                result = onboarding.create(d["values"])
                self.close()
                return h.send(result)
        if action == "/spaces/pick":
            self.check(d.get("version"))
            return h.send(dict(path=pick()))
        if action == "/spaces/open":
            # 仅允许打开当前已登记的本地目录，不接收任意命令或文件名。
            from pathlib import Path
            from .scanner import linked

            self.check(d.get("version"))
            for mount in self.catalog.current["mounts"]:
                path = Path(mount["path"])
                if (
                    mount["id"] == d["id"]
                    and path.is_dir()
                    and not linked(path)
                    and path.resolve() == path
                ):
                    os.startfile(str(path))
                    return h.send({})
            raise ValueError("目录不可用，请核对路径。")
        if action == "/manage/models":
            from shared.model_settings import settings

            return h.send(settings(d.get("changes")))
        with self.lock:
            if action == "/spaces/list":
                return h.send(self.summary())
            self.check(d.get("version"))
            if action.startswith("/spaces/"):
                if self.busy:
                    raise ValueError("请等待当前请求结束再修改工作区。")
                op = action.split("/")[-1]
                candidate = copy.deepcopy(self.catalog)
                if op in ("mount", "preview") and candidate.data["active"] == "legacy":
                    for path in self.cfg.DOCS_DIRS:
                        candidate.protected.append(path)
                if op == "preview":
                    return h.send(candidate.apply(op, d))
                candidate.apply(op, d)
                self.close()
                self.catalog = candidate
                self.version = uuid4().hex
                return h.send(self.summary())
            if action not in (
                "/state",
                "/workspace-sync",
                "/workspace-status",
                "/files",
                "/sync",
                "/upload",
                "/remove",
                "/online",
                "/abandon",
                "/chat",
                "/resume",
                "/retry",
                "/cancel-wait",
                "/download",
            ) and not action.startswith("/manage/"):
                return h.send({}, 404)
            if not self.catalog.data["active"]:
                if action == "/state":
                    return h.send({"emptyWorkspace": True})
                raise ValueError("请先创建工作区。")
        # 仅代理同一启动器生成的本机端口。流式传输时仍可接收取消等待请求。
        with self.lease(d.get("version")):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=600)
            try:
                conn.request(
                    "POST",
                    action,
                    raw,
                    {"Origin": f"http://127.0.0.1:{self.port}", "X-TestAgent": "1"},
                )
                response = conn.getresponse()
                h.send_response(response.status)
                for k in (
                    "Content-Type",
                    "Content-Length",
                    "Content-Disposition",
                    "Cache-Control",
                    "X-Content-Type-Options",
                    "Content-Security-Policy",
                ):
                    if response.getheader(k):
                        h.send_header(k, response.getheader(k))
                h.end_headers()
                while chunk := response.read1(65536):
                    h.wfile.write(chunk)
            finally:
                conn.close()
