"""python -m tests.perf_v231，隔离测量万块热更新，排除扫描、向量和数据库读写。"""

from tests.test_modules import root

# isort: split
from statistics import median
from time import perf_counter
from unittest.mock import Mock, patch

from modules.knowledge import chroma_kb as kb


def main():
    """预热同一快照，交替替换一个块。计数和耗时分开采集，避免 mock 调用干扰。"""
    store = kb.ChromaDocumentStore(root)
    n = 10000
    records = {
        "ids": [f"{i}#c0" for i in range(n)],
        "documents": [f"工程材料编号 {i} 检验合格 批次 {i}" for i in range(n)],
        "metadatas": [{"source": str(i), "chunk_index": 0} for i in range(n)],
    }
    col = Mock()
    col.get.return_value = records
    with patch.object(store, "_get_collection", return_value=col):
        previous = store._build_bm25_index()
    save = store._save_bm25_cache
    times = []
    writes = []

    def measured(tokens):
        start = perf_counter()
        save(tokens)
        writes.append((perf_counter() - start) * 1000)

    def update(i):
        change = {"0": [("0#c0", f"新批次 {i}", records["metadatas"][0])]}
        return store._build_bm25_index(previous, change)

    with patch.object(store, "_save_bm25_cache", measured):
        for i in range(7):
            start = perf_counter()
            previous = update(i)
            times.append((perf_counter() - start) * 1000)
    with (
        patch.object(kb, "_digest", wraps=kb._digest) as digest,
        patch.object(kb, "_tokenize", wraps=kb._tokenize) as tokenize,
    ):
        update(8)
        print("hash", digest.call_count, "tokenize", tokenize.call_count)
    print(
        "total_ms", round(median(times), 2), "gzip_write_ms", round(median(writes), 2)
    )


if __name__ == "__main__":
    main()
