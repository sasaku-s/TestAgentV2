"""进程内按服务地址共享配额。只在更新计数时持锁，睡眠和网络 IO 均在锁外。"""

import os
import threading
import time
from collections import deque
from contextvars import ContextVar
from urllib.parse import urlsplit

background = ContextVar("background_request", default=False)


class Gate:
    def __init__(self, rpm, concurrent, tpm=0, clock=time.monotonic):
        if rpm < 0 or tpm < 0 or concurrent < 1:
            raise ValueError("invalid API budget")
        self.rpm, self.concurrent, self.tpm = rpm, concurrent, tpm
        self.clock = clock
        self.lock = threading.Lock()
        self.history = deque()
        self.active = 0
        self.until = 0

    def reserve(self, tokens):
        """返回需等待的秒数。仅返回 0 时占用并发位，重试也按新请求计入。"""
        with self.lock:
            now = self.clock()
            while self.history and self.history[0][0] <= now - 60:
                self.history.popleft()
            if self.until > now:
                return self.until - now
            # 同一网关多槽时确保索引与摘要不会占满前台容量；单槽继续共享。
            limit = self.concurrent - int(background.get() and self.concurrent > 1)
            if self.active >= limit:
                return 0.25
            if self.tpm and tokens > self.tpm:
                raise ValueError("single request exceeds local token budget")
            if (self.rpm and len(self.history) >= self.rpm) or (
                self.tpm and sum(n for _, n in self.history) + tokens > self.tpm
            ):
                return max(0.01, self.history[0][0] + 60 - now)
            self.active += 1
            if self.rpm or self.tpm:
                self.history.append((now, tokens))
            return 0

    def release(self):
        with self.lock:
            self.active -= 1

    def cool(self, delay):
        with self.lock:
            self.until = max(self.until, self.clock() + delay)


_hosts = {}
_hosts_lock = threading.Lock()


def _new_gate():
    return Gate(
        int(os.getenv("V2_API_RPM", "60")),
        int(os.getenv("V2_API_CONCURRENCY", "4")),
        int(os.getenv("V2_API_TPM", "0")),
    )


def gate_for(url):
    # 不以凭据分组，主模型、辅助模型及同一主机的检索服务共享额度。
    if url is None:
        # 注入的离线回放模型没有服务地址，不应消耗其他回放的网络配额。
        return Gate(0, 1)
    host = urlsplit(str(url or "")).hostname or "default"
    # 并发首次请求也必须拿到同一个门控对象。
    with _hosts_lock:
        if host not in _hosts:
            _hosts[host] = _new_gate()
        return _hosts[host]
