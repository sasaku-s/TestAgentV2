import json
from collections.abc import Callable
from contextlib import nullcontext
from contextvars import ContextVar
from dataclasses import dataclass

from langchain_core.tools import BaseTool, tool
from langchain_core.utils.function_calling import convert_to_openai_tool

from .guardrails import signature
from .session import Session

_origin = ContextVar("turn_origin", default=None)


def turn_origin():
    return _origin.get()


# 与调用身份一样按执行上下文隔离，兼容已有四参数 after 回调。
_read_lease = ContextVar("tool_read_lease", default=nullcontext)


def read_lease():
    """后处理等待外部服务结束后，重新申请当前工具的读权限。"""
    return _read_lease.get()()


_scope = ContextVar("agent_scope")


def current_session() -> Session:
    """Read trusted scope during tool execution."""
    return _scope.get()


@dataclass(frozen=True)
class Tool:
    action: BaseTool
    visible: Callable = lambda s: True
    after: Callable | None = None
    approval: bool = False
    writes: bool = False
    parallel: bool = False
    allowed: Callable = lambda s, args: True
    cacheable: bool = False
    lease: Callable = nullcontext

    def __post_init__(self):
        if self.cacheable and (self.writes or self.approval):
            raise ValueError("only independent reads can be cached")


@dataclass(frozen=True)
class Result:
    ok: bool
    data: object = None
    error: str = ""
    # 可选内部指标仅随工具消息归档，避免给模型重复发送排序分数。
    diagnostics: dict | None = None


class Registry:
    def __init__(self, tools, store):
        self.items = {}
        self.store = store
        for entry in tools:
            item = entry if isinstance(entry, Tool) else Tool(entry)
            name = item.action.name
            if name in self.items:
                raise ValueError("duplicate tool " + name)
            self.items[name] = item
        self.schemas = [convert_to_openai_tool(t.action) for t in self.items.values()]

    def check(self, s, call):
        item = self.items.get(call["name"])
        if not item or not item.visible(s):
            return "unknown_tool"
        try:
            schema = item.action.get_input_schema()
            if set(call["args"]) - set(schema.model_fields):
                return "invalid_arguments"
            validated = schema.model_validate(call["args"], strict=True)
            if not item.allowed(s, validated.model_dump()):
                return "permission_denied"
        except Exception:  # noqa: BLE001 — 扩展校验异常一律拒绝执行
            return "invalid_arguments"
        return ""

    def cache_key(self, call):
        """校验成功后补齐默认值，省略默认参数和显式提供默认参数等价。"""
        schema = self.items[call["name"]].action.get_input_schema()
        args = schema.model_validate(call["args"], strict=True).model_dump(mode="json")
        return signature({"name": call["name"], "args": args})

    def run(self, s, rid, call, messages):
        item = self.items[call["name"]]
        effect = item.writes or item.approval
        key = json.dumps([s.key, rid, signature(call)])
        if effect and not self.store.execute(
            "INSERT OR IGNORE INTO effects(k) VALUES(?)", (key,)
        ):
            saved = self.store.execute("SELECT result FROM effects WHERE k=?", (key,))[
                0
            ][0]
            return (
                Result(**json.loads(saved))
                if saved
                else Result(False, error="outcome_unknown")
            )
        try:
            token = _scope.set(s)
            source = _origin.set((s.thread, rid))
            try:
                with item.lease():
                    value = item.action.invoke(call["args"])
                if item.after:
                    previous = [
                        msg
                        for _, turn in self.store.turns(s, limit=2)
                        for msg in turn
                        if msg.type in ("human", "ai") and msg.text
                    ]
                    # 后处理可等待模型，只有真正补读索引时才重新取得租约。
                    lease_token = _read_lease.set(item.lease)
                    try:
                        value = item.after(value, call, messages, previous)
                    finally:
                        _read_lease.reset(lease_token)
            finally:
                _origin.reset(source)
                _scope.reset(token)
            result = value if isinstance(value, Result) else Result(True, value)
            encoded = json.dumps(vars(result), ensure_ascii=False, allow_nan=False)
        except Exception as exc:  # noqa: BLE001 — 工具异常不能触发副作用自动重试
            return Result(
                False, error="outcome_unknown" if effect else type(exc).__name__
            )
        if effect:
            self.store.execute("UPDATE effects SET result=? WHERE k=?", (encoded, key))
        return result


__all__ = ["Registry", "Result", "Tool", "current_session", "read_lease", "tool"]
