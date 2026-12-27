"""Pinned, CPU-only BGE inference. Importing this module never downloads a model."""

from functools import lru_cache
import threading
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
    options.intra_op_num_threads = 3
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
    for start in range(0, len(items), 8):
        rows = [tok.encode(x) for x in items[start : start + 8]]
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
                [list(getattr(r, key)) + [pad] * (width - len(r.ids)) for r in rows],
                dtype=np.int64,
            )
        yield session.run(None, arrays)[0]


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
