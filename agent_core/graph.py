import time
from typing import TypedDict

from langchain_core.messages import AIMessage
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .events import Event
from .execution import execute_batch
from .guardrails import signature
from .metrics import measure, totals
from .models import generate
from .retry import request
from .session import Session
from .tool_cache import stalled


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
            for schema, item in zip(
                registry.schemas, registry.items.values(), strict=True
            )
            if item.visible(scope)
        ]
        summarize = stalled(state["messages"])
        if summarize:
            schemas = []
            emit(Event("no_progress", {}))
        bound = model.bind_tools(schemas) if schemas else model
        report = {}
        prompt = context.build(scope, state["messages"], schemas, report)
        if summarize:
            prompt[0] = prompt[0].model_copy(
                update={
                    "content": prompt[0].content
                    + "\n重复查询未获得新信息。本步仅依据已有结果回答，证据不足请说明缺失项。"
                }
            )
        # 流一旦已经展示正文，交给 checkpoint 手动恢复，禁止自动拼接两次回答。
        streamed = False

        def publish(event):
            nonlocal streamed
            if event.kind == "text_delta":
                streamed = True
            emit(event)

        stats = {}
        tick = time.monotonic()
        reply = request(
            lambda: generate(bound, prompt, publish),
            getattr(model, "openai_api_base", None)
            or ("default" if hasattr(model, "openai_api_base") else None),
            session=scope,
            emit=emit,
            started=lambda: streamed,
            tokens=context.count(prompt) + len(str(schemas)) // 2,
            seconds=limits.seconds - state["spent"] - (tick - start),
            stats=stats,
        )
        reply.response_metadata["measurement"] = {
            **measure(reply, time.monotonic() - tick),
            **stats,
        }
        reply.response_metadata["context_report"] = report
        calls = reply.tool_calls
        if summarize and calls:
            return {"stop": "no_progress"}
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
        result = execute_batch(state, registry, limits, get_stream_writer())
        if any(
            (m.artifact or {}).get("barrier")
            for m in result["messages"][len(state["messages"]) :]
        ):
            context.release(Session(**state["scope"]))
        return result

    def finish(state):
        messages = state["messages"]
        if state["stop"]:
            messages = messages + [
                AIMessage(content="已停止本轮执行，请核对已完成的步骤。")
            ]
        messages[-1].response_metadata["turn_outcome"] = (
            "stopped" if state["stop"] else "completed"
        )
        metrics = totals(messages, state["spent"])
        metrics["contexts"] = [
            m.response_metadata["context_report"]
            for m in messages
            if "context_report" in m.response_metadata
        ]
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
