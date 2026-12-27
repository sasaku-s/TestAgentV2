"""仅查当前轮已落盘的工具消息。缓存随轮次结束而失效，无全局数据副本。"""

import json

from langchain_core.messages import AIMessage, ToolMessage

from .tools import Result


def lookup(messages, key):
    for message in reversed(messages):
        if not isinstance(message, ToolMessage):
            continue
        meta = message.artifact or {}
        # 旧版 checkpoint 无标记，无法证明其后没有写入。
        if meta.get("barrier", True):
            break
        if meta.get("cache_key") == key and message.status == "success":
            return Result(**json.loads(message.content))


def stalled(messages):
    """连续两轮只重复已成功的只读调用且内容完全一致，下一次只做总结。"""
    known = set()
    repeats = 0
    repeated = False
    for message in messages:
        if isinstance(message, AIMessage):
            repeats = repeats + 1 if repeated else 0
            repeated = bool(message.tool_calls)
        if not isinstance(message, ToolMessage):
            continue
        meta = message.artifact or {}
        if meta.get("barrier", True) or message.status != "success":
            known.clear()
            repeated = False
            continue
        pair = (meta.get("signature"), message.content)
        repeated = repeated and pair in known
        known.add(pair)
    return repeated and repeats >= 1
