"""One checkpoint per contiguous set of independent reads, or per exclusive operation."""

import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from langchain_core.messages import ToolMessage

from .events import Event
from .guardrails import signature
from .session import Session
from .tool_cache import lookup
from .tools import Result


def read_batch(registry, queue):
    # Opt in explicitly. Never cross a write, unknown tool, duplicate or approval.
    seen = set()
    for call in queue[:4]:
        spec = registry.items.get(call["name"])
        if (
            not spec
            or not spec.parallel
            or spec.approval
            or spec.writes
            or signature(call) in seen
        ):
            break
        seen.add(signature(call))
    return queue[: max(1, len(seen))]


def execute_batch(state, registry, limits, emit):
    started = time.monotonic()
    scope = Session(**state["scope"])
    calls = read_batch(registry, state["queue"])
    failures = dict(state["failures"])
    results = [None] * len(calls)

    def run(index):
        call = calls[index]
        start = time.monotonic()
        # Recheck dynamic permission (e.g. an expired grant) also in the worker.
        reason = registry.check(scope, call)
        if reason:
            return Result(False, error=reason), 0
        value = registry.run(scope, state["rid"], call, state["messages"])
        return value, round((time.monotonic() - start) * 1000)

    def finish(index, outcome, ms, cached=False):
        call = calls[index]
        key = signature(call)
        if outcome.ok:
            failures.pop(key, None)
            kind = "tool_cached" if cached else "tool_succeeded"
        else:
            failures[key] = failures.get(key, 0) + 1
            kind = "tool_cancelled" if outcome.error == "cancelled" else "tool_failed"
        meta = dict(id=call["id"], name=call["name"], elapsed_ms=ms)
        emit(Event(kind, {**meta, "error": outcome.error}))
        # Keep timings for replay but never forward internal event metadata as tool text.
        spec = registry.items.get(call["name"])
        meta["barrier"] = not spec or spec.writes or spec.approval
        meta["signature"] = key
        if spec and spec.cacheable and outcome.ok:
            meta["cache_key"] = registry.cache_key(call)
        payload = vars(outcome).copy()
        diagnostics = payload.pop("diagnostics", None)
        if diagnostics:
            meta["diagnostics"] = diagnostics
        results[index] = ToolMessage(
            content=json.dumps(payload, ensure_ascii=False),
            name=call["name"],
            tool_call_id=call["id"],
            artifact={**meta, "kind": kind},
            status="success" if outcome.ok else "error",
        )

    with ThreadPoolExecutor(
        max_workers=len(calls), thread_name_prefix="agent-read"
    ) as pool:
        pending = {}
        for index, call in enumerate(calls):
            reason = state["blocked"] if index == 0 else ""
            reason = reason or registry.check(scope, call)
            if state["spent"] >= limits.seconds:
                reason = "time_limit"
            if failures.get(signature(call), 0) >= limits.max_failures:
                reason = "repeated_failure"
            if (
                not reason
                and registry.items[call["name"]].approval
                and not state["approved"]
            ):
                reason = "approval_required"
            if reason:
                finish(index, Result(False, error=reason), 0)
                continue
            # 缓存命中也必须通过上面的实时权限和参数校验。
            if registry.items[call["name"]].cacheable:
                saved = lookup(state["messages"], registry.cache_key(call))
                if saved is not None:
                    finish(index, saved, 0, cached=True)
                    continue
            emit(Event("tool_started", {"id": call["id"], "name": call["name"]}))
            if len(calls) == 1:
                finish(index, *run(index))
            else:
                pending[pool.submit(run, index)] = index
        # Report completion as it happens, but keep tool messages in request order.
        for future in as_completed(pending):
            finish(pending[future], *future.result())
    return dict(
        messages=state["messages"] + results,
        queue=state["queue"][len(calls) :],
        calls=state["calls"] + len(calls),
        failures=failures,
        spent=state["spent"] + time.monotonic() - started,
    )
