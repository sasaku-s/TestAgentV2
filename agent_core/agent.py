from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command

from .context import Context, estimate
from .events import Event
from .graph import build_graph
from .guardrails import Limits
from .memory import Memory
from .retry import RequestFailure
from .session import Store, thread_lock
from .tools import Registry


class Agent:
    def __init__(
        self,
        model,
        *,
        db,
        tools=(),
        system_prompt="You are a helpful assistant.",
        providers=(),
        recalls=(),
        organizers=(),
        memory=False,
        fast_model=None,
        summarize=True,
        limits=None,
        count_tokens=estimate,
    ):
        if limits is None:
            limits = Limits()
        self.store = Store(db)
        self.memory = Memory(self.store) if memory else None
        self.context = Context(
            self.store,
            limits,
            system_prompt,
            providers,
            self.memory,
            (fast_model or model) if summarize else None,
            count_tokens,
            recalls=recalls,
            organizers=organizers,
        )
        self.graph = build_graph(
            model, Registry(tools, self.store), self.context, self.store, limits
        )
        self.limit = limits.max_steps + 2 * limits.max_calls + 10

    def _config(self, s):
        return {"configurable": {"thread_id": s.key}, "recursion_limit": self.limit}

    def history(self, s):
        return [m for _, turn in self.store.turns(s) for m in turn]

    def status(self, s):
        snap = self.graph.get_state(self._config(s))
        pending = next(iter(snap.interrupts), None)
        return {
            "active": bool(snap.next),
            "request_id": snap.values.get("rid"),
            "pending": {**pending.value, "approval_id": pending.id}
            if pending
            else None,
            "messages": snap.values.get("messages", []) if snap.next else [],
        }

    def stream(self, s, text, *, request_id=None):
        if not isinstance(text, str) or not text.strip():
            raise ValueError("empty input")
        rid = request_id or uuid4().hex
        if not isinstance(rid, str):
            raise ValueError("invalid request_id")
        payload = dict(
            scope=vars(s).copy(),
            rid=rid,
            messages=[HumanMessage(content=text)],
            queue=[],
            steps=0,
            calls=0,
            failures={},
            spent=0.0,
            stop="",
            blocked="",
        )
        yield from self._run(s, payload)

    def resume(self, s, approval_id, approve):
        if type(approve) is not bool:
            raise TypeError("boolean decision required")
        yield from self._run(s, Command(resume=approve), approval_id)

    def retry(self, s):
        yield from self._run(s, None)

    def _run(self, s, payload, approval_id=None):
        lock = thread_lock((str(self.store.path), s.key))
        if not lock.acquire(blocking=False):
            raise RuntimeError("session busy")
        try:
            status = self.status(s)
            if isinstance(payload, dict):
                if status["active"]:
                    raise RuntimeError("resume or retry pending turn first")
                rid = payload["rid"]
                if self.store.execute(
                    "SELECT 1 FROM turns WHERE sid=? AND rid=?", (s.key, rid)
                ):
                    raise ValueError("duplicate request_id")
            else:
                rid = status["request_id"]
                pending = status["pending"]
                if isinstance(payload, Command):
                    if not pending or pending["approval_id"] != approval_id:
                        raise ValueError("stale approval")
                elif not status["active"] or pending:
                    raise RuntimeError("no retryable turn")
            yield Event("turn_started", {"request_id": rid})
            config = self._config(s)
            try:
                yield from self.graph.stream(
                    payload, config, stream_mode="custom", durability="sync"
                )
            except Exception as exc:
                yield Event(
                    "turn_failed",
                    {
                        "error": str(exc)
                        if isinstance(exc, RequestFailure)
                        else type(exc).__name__
                    },
                )
                return
            finally:
                self.context.release(s)
            final = self.graph.get_state(config)
            if final.interrupts:
                yield Event("tool_waiting_approval", self.status(s)["pending"])
            elif final.next:
                yield Event("turn_failed", {"error": "unfinished"})
            else:
                self.context.submit(s)
                yield Event(
                    "turn_stopped" if final.values["stop"] else "turn_completed",
                    {
                        "text": str(final.values["messages"][-1].text),
                        "reason": final.values["stop"],
                        "rid": final.values["rid"],
                    },
                )
        finally:
            lock.release()

    def abandon(self, s, request_id):
        """Close an unresolved turn without undoing completed effects."""
        lock = thread_lock((str(self.store.path), s.key))
        if not lock.acquire(blocking=False):
            raise RuntimeError("session busy")
        try:
            snap = self.graph.get_state(self._config(s))
            if not snap.next or snap.values.get("rid") != request_id:
                raise ValueError("stale request")
            messages = list(snap.values["messages"])
            for call in snap.values.get("queue", []):
                messages.append(
                    ToolMessage(
                        content="outcome unverified",
                        status="error",
                        name=call["name"],
                        tool_call_id=call["id"],
                    )
                )
            messages.append(AIMessage(content="本轮已终止，已执行的操作不会回滚。"))
            messages[-1].response_metadata["turn_outcome"] = "abandoned"
            self.store.archive(s, request_id, messages)
            self.store.saver.delete_thread(s.key)
        finally:
            lock.release()

    def close(self):
        self.context.pool.shutdown(wait=True)
        self.store.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
