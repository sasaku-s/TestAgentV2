"""Merge existing Chroma facts and structured records without rebuilding old collections."""

import json
import logging

import numpy as np

from agent_core.context_block import ContextBlock
from config import MEMORY_MAX_DISTANCE
from shared.embedder import embed_docs, embed_query

from .database import lock
from .ranking import choose, fixed_context
from .repository import Repository, enabled
from .schemas import LEGACY_HITS
from .store import get_memory_store
from .vector_cache import encode

LABELS = dict(
    profile="用户画像",
    project="项目记忆",
    episode="情景记忆",
    preference="回答偏好",
    habit="工作习惯",
)


def _search(rows, old, repo, store, text, cache):
    searchable = [r for r in rows if not fixed_context(r)]
    if not old and not searchable:
        return {}
    q = embed_query(text, scope=repo.local)
    if old:
        rows.extend(
            dict(r, scope="workspace")
            for r in store.recall(
                repo.local, text, k=LEGACY_HITS, query_vector=q, entries=old
            )
        )
    vectors, updates = encode(searchable, cache, repo.keys, len(q), embed_docs)
    norm = float(np.linalg.norm(q))
    for item, v in zip(searchable, vectors, strict=True):
        distance = 1 - float(np.dot(q, v)) / max(1e-10, norm * float(np.linalg.norm(v)))
        if distance <= MEMORY_MAX_DISTANCE:
            item["distance"] = round(distance, 4)
    return updates


def _select(session, text, *, track=False):
    repo = Repository(session)
    store = get_memory_store()
    # 并发改动时最多重新获取一次快照。持续变化则跳过旧结果。
    for _ in range(2):
        with lock:
            if not enabled(session):
                return None, []
            version, rows, counts, pending, cache = repo.snapshot()
            repo.recover(store, pending)
            old = [r for r in store.entries(repo.local) if r.get("active", True)]
            # 无候选也无待恢复项时，快照已包含版本，无外部计算或计数需要回写。
            if not rows and not old and not pending:
                return version, []
        try:
            updates = _search(rows, old, repo, store, text, cache)
        except Exception as exc:
            # 外部提供方可能抛出不同 SDK 异常。禁止记录问题和记忆正文。
            logging.getLogger(__name__).warning(
                "semantic recall skipped (%s)", type(exc).__name__
            )
            updates = {}
        for row in rows:
            row["uses"] = counts.get(row["id"], 0)
        results = list(choose(rows))
        ids = [r["id"] for r in results] if track else []
        with lock:
            if repo.finish_recall(version, ids, updates):
                return version, results
    return None, []


def selected(session, text, *, track=False):
    return _select(session, text, track=track)[1]


def blocks(session, text):
    return _blocks(selected(session, text, track=True))


def _blocks(results):
    groups = {}
    for r in results:
        name = LABELS.get(r["kind"], "长期记忆")
        groups.setdefault((name, bool(r.get("pinned"))), []).append(r)
    output = []
    for (name, pinned), items in groups.items():
        data = [
            dict(content=r["content"], state=r.get("state", "active"), scope=r["scope"])
            for r in items
        ]
        refs = tuple(
            dict(
                id=r["id"],
                score=r["score"],
                scope=r["scope"],
                kind=name,
                pinned=r.get("pinned", False),
            )
            for r in items
        )
        output.append(
            ContextBlock(
                name,
                name + "（仅供参考）" + json.dumps(data, ensure_ascii=False),
                refs,
                priority=1 if pinned else 0,
                payload={name: data},
            )
        )
    return output


class Recall:
    """Keep the original string API for callers outside Context."""

    def __call__(self, s, text):
        return "\n".join(b.content for b in blocks(s, text))

    def versioned_blocks(self, s, text):
        """首次调用复用真实快照版本；跨工具步骤仍检查并发修改。"""
        version, results = _select(s, text, track=True)
        return version, _blocks(results)

    def revision(self, s):
        return Repository(s).revision()

    def blocks(self, s, text):
        return blocks(s, text)
