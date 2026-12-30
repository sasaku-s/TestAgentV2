"""
【模块 2：向量计算模块 embedder.py】
支持双模式可插拔：
- EMBED_PROVIDER=local：懒加载本地 SentenceTransformer（仅 local 模式才导入 torch/sentence_transformers）
- EMBED_PROVIDER=api：调用标准 OpenAI 兼容 /embeddings 接口，零本地模型依赖
"""

import math
import threading
from collections import OrderedDict
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextvars import copy_context
from functools import lru_cache
from hashlib import sha256
from time import monotonic

from config import (
    EMBED_API_BASE,
    EMBED_API_KEY,
    EMBED_BATCH_SIZE,
    EMBED_MAX_CONCURRENCY,
    EMBED_MAX_RETRIES,
    EMBED_MODEL,
    EMBED_PROVIDER,
    LLM_API_KEY,
    LLM_BASE_URL,
    MODEL_CACHE_DIR,
    QUERY_INSTRUCTION,
)
from shared import index_progress as progress
from shared.http_client import get_http_client, post_json


# ==================== 【块 1】本地模型懒加载（按需导入 sentence_transformers） ====================
@lru_cache(maxsize=1)
def _get_local_model():
    """仅在 local 模式下才导入 SentenceTransformer，API 模式完全不触发 PyTorch 加载。"""
    from sentence_transformers import SentenceTransformer

    try:
        return SentenceTransformer(
            EMBED_MODEL,
            cache_folder=str(MODEL_CACHE_DIR),
            local_files_only=True,
        )
    except Exception:
        return SentenceTransformer(
            EMBED_MODEL,
            cache_folder=str(MODEL_CACHE_DIR),
        )


# ==================== 【块 2】OpenAI 兼容 /embeddings API 客户端 ====================
def _embed_batch(client, url, headers, batch, abort_event=None):
    """并发批次共享请求预算，兄弟任务失败时中止等待。"""
    job = progress.current.get()
    if job:
        job.tick("api")
    payload = post_json(
        client,
        url,
        headers,
        {"model": EMBED_MODEL, "input": batch},
        retries=EMBED_MAX_RETRIES,
        abort=abort_event if abort_event is not None else (job.stop if job else None),
        **({"emit": progress.api_event} if job else {}),
    )
    items = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(items, list) or len(items) != len(batch):
        actual = len(items) if isinstance(items, list) else "非列表"
        raise RuntimeError(
            f"Embedding API 返回条数异常：期望 {len(batch)}，实际 {actual}"
        )
    try:
        ordered = sorted(items, key=lambda item: int(item["index"]))
        indices = [int(item["index"]) for item in ordered]
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("Embedding API 返回缺少合法的 index 字段。") from exc
    if indices != list(range(len(batch))):
        raise RuntimeError(f"Embedding API 返回 index 不连续：{indices}")
    vectors = [item["embedding"] for item in ordered]
    if job:
        with job.lock:
            job.embedded += len(batch)
        job.tick("api", True)
    return vectors


def _embed_via_api(texts: list[str]) -> list[list[float]]:
    api_base = (EMBED_API_BASE or LLM_BASE_URL).rstrip("/")
    api_key = EMBED_API_KEY or LLM_API_KEY
    if not api_base:
        raise RuntimeError(
            "EMBED_PROVIDER=api 时必须配置 EMBED_API_BASE（或 LLM_BASE_URL）。"
        )
    if not api_key:
        raise RuntimeError(
            "EMBED_PROVIDER=api 时必须配置 EMBED_API_KEY（或 LLM_API_KEY）。"
        )

    url = api_base if api_base.endswith("/embeddings") else f"{api_base}/embeddings"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    client = get_http_client()

    batches = [
        texts[i : i + EMBED_BATCH_SIZE] for i in range(0, len(texts), EMBED_BATCH_SIZE)
    ]
    if not batches:
        return []
    if len(batches) == 1 or EMBED_MAX_CONCURRENCY <= 1:
        vectors: list[list[float]] = []
        for batch in batches:
            vectors.extend(_embed_batch(client, url, headers, batch))
        return vectors

    workers = min(EMBED_MAX_CONCURRENCY, len(batches))
    slots: list[list[list[float]] | None] = [None] * len(batches)
    abort_event = threading.Event()
    with ThreadPoolExecutor(
        max_workers=workers, thread_name_prefix="embed"
    ) as executor:
        # 滚动窗口提交：在途任务数始终不超过并发上限；任一任务失败后不再提交新批次。
        pending = {}
        next_idx = 0
        try:
            while next_idx < len(batches) and len(pending) < workers:
                pending[
                    executor.submit(
                        copy_context().run,
                        _embed_batch,
                        client,
                        url,
                        headers,
                        batches[next_idx],
                        abort_event,
                    )
                ] = next_idx
                next_idx += 1
            while pending:
                # 只在索引任务中轮询取消。正在发送的 HTTP 请求由有限超时收尾。
                job = progress.current.get()
                if job:
                    job.tick()
                done, _ = wait(
                    pending, timeout=0.5 if job else None, return_when=FIRST_COMPLETED
                )
                for future in done:
                    idx = pending.pop(future)
                    slots[idx] = future.result()
                    if next_idx < len(batches):
                        pending[
                            executor.submit(
                                copy_context().run,
                                _embed_batch,
                                client,
                                url,
                                headers,
                                batches[next_idx],
                                abort_event,
                            )
                        ] = next_idx
                        next_idx += 1
        except BaseException:
            abort_event.set()
            for future in pending:
                future.cancel()
            raise

    ordered_batches: list[list[list[float]]] = []
    for slot in slots:
        if slot is None:
            raise RuntimeError("Embedding 并发任务未全部完成。")
        ordered_batches.append(slot)
    return [vector for batch_vectors in ordered_batches for vector in batch_vectors]


