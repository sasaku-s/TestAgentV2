"""Pinned, CPU-only BGE inference. Importing this module never downloads a model."""

import os
import threading
from functools import lru_cache

import numpy as np

from config import MODEL_CACHE_DIR

EMBED = "bge-small-zh-v1.5"
RANK = "bge-reranker-base"
_lock = threading.RLock()


@lru_cache(maxsize=2)
def _load(name):
    import onnxruntime as ort
    from tokenizers import Tokenizer, Truncation

    path = MODEL_CACHE_DIR / name
    tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
    tokenizer.truncation = Truncation(max_length=512)
    options = ort.SessionOptions()
    # 自动值兼顾小核设备；配置错误时回落到自动值，不使离线索引启动失败。
    default_threads = min(4, max(1, (os.cpu_count() or 4) // 2))
    try:
        threads = int(os.getenv("V2_ONNX_THREADS", str(default_threads)))
    except ValueError:
        threads = default_threads
    options.intra_op_num_threads = max(1, min(32, threads))
    session = ort.InferenceSession(
        str(path / "model_quantized.onnx"),
        sess_options=options,
        providers=["CPUExecutionProvider"],
    )
    return tokenizer.compile(), session


def infer(name, items):
    # BERT uses pad id 0, XLM-R uses 1. Do not pad short inputs to 512.
    with _lock:
        tok, session = _load(name)
    # 有界窗口排序，输出只保留 CLS 或标量，避免累积整批隐藏层。
    for start in range(0, len(items), 64):
        encoded = [tok.encode(x) for x in items[start : start + 64]]
        order = sorted(range(len(encoded)), key=lambda i: len(encoded[i].ids))
        result = [None] * len(encoded)
        for offset in range(0, len(order), 8):
            indices = order[offset : offset + 8]
            rows = [encoded[i] for i in indices]
            width = max(len(r.ids) for r in rows)
            arrays = {}
            for field in session.get_inputs():
                key = {
                    "input_ids": "ids",
                    "attention_mask": "attention_mask",
                    "token_type_ids": "type_ids",
                }[field.name]
                pad = int(name == RANK and key == "ids")
                arrays[field.name] = np.array(
                    [
                        list(getattr(r, key)) + [pad] * (width - len(r.ids))
                        for r in rows
                    ],
                    dtype=np.int64,
                )
            states = session.run(None, arrays)[0]
            for i, state in zip(indices, states, strict=True):
                result[i] = state[:1].copy() if name == EMBED else state.copy()
        yield np.stack(result)


def vectors(texts):
    result = []
    for states in infer(EMBED, texts):
        cls = states[:, 0, :]
        result.extend(
            (
                cls / np.maximum(np.linalg.norm(cls, axis=1, keepdims=True), 1e-10)
            ).tolist()
        )
    return result


def scores(query, documents):
    # Convert unbounded cross-encoder logits to the same 0..1 scale as CRAG.
    return [
        float(v)
        for batch in infer(RANK, [(query, d) for d in documents])
        for v in 1 / (1 + np.exp(-np.clip(batch.flatten(), -40, 40)))
    ]
