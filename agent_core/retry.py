"""仅重试模型推理及只读 HTTP 请求。工具执行、审批和已输出的流绝不自动重放。"""

import math
import os
import random
import threading
import time
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from uuid import uuid4

import httpx
from openai import APIConnectionError

from .events import Event
from .rate_limit import gate_for


class RequestFailure(RuntimeError):
    """只把稳定错误分类传给 UI 与 checkpoint，保留服务商原文在边界之外。"""


def classify(exc):
    response = getattr(exc, "response", None)
    status = getattr(exc, "status_code", None) or getattr(response, "status_code", None)
    if status == 429:
        body = getattr(exc, "body", None)
        if body is None and response is not None:
            try:
                body = response.json()
            except (ValueError, httpx.HTTPError):
                pass
        if any(
            s in str(body).lower()
            for s in (
                "insufficient_quota",
                "insufficient_balance",
                "billing_hard_limit",
                "余额不足",
            )
        ):
            return "quota"
        return "rate_limit"
    if status in (401, 403):
        return "auth"
    if status in (408, 500, 502, 503, 504):
        return "temporary"
    if isinstance(
        exc,
        (
            APIConnectionError,
            httpx.NetworkError,
            httpx.TimeoutException,
            httpx.RemoteProtocolError,
            TimeoutError,
            ConnectionError,
        ),
    ):
        return "network"
    return "invalid_request" if status else "model_error"


def delay_for(exc, index):
    headers = getattr(getattr(exc, "response", None), "headers", {})
    value = headers.get("retry-after") or headers.get("Retry-After")
    if value:
        try:
            try:
                seconds = float(value)
            except ValueError:
                seconds = parsedate_to_datetime(value).timestamp() - time.time()
            if math.isfinite(seconds):
                return max(0.1, seconds)
        except (ValueError, TypeError, OverflowError):
            pass
    cap = min(16, 2**index)
    return random.uniform(cap / 2, cap)


_waits = {}
_lock = threading.Lock()


def cancel_wait(session, ticket):
    with _lock:
        flag = _waits.get((session.key, ticket))
        if flag:
            flag.set()
        return bool(flag)


@contextmanager
def waiting(session, emit, info, abort):
    """临时票据绑定会话，过期按钮不能取消下一轮任务。"""
    ticket = uuid4().hex
    flag = abort if abort is not None else threading.Event()
    if session:
        with _lock:
            _waits[session.key, ticket] = flag
    try:
        if emit:
            emit(Event("request_wait", {**info, "ticket": ticket}))
        yield flag
    finally:
        if session:
            with _lock:
                _waits.pop((session.key, ticket), None)
        if emit:
            emit(Event("wait_finished", {}))


def request(
    operation,
    url,
    *,
    tokens=0,
    retries=None,
    seconds=120,
    session=None,
    emit=None,
    started=lambda: False,
    abort=None,
    stats=None,
):
    """配额等待、退避、重试共享同一截止时间。Retry-After 超出预算则留给手动恢复。"""
    gate = gate_for(url)
    retries = int(os.getenv("V2_API_RETRIES", "3")) if retries is None else retries
    if retries < 0:
        raise ValueError("invalid retry budget")
    retries = min(10, retries)
    deadline = time.monotonic() + seconds
    stats = {} if stats is None else stats
    stats.update(retries=0, wait_ms=0)

    def pause(delay, reason):
        if delay > deadline - time.monotonic():
            raise RequestFailure("wait_budget")
        info = dict(
            seconds=round(delay, 2),
            reason=reason,
            attempt=stats["retries"],
            maximum=retries,
        )
        t = time.monotonic()
        with waiting(session, emit, info, abort) as flag:
            if flag.wait(delay):
                raise RequestFailure("cancelled")
        stats["wait_ms"] += round((time.monotonic() - t) * 1000)

    while True:
        if abort and abort.is_set():
            raise RequestFailure("cancelled")
        if time.monotonic() >= deadline:
            raise RequestFailure("wait_budget")
        delay = gate.reserve(tokens)
        if delay:
            pause(delay, "capacity")
            continue
        try:
            return operation()
        except RequestFailure:
            raise
        except Exception as exc:
            reason = classify(exc)
            delay = delay_for(exc, stats["retries"])
            if reason == "rate_limit":
                gate.cool(delay)
            if (
                reason not in ("network", "temporary", "rate_limit")
                or started()
                or stats["retries"] >= retries
            ):
                raise RequestFailure(reason) from None
        finally:
            gate.release()
        stats["retries"] += 1
        pause(delay, reason)
