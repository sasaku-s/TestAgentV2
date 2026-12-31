"""Desktop-only diagnostics. Never serialize exceptions, request bodies or provider text."""

import io
import platform
import re
import sys
import threading
import time
import uuid
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 512 * 1024
ROLES = ("desktop", "worker")
EVENTS = {
    "starting",
    "ready",
    "stopped",
    "fatal",
    "thread",
    "request",
    "tool_failed",
    "turn_failed",
    "index",
    "stream",
    "disconnect",
}
CODES = {
    "auth", "quota", "rate_limit", "wait_budget", "network", "invalid_request",
    "unfinished", "cancelled", "web_url_rejected", "web_http_error", "web_dns_failed",
    "web_tls_failed", "web_timeout", "web_unsupported_content", "web_empty_content",
    "web_request_failed", "temporary", "NoTextLayer", "BadZipFile", "InvalidInputException",
    "IOException", "FileDataError", "starting", "invalid_arguments", "outcome_unknown",
    "missing", "configuration", "failed", "other", "ok", "blocked", "TimeoutError",
    "ConnectionError", "PermissionError", "FileNotFoundError", "ValueError", "KeyError",
    "AttributeError", "RuntimeError", "ImportError", "ModuleNotFoundError", "TypeError",
    "IndexError", "InvalidSettings", "OSError", "OperationalError", "OverflowError",
    "UnicodeDecodeError", "JSONDecodeError", "APIError", "BadRequestError", "NotFoundError",
    "RateLimitError", "AuthenticationError", "APITimeoutError",
}
AREAS = {
    "desktop", "agent_core", "shared", "modules", "workspace", "config", "app",
    "management", "registry", "chat", "retry", "resume", "state", "upload", "download",
    "manage", "spaces", "setup", "sync", "files", "online", "list_data_tables",
    "describe_table", "query_data_table", "export_document_tool", "recall_user_facts",
    "clear_my_memories", "web_search_tool", "fetch_webpage_tool", "knowledge", "memory",
    "database", "export", "web", "other",
}
_lock = threading.Lock()
_active = None


def _safe(path):
    # Avoid following Windows reparse points (including on Python 3.11) or shared files.
    try:
        info = path.lstat()
    except FileNotFoundError:
        return True
    if path.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
        return False
    return path.is_dir() or (path.is_file() and info.st_nlink == 1)


class Journal:
    def __init__(self, folder, role):
        self.folder = folder
        self.role = role

    def append(self, line):
        # Separate files for the host and its worker so rotation never needs a cross-process lock.
        with _lock:
            if not _safe(self.folder):
                raise OSError
            self.folder.mkdir(exist_ok=True)
            path = self.folder / (self.role + ".log")
            backup = path.with_suffix(".log.1")
            if not _safe(path) or not _safe(backup):
                raise OSError
            if path.exists() and path.stat().st_size + len(line) > LIMIT:
                path.replace(backup)
            with path.open("ab") as out:
                out.write(line)

    def bundle(self):
        # Revalidate records on export. Never zip the directory or include arbitrary log files.
        files = {}
        with _lock:
            if not _safe(self.folder):
                raise OSError
            for role in ROLES:
                for suffix in (".log.1", ".log"):
                    path = self.folder / (role + suffix)
                    if not _safe(path) or not path.is_file():
                        continue
                    with path.open("rb") as f:
                        rows = f.read(LIMIT).decode("ascii", "ignore").splitlines()
                    lines = [r for r in rows if valid(r)]
                    if lines:
                        files[path.name] = "\n".join(lines) + "\n"
        if not files:
            raise OSError
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(
                "environment.txt",
                f"TestAgentV2 2.3.1\nPython {platform.python_version()}\nOS {sys.platform}\nUTC | ID | event | area | code | source | line\n",
            )
            for name, content in files.items():
                z.writestr(name, content)
        return data.getvalue()


def valid(row):
    parts = row.split(" ")
    return (
        len(parts) == 7
        and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", parts[0])
        and re.fullmatch("[0-9a-f]{12}", parts[1])
        and parts[2] in EVENTS
        and parts[3] in AREAS
        and parts[4] in CODES
        and parts[5] in SOURCES
        and re.fullmatch("[0-9]{1,6}", parts[6])
    )


SOURCES = {
    "other", "desktop.py", "management.py", "config.py", "app.py", "registry.py",
    "agent.py", "graph.py", "tools.py", "execution.py", "session.py", "retry.py", "sync.py",
    "model_settings.py", "runtime.py", "host.py", "catalog.py", "scanner.py", "service.py",
    "exporter.py", "database.py", "repository.py", "retrieval.py", "context.py",
    "models.py", "embedder.py", "http_client.py", "chroma_kb.py", "duckdb_store.py",
}


def record(event, area="desktop", code="ok", exc=None):
    """Failures in diagnostics must never mask the original exception."""
    if _active is None:
        return ""
    try:
        source, line = "other", 0
        if exc is not None:
            code = type(exc).__name__
            tb = exc.__traceback__
            while tb:
                file = Path(tb.tb_frame.f_code.co_filename)
                if (
                    file.name in SOURCES
                    and file.is_relative_to(ROOT)
                    and ".venv" not in file.parts
                ):
                    source, line = file.name, tb.tb_lineno
                tb = tb.tb_next
        code = code if code in CODES else "other"
        area = area if area in AREAS else "other"
        ref = uuid.uuid4().hex[:12]
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        row = f"{stamp} {ref} {event} {area} {code} {source} {line}"
        if valid(row):
            _active.append((row + "\n").encode("ascii"))
            return ref
    except Exception:  # noqa: BLE001 — 诊断故障不能覆盖原异常，也不能递归写日志
        return ""
    return ""


def start(worker):
    global _active
    _active = Journal(ROOT / "logs", "worker" if worker else "desktop")
    record("starting")

    def fatal(kind, exc, tb):
        record("fatal", exc=exc)
        sys.__excepthook__(kind, exc, tb)

    def thread_failure(args):
        record("thread", exc=args.exc_value)
        threading.__excepthook__(args)

    sys.excepthook = fatal
    threading.excepthook = thread_failure


def bundle():
    if _active is None:
        raise OSError
    return _active.bundle()
