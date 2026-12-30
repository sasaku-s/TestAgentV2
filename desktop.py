"""Loopback browser host. Never expose this local profile switcher over a network."""

import base64
import json
from itertools import chain
import sys
import os
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

from shared import diagnostics

if __name__ == "__main__":
    # Install before config and workspace imports so startup failures are recorded.
    diagnostics.start("--worker" in sys.argv)

from markdown_it import MarkdownIt

from workspace import runtime

if __name__ == "__main__" and "--worker" in sys.argv:
    runtime.prepare(Path(os.environ["V2_DESKTOP_CATALOG"]))

import config
from agent_core import Session
from app import Application
from management import InvalidSettings, manage
from shared.sync import IndexUnavailable

STATIC = Path(__file__).parent / "frontend"
render = (
    MarkdownIt("commonmark", {"html": False, "breaks": True})
    .enable("table")
    .disable("image")
)


def encode(obj):
    return json.dumps(obj, ensure_ascii=False).encode()


def conversations(agent, s):
    rows = agent.store.execute("""
        WITH bounds AS (SELECT min(seq) AS first_seq, max(seq) AS last_seq FROM turns GROUP BY sid)
        SELECT sid, json_extract(body,'$[0].data.content') FROM bounds
        JOIN turns ON seq=first_seq ORDER BY last_seq DESC""")
    result = {}
    for sid, text in rows:
        workspace, user, thread = json.loads(sid)
        if (workspace, user) == (s.workspace, s.user):
            result[thread] = str(text).strip()[:65]
    # Include first turns waiting at a checkpoint before any archive exists.
    if agent.store.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='checkpoints'"
    ):
        for (sid,) in agent.store.execute("SELECT DISTINCT thread_id FROM checkpoints"):
            workspace, user, thread = json.loads(sid)
            if user == s.user and workspace == s.workspace and thread not in result:
                result[thread] = "未完成的对话"
    return result


def _render_messages(msgs):
    """全量与增量共享 Markdown 渲染、导出定位、工具状态及计费字段。"""
    history = []
    for m, locator in msgs:
        if m.type in ("human", "ai") and m.text:
            history.append(
                dict(
                    role=m.type,
                    locator=locator,
                    text=str(m.text),
                    metrics=m.response_metadata.get("turn_metrics"),
                    html=render.render(str(m.text)) if m.type == "ai" else "",
                )
            )
        elif m.type == "tool":
            history.append(
                dict(
                    role="tool",
                    text=m.name,
                    status=m.status,
                    cached=(m.artifact or {}).get("kind") == "tool_cached",
                    ms=(m.artifact or {}).get("elapsed_ms"),
                )
            )
    return history


def latest_turn(app, s, rid):
    cursor = {}
    messages = _render_messages(
        app.agent.store.located_history(s, cursor=cursor, latest=True)
    )
    if cursor["revision"] != rid or not messages or not messages[-1].get("locator"):
        return None
    online = app.modules.services.get("online")
    return {**cursor, "messages": messages, "online": online(s) if online else None}


def view(app, s):
    agent = app.agent
    modules = app.modules
    state = agent.status(s)
    cursor = {}
    msgs = chain(
        agent.store.located_history(s, cursor=cursor),
        ((m, None) for m in state.pop("messages")),
    )
    history = _render_messages(msgs)
    caps = modules.services
    return dict(
        model=config.LLM_MODEL,
        sync=app.index.state,
        modules=list(modules.items),
        chats=conversations(agent, s),
        revision=cursor["revision"],
        messages=history,
        extensions=[e for m in modules.items.values() for e in m.extensions],
        online=caps["online"](s) if "online" in caps else None,
        **state,
    )


def uploads(app):
    types = {e for m in app.modules.items.values() for e in m.extensions}
    return {
        p.name: p
        for p in config.UPLOAD_DIR.glob("*")
        if p.is_file() and not p.is_symlink() and p.suffix[1:].lower() in types
    }


class LocalServer(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, app):
        super().__init__(("127.0.0.1", 0), Handler)
        self.app = app
        self.origin = "http://127.0.0.1:" + str(self.server_port)


