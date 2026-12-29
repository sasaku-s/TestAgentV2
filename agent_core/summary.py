"""Validate new summaries before advancing the archive cursor. Legacy rows stay readable."""

import json
import re

FIELDS = dict(
    facts="事实",
    decisions="决定",
    constraints="约束",
    completed="已完成",
    pending="待办",
    deferred="暂缓",
    questions="待确认",
)


def parse_summary(raw):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
    data = json.loads(text)
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("summary"), str)
        or not data["summary"].strip()
    ):
        raise ValueError("missing summary")
    out = {"summary": data["summary"], "goal": data.get("goal", "")}
    if not isinstance(out["goal"], str):
        raise TypeError("invalid goal")
    for key in FIELDS:
        items = data.get(key, [])
        if not isinstance(items, list) or not all(isinstance(i, str) for i in items):
            raise ValueError("invalid section")
        out[key] = items
    body = json.dumps(out, ensure_ascii=False)
    if len(body) > 2000:
        raise ValueError("oversize summary")
    return body, data.get("suggestions", [])


def render_summary(body):
    try:
        data = json.loads(body)
        if isinstance(data, dict) and "summary" in data:
            lines = ["摘要：" + data["summary"], "目标：" + data["goal"]]
            lines.extend(
                label + "：" + "、".join(data[key])
                for key, label in FIELDS.items()
                if data[key]
            )
            return "\n".join(lines)
    except (ValueError, KeyError, TypeError):
        pass
    return body


MAX_FRAGMENTS = 16


def summarize_fragments(system, old, seq, text, limit, count, fast):
    """只分段已归档的单轮历史。所有片段成功后才允许外层推进一次游标。"""
    from langchain_core.messages import HumanMessage

    suggestions = []
    offset = 0
    for _ in range(MAX_FRAGMENTS):
        prefix = [system, HumanMessage(content="旧摘要：" + old)]

        def fragment(length, start=offset):
            return HumanMessage(
                content=f"#{seq} 历史片段（延续上段） " + text[start : start + length]
            )

        # 通过完整计数选择能容纳的最大连续前缀，不改变原会话中的消息。
        low, high = 0, len(text) - offset
        while low < high:
            mid = (low + high + 1) // 2
            if count(prefix + [fragment(mid)]) <= limit:
                low = mid
            else:
                high = mid - 1
        if not low:
            raise OverflowError("summary header exceeds limit")
        reply = fast.invoke(prefix + [fragment(low)])
        old, candidates = parse_summary(str(reply.text))
        if isinstance(candidates, list):
            suggestions.extend(candidates)
        offset += low
        if offset == len(text):
            return old, suggestions
    raise OverflowError("summary fragment limit")
