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