# ==================== 【块 3】统一对外向量化接口 ====================
def lexical(text):
    """Offline character and bigram features, no model download."""
    import hashlib

    values = [0.0] * 1024
    text = "".join(text.casefold().split()) or " "
    for n in (1, 2):
        for i in range(len(text) - n + 1):
            index = int.from_bytes(
                hashlib.blake2s(text[i : i + n].encode(), digest_size=4).digest(),
                "little",
            ) % len(values)
            values[index] += 1
    norm = math.sqrt(sum(x * x for x in values))
    return [x / norm for x in values]


def embed_docs(texts: list[str]) -> list[list[float]]:
    """给一批文档块算向量。"""
    if not texts:
        return []
    if EMBED_PROVIDER == "hash":
        return [lexical(t) for t in texts]
    if EMBED_PROVIDER == "onnx":
        from .neural import vectors

        return vectors(texts)
    if EMBED_PROVIDER == "local":
        vecs = _get_local_model().encode(
            texts,
            normalize_embeddings=True,
            batch_size=32,
            show_progress_bar=False,
        )
        return vecs.tolist()
    if EMBED_PROVIDER == "api":
        return _embed_via_api(texts)
    raise ValueError(f"不支持的 EMBED_PROVIDER：{EMBED_PROVIDER}（可选：local / api）")


def _compute_query(question: str) -> list[float]:
    """给用户提问算向量；使用 BGE 系列模型时自动拼接官方检索指令。"""
    text = (
        f"{QUERY_INSTRUCTION}{question}"
        if QUERY_INSTRUCTION and "bge" in EMBED_MODEL.lower()
        else question
    )
    if EMBED_PROVIDER == "hash":
        return lexical(question)
    if EMBED_PROVIDER == "onnx":
        from .neural import vectors

        return vectors([text])[0]
    if EMBED_PROVIDER == "local":
        vec = _get_local_model().encode(
            text,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return vec.tolist()
    if EMBED_PROVIDER == "api":
        return _embed_via_api([text])[0]
    raise ValueError(f"不支持的 EMBED_PROVIDER：{EMBED_PROVIDER}（可选：local / api）")


# 仅缓存摘要键和不可变向量，隔离工作区用户。未提供可信作用域的调用不缓存。
_queries = OrderedDict()
_pending = {}
_query_lock = threading.Lock()


def embed_query(question: str, *, scope=None) -> list[float]:
    """相同查询只允许一个计算者；异常唤醒等待者但不进入缓存。"""
    if not scope:
        return _compute_query(question)
    key = (
        scope,
        EMBED_PROVIDER,
        EMBED_MODEL,
        EMBED_API_BASE or LLM_BASE_URL,
        QUERY_INSTRUCTION,
        sha256(question.encode()).digest(),
    )
    with _query_lock:
        hit = _queries.get(key)
        if hit and hit[0] > monotonic():
            _queries.move_to_end(key)
            return list(hit[1])
        future = _pending.get(key)
        leader = future is None
        if leader:
            future = _pending[key] = Future()
    if not leader:
        return list(future.result(timeout=120))
    try:
        vector = tuple(_compute_query(question))
        with _query_lock:
            if 0 < len(vector) <= 8192:
                _queries[key] = (monotonic() + 300, vector)
                _queries.move_to_end(key)
                if len(_queries) > 128:
                    _queries.popitem(last=False)
        future.set_result(vector)
        return list(vector)
    except BaseException as exc:
        future.set_exception(exc)
        raise
    finally:
        with _query_lock:
            _pending.pop(key, None)
