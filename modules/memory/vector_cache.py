"""按用户与模型保存结构化记忆向量。正文只参与计算摘要，不进入缓存表。"""

import logging
from collections import defaultdict
from hashlib import sha256

import numpy as np

import config

from .schemas import MemoryRecord


def model_key(*, legacy=False):
    # 只保存摘要，区分同名模型的不同服务，不写入端点或凭据。
    parts = (
        "v1",
        config.EMBED_PROVIDER,
        config.EMBED_MODEL,
        config.embedding_identity(legacy=legacy),
        config.QUERY_INSTRUCTION,
    )
    return sha256(repr(parts).encode()).hexdigest()


def read_cache(db, keys, shared):
    result = {}
    current, old = model_key(), model_key(legacy=True)
    for scope, schema in (("workspace", "main"), ("global", "shared")):
        if scope == "global" and not shared:
            continue
        for key, digest, blob, model in db.execute(
            f"SELECT id,digest,vector,model FROM {schema}.vectors WHERE owner=? AND model IN (?,?)",
            (keys[scope], current, old),
        ):
            item = (scope, key, digest)
            if model == current or item not in result:
                result[item] = (blob, model != current)
    return result


def encode(records: list[MemoryRecord], cache, keys, dimension, embed):
    """批量编码缺项；只有版本校验成功后，调用方才会提交返回的写入集。"""
    vectors = []
    missing = []
    updates = defaultdict(list)
    for index, row in enumerate(records):
        digest = sha256(row["content"].encode()).hexdigest()
        blob, legacy = cache.get((row["scope"], row["id"], digest), (None, False))
        if isinstance(blob, bytes) and len(blob) == 8 * dimension:
            vector = np.frombuffer(blob, dtype="<f8")
            if np.isfinite(vector).all():
                # 跟随调用方版本复核提交，避免读快照期间写入。
                if legacy:
                    scope = row["scope"]
                    updates[scope].append(
                        (keys[scope], row["id"], model_key(), digest, blob)
                    )
                vectors.append(vector)
                continue
        if blob is not None:
            logging.getLogger(__name__).warning("记忆向量缓存无效，重新编码")
        vectors.append(None)
        missing.append((index, row, digest))
    if missing:
        batch = embed([row["content"] for _, row, _ in missing])
        for (index, row, digest), value in zip(missing, batch, strict=True):
            v = np.asarray(value, dtype="<f8")
            if v.shape != (dimension,) or not np.isfinite(v).all():
                raise ValueError("invalid document vector")
            vectors[index] = v
            scope = row["scope"]
            updates[scope].append(
                (keys[scope], row["id"], model_key(), digest, v.tobytes())
            )
    return vectors, updates