class Handler(BaseHTTPRequestHandler):
    timeout = 8

    def log_message(self, *args):
        pass

    def headers_for(self, status, kind, size=None, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; style-src 'self' 'unsafe-inline'",
        )
        if size is not None:
            self.send_header("Content-Length", str(size))
        if filename:
            self.send_header(
                "Content-Disposition", "attachment; filename*=UTF-8''" + quote(filename)
            )
        self.end_headers()

    def send(self, data, status=200, kind="application/json", filename=None):
        raw = data if isinstance(data, bytes) else encode(data)
        self.headers_for(status, kind, len(raw), filename)
        self.wfile.write(raw)

    def do_GET(self):
        if self.path not in (
            "/workspace.js",
            "/onboarding.js",
            "/workspace.css",
            "/manage.js",
            "/manage.css",
            "/activity.js",
            "/file-center.js",
            "/file-center.css",
            "/settings.js",
            "/",
            "/ui.css",
            "/ui.js",
            "/star.svg",
        ):
            return self.send({}, 404)
        path = STATIC / ("index.html" if self.path == "/" else self.path[1:])
        self.send(
            path.read_bytes(),
            kind={
                ".js": "text/javascript",
                ".css": "text/css",
                ".svg": "image/svg+xml",
                ".html": "text/html; charset=utf-8",
            }[path.suffix],
        )

    def failure(self, text, exc):
        area = self.path.split("/")[1]
        ref = diagnostics.record("request", area, exc=exc)
        if ref:
            text += " · 错误编号 " + ref
        return self.send({"error": text}, 400)

    def do_POST(self):
        if (
            "http://" + self.headers.get("Host", "") != self.server.origin
            or self.headers.get("Origin") != self.server.origin
            or self.headers.get("X-TestAgent") != "1"
        ):
            return self.send({}, 403)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 30 * 1024 * 1024:
                return self.send({"error": "请求过大，请分批处理。"}, 413)
            raw = self.rfile.read(size)
            data = json.loads(raw)
            # Served by the host even when the current workspace cannot start.
            if self.path == "/diagnostics":
                try:
                    archive = diagnostics.bundle()
                except OSError:
                    return self.send(
                        {"error": "暂无可导出的日志，请检查 logs 目录权限。"}, 400
                    )
                return self.send(
                    archive,
                    kind="application/zip",
                    filename="TestAgentV2-diagnostics.zip",
                )
            if getattr(self.server, "host", None):
                try:
                    return self.server.host.handle(self, data, raw)
                except (ValueError, OSError, KeyError) as exc:
                    text = (
                        str(exc)
                        if type(exc) is ValueError or isinstance(exc, InvalidSettings)
                        else "操作失败，请核对配置、路径与目录权限。"
                    )
                    return self.failure(text, exc)
            s = Session(data["user"], data["thread"])
            app = self.server.app
            if self.path == "/workspace-status" and app and runtime.profile:
                return self.send(self.server.monitor.status())
            # 索引控制由当前工作区处理。旧页面不能取消后续任务。
            if app and self.path == "/manage/index-control":
                key = data.get("job")
                if not key:
                    raise InvalidSettings("请刷新同步记录。")
                if data.get("op") == "cancel":
                    ok = app.index.cancel(key)
                elif data.get("op") == "retry":
                    ok = app.index.submit(retry=key) is not None
                else:
                    ok = False
                if not ok:
                    raise InvalidSettings("任务状态已变化，请刷新同步记录。")
                return self.send({"ok": True})
            if app and self.path == "/manage/index-report":
                return self.send(
                    encode(app.index.diagnostic()),
                    kind="application/json",
                    filename="index-report.json",
                )
            if app and self.path in (
                "/manage/library",
                "/manage/search",
                "/manage/preview",
            ):
                names = {
                    "/manage/library": {"database", "knowledge"},
                    "/manage/search": {"knowledge"},
                    "/manage/preview": {
                        "knowledge" if data.get("kind") == "doc" else "database"
                    },
                }

                try:
                    with app.index.read(names[self.path]):
                        result = manage(self.path, app, s, data)
                except IndexUnavailable:
                    return self.send(
                        {
                            "error": "所需索引暂不可用，可在工作区 → 同步记录查看进度或重试。普通聊天可继续。"
                        },
                        409,
                    )
                return self.send(result)
            if self.path == "/manage/file-zip" and app:
                if "file_archive" not in app.modules.services:
                    raise InvalidSettings("未启用导出模块。")
                blob = app.modules.services["file_archive"](s, data["ids"])
                return self.send(
                    blob, kind="application/zip", filename="TestAgent-files.zip"
                )
            if self.path.startswith("/manage/"):
                return self.send(manage(self.path, app, s, data))
            if app is None:
                return self.send({"setup": True})
            agent = app.agent
            mods = app.modules
            services = mods.services
            action = self.path
            if action == "/workspace-sync":
                target = data.get("mount")
                if target and not any(
                    m["enabled"] and m["id"] == target
                    for m in runtime.profile["mounts"]
                ):
                    return self.send({"error": "目录未启用"}, 400)
                if (
                    app.index.submit(("mounts/" + target + "/") if target else None)
                    is None
                ):
                    return self.send({"error": "同步中"}, 409)
                return self.send({"started": True})
            if action == "/state":
                return self.send(view(app, s))
            if action == "/files":
                tables = []
                if data.get("tables"):
                    with app.index.read({"database"}):
                        tables = [
                            item["table_name"]
                            for item in services.get("tables", lambda: [])()
                        ]
                return self.send(
                    dict(
                        uploads=list(uploads(app)),
                        exports=[
                            p.name for p in services.get("downloads", lambda _: [])(s)
                        ],
                        tables=tables,
                    )
                )
            if action == "/download":
                p = next(
                    p
                    for p in services["downloads"](s)
                    if p.name == data["name"] and not p.is_symlink()
                )
                return self.send(
                    p.read_bytes(), kind="application/octet-stream", filename=p.name
                )
            if action in ("/sync", "/upload", "/remove"):
                with app.index.edit_sources():
                    if action == "/upload":
                        name = data["name"]
                        if (
                            not name
                            or any(c in name for c in "/\\:")
                            or Path(name).is_reserved()
                            or Path(name).suffix[1:].lower()
                            not in [
                                e for m in mods.items.values() for e in m.extensions
                            ]
                        ):
                            raise InvalidSettings("文件名或格式不支持。")
                        content = base64.b64decode(data["body"], validate=True)
                        config.UPLOAD_DIR.mkdir(exist_ok=True, parents=True)
                        with (config.UPLOAD_DIR / name).open("xb") as f:
                            f.write(content)
                    if action == "/remove":
                        uploads(app)[data["name"]].unlink()
                    task = app.index.submit()
                return self.send({"stats": task.result()})
            if action == "/online":
                services["set_online"](s, data["enabled"] is True)
                return self.send({"online": services["online"](s)})
            if action == "/cancel-wait":
                from agent_core.retry import cancel_wait

                return self.send({"cancelled": cancel_wait(s, data["ticket"])})
            if action == "/abandon":
                agent.abandon(s, data["id"])
                return self.send({})
            if action == "/chat":
                events = agent.stream(s, data["text"])
            elif action == "/resume":
                events = agent.resume(s, data["id"], data["allow"])
            elif action == "/retry":
                events = agent.retry(s)
            else:
                return self.send({}, 404)
        except IndexUnavailable:
            return self.send(
                {"error": "索引正在更新或暂不可用，请查看工作区同步记录。"}, 409
            )
        except InvalidSettings as exc:
            return self.failure(str(exc), exc)
        except FileExistsError:
            return self.send({"error": "已存在同名文件，请更名后上传。"}, 409)
        except Exception as exc:
            return self.failure("操作失败，请核对当前状态。" + type(exc).__name__, exc)
        self.headers_for(200, "application/x-ndjson")
        try:
            for event in events:
                payload = {"kind": event.kind, **event.data}
                if event.kind == "turn_completed" and action == "/chat" and data.get("delta"):
                    payload["delta"] = latest_turn(app,s,payload["rid"])
                if event.kind in ("turn_failed", "tool_failed"):
                    area = (
                        "chat"
                        if event.kind == "turn_failed"
                        else event.data.get("name")
                    )
                    payload["diagnostic"] = diagnostics.record(
                        event.kind, area, event.data.get("error")
                    )
                self.wfile.write(encode(payload) + b"\n")
        except ConnectionError as exc:
            diagnostics.record("disconnect", "chat", exc=exc)
        except Exception as exc:
            ref = diagnostics.record("stream", "chat", exc=exc)
            self.wfile.write(encode({"kind": "turn_failed", "diagnostic": ref}) + b"\n")
        finally:
            events.close()


def main():
    from workspace.host import Host

    host = (
        None
        if runtime.profile is not None or os.environ.get("TESTAGENT_V2_ISOLATED")
        else Host(config)
    )
    app = Application() if not host and config.LLM_API_KEY else None
    monitor_task = None
    try:
        if app:
            app.index.start()
        with LocalServer(app) as server:
            server.host = host
            if app and runtime.profile:
                monitor_task = runtime.Monitor(app.index)
                server.monitor = monitor_task
            diagnostics.record("ready")
            print("READY " + server.origin, flush=True)
            if "--managed" in sys.argv:

                def monitor():
                    sys.stdin.readline()
                    if host:
                        host.picker.close()
                    server.shutdown()

                threading.Thread(target=monitor, daemon=True).start()
            else:
                webbrowser.open(server.origin)
            server.serve_forever(poll_interval=0.2)
    finally:
        if host:
            host.picker.close()
            host.close()
        if monitor_task:
            if app.index.job:
                app.index.cancel(app.index.job.id)
            monitor_task.close()
        if app:
            app.close()


if __name__ == "__main__":
    main()
    diagnostics.record("stopped")
