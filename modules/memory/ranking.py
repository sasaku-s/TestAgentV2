"""Score normalized semantic matches. Fixed references never expire."""

import math
import time

from .schemas import RECENT_EPISODES, SEMANTIC_HITS, MemoryRecord

HALF_LIFE = {"episode": 30, "fact": 90, "habit": 180, "preference": 180}


def score(item: MemoryRecord, now=None) -> float:
    age = (
        max(
            0,
            (time.time() if now is None else now)
            - item.get("updated", item.get("created_at", 0)),
        )
        / 86400
    )
    half = 7 if item.get("state") == "pending" else HALF_LIFE.get(item["kind"])
    freshness = 1 if item.get("pinned") or not half else 2 ** (-age / half)
    similarity = max(0, min(1, 1 - item.get("distance", 1)))
    frequency = min(1, math.log1p(item.get("uses", 0)) / math.log(21))
    return round(
        0.6 * similarity
        + 0.2 * item.get("importance", 0.5)
        + 0.15 * freshness
        + 0.05 * frequency,
        4,
    )


def fixed_context(row: MemoryRecord) -> bool:
    """直接进入上下文的记录无需走语义筛选，检索和排序共用同一个判定。"""
    return bool(
        row.get("pinned")
        or row["kind"] == "profile"
        or (row["kind"] == "project" and row.get("state") in ("active", "pending"))
    )


def choose(records):
    """Include stable context and recent events even for vague continuation prompts."""
    ranked = sorted(
        (dict(r, score=score(r)) for r in records),
        key=lambda r: (r.get("pinned", False), r["score"], r.get("updated", 0)),
        reverse=True,
    )
    fixed = [r for r in ranked if fixed_context(r)]
    recent = sorted(
        (r for r in ranked if r["kind"] == "episode"),
        key=lambda r: r.get("updated", 0),
        reverse=True,
    )[:RECENT_EPISODES]
    hits = [r for r in ranked if "distance" in r and not fixed_context(r)][
        :SEMANTIC_HITS
    ]
    seen = set()
    for r in fixed + recent + hits:
        key = r["content"].strip().casefold()
        if key not in seen:
            seen.add(key)
            yield r
