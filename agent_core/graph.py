import time
from typing import TypedDict

from langchain_core.messages import AIMessage
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .events import Event
from .guardrails import signature
from .models import generate
from .session import Session
from .execution import execute_batch
from .metrics import measure, totals


class State(TypedDict):
    scope: dict
    rid: str
    messages: list
    queue: list
    steps: int
    calls: int
    failures: dict
    blocked: str
    approved: bool
    spent: float
    stop: str


def build_graph(model, registry, context, store, limits):

    def predict(state):
        start = time.monotonic()
        if state["steps"] >= limits.max_steps or state["spent"] >= limits.seconds:
            return {"stop": "step_or_time_limit"}
        emit = get_stream_writer()
        scope = Session(**state["scope"])
        schemas = [
            schema
            for schema, item in zip(registry.schemas, registry.items.values())
            if item.visible(scope)
        ]
        bound = model.bind_tools(schemas) if schemas else model
        prompt = context.build(Session(**state["scope"]), state["messages"], schemas)
        try:
            tick = time.monotonic()
            reply = generate(bound, prompt, emit)
            reply.response_metadata["measurement"] = measure(
                reply, time.monotonic() - tick
            )
        except Exception as exc:
            raise RuntimeError("model request failed: " + type(exc).__name__) from None
        calls = reply.tool_calls
        ids = [c["id"] for c in calls]
        if not all(ids) or len(set(ids)) != len(ids):
            raise ValueError("invalid tool call IDs")
        if len(calls) + state["calls"] > limits.max_calls:
            return {"stop": "call_limit"}
        for call in calls:
            emit(Event("tool_requested", {"name": call["name"], "id": call["id"]}))
        return {
            "messages": state["messages"] + [reply],
            "queue": calls,
            "steps": state["steps"] + 1,
            "spent": state["spent"] + time.monotonic() - start,
        }

    def gate(state):
        call = state["queue"][0]
        reason = registry.check(Session(**state["scope"]), call)
        if state["spent"] >= limits.seconds:
            reason = "time_limit"
        if state["failures"].get(signature(call), 0) >= limits.max_failures:
            reason = "repeated_failure"
        if not reason and registry.items[call["name"]].approval:
            if (
                interrupt(
                    {
                        "name": call["name"],
                        "id": call["id"],
                        "args": call["args"],
                        "request_id": state["rid"],
                    }
                )
                is not True
            ):
                reason = "cancelled"
        return {
            "blocked": reason,
            "approved": not reason and registry.items[call["name"]].approval,
        }

    def execute(state):
        return execute_batch(state, registry, limits, get_stream_writer())

    def finish(state):
        messages = state["messages"]
        if state["stop"]:
            messages = messages + [
                AIMessage(content="已停止本轮执行，请核对已完成的步骤。")
            ]
        metrics = totals(messages, state["spent"])
        messages[-1].response_metadata["turn_metrics"] = metrics
        get_stream_writer()(Event("turn_metrics", metrics))
        store.archive(Session(**state["scope"]), state["rid"], messages)
        return {"messages": messages}

    graph = StateGraph(State)
    for node in (predict, gate, execute, finish):
        graph.add_node(node)
    graph.add_edge(START, "predict")
    graph.add_conditional_edges("predict", lambda x: "gate" if x["queue"] else "finish")
    graph.add_edge("gate", "execute")
    graph.add_conditional_edges(
        "execute", lambda x: "gate" if x["queue"] else "predict"
    )
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=store.saver)
