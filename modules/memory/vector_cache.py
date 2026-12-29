"""按用户与模型保存结构化记忆向量。正文只参与计算摘要，不进入缓存表。"""

import logging
from collections import defaultdict
from hashlib import sha256

import numpy as np

import config

from .schemas import MemoryRecord


def model_key():
    # 只保存摘要，区分同名模型的不同服务，不写入端点或凭据。
    parts = (
        "v1",
        config.EMBED_PROVIDER,
        config.EMBED_MODEL,
        (config.EMBED_API_BASE or config.LLM_BASE_URL)
        if config.EMBED_PROVIDER == "api"
        else str(config.MODEL_CACHE_DIR),
        config.QUERY_INSTRUCTION,
    )
    return sha256(repr(parts).encode()).hexdigest()


def read_cache(db, keys, shared):
    result = {}
    for scope, schema in (("workspace", "main"), ("global", "shared")):
        if scope == "global" and not shared:
            continue
        for key, digest, blob in db.execute(
            f"SELECT id,digest,vector FROM {schema}.vectors WHERE owner=? AND model=?",
            (keys[scope], model_key()),
        ):
            result[(scope, key, digest)] = blob
    return result


def encode(records: list[MemoryRecord], cache, keys, dimension, embed):
    """批量编码缺项；只有版本校验成功后，调用方才会提交返回的写入集。"""
    vectors = []
    missing = []
    updates = defaultdict(list)
    for index, row in enumerate(records):
        digest = sha256(row["content"].encode()).hexdigest()
        blob = cache.get((row["scope"], row["id"], digest))
        if isinstance(blob, bytes) and len(blob) == 8 * dimension:
            vector = np.frombuffer(blob, dtype="<f8")
            if np.isfinite(vector).all():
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
