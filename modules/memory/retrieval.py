"""Merge existing Chroma facts and structured records without rebuilding old collections."""

import json
import logging
from collections import OrderedDict
from hashlib import sha256

from agent_core.context_block import ContextBlock
from config import MEMORY_MAX_DISTANCE
from shared.embedder import embed_docs, embed_query

from .ranking import choose
from .repository import Repository, enabled, lock
from .store import get_memory_store

LABELS = dict(
    profile="用户画像",
    project="项目记忆",
    episode="情景记忆",
    preference="回答偏好",
    habit="工作习惯",
)
revision = 0


def changed():
    global revision
    revision += 1


_vectors = OrderedDict()


def vectors(items):
    """One batch for uncached records. Cache hashes and vectors, never plaintext."""
    keys = [(r["id"], sha256(r["content"].encode()).digest()) for r in items]
    with lock:
        found = {k: _vectors[k] for k in keys if k in _vectors}
    missing = [
        (k, r["content"]) for k, r in zip(keys, items, strict=True) if k not in found
    ]
    if missing:
        values = embed_docs([text for _, text in missing])
        found.update({k: v for (k, _), v in zip(missing, values, strict=True)})
    with lock:
        _vectors.update(found)
        while len(_vectors) > 512:
            _vectors.popitem(last=False)
    return [found[k] for k in keys]


def selected(session, text):
    if not enabled(session):
        return []
    repo = Repository(session)
    with lock:
        rows = [
            r
            for r in repo.records(repo.policy()["shared"])
            if r["active"] and not r["review"] and r["state"] != "archived"
        ]
        store = get_memory_store()
        old = store.entries(repo.local)
    searchable = [
        r
        for r in rows
        if not r["pinned"]
        and r["kind"] != "profile"
        and not (r["kind"] == "project" and r["state"] in ("active", "pending"))
    ]
    if old or searchable:
        try:
            import numpy as np

            q = embed_query(text)
            if old:
                rows.extend(
                    dict(r, scope="workspace")
                    for r in store.recall(repo.local, text, k=15, query_vector=q)
                )
            for item, v in zip(searchable, vectors(searchable), strict=True):
                distance = 1 - float(np.dot(q, v)) / max(
                    1e-10, float(np.linalg.norm(q) * np.linalg.norm(v))
                )
                if distance <= MEMORY_MAX_DISTANCE:
                    item["distance"] = round(distance, 4)
        except Exception as exc:
            # Stable profile, project state and recent episodes survive embedding outages.
            logging.getLogger(__name__).warning(
                "semantic recall skipped (%s)", type(exc).__name__
            )
    counts = repo.frequencies([])
    for row in rows:
        row["uses"] = counts.get(row["id"], 0)
    return list(choose(rows))


def blocks(session, text):
    results = selected(session, text)
    if results:
        Repository(session).frequencies([r["id"] for r in results])
    groups = {}
    for r in results:
        name = LABELS.get(r["kind"], "长期记忆")
        groups.setdefault(name, []).append(r)
    output = []
    for name, items in groups.items():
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
                name, name + "（仅供参考）" + json.dumps(data, ensure_ascii=False), refs
            )
        )
    return output


class Recall:
    """Keep the original string API for callers outside Context."""

    def __call__(self, s, text):
        return "\n".join(b.content for b in blocks(s, text))

    def revision(self, s):
        return revision

    def blocks(self, s, text):
        return blocks(s, text)
