"""运行 python -m tests.perf_knowledge，使用临时文件和散列向量对比检索。"""

from statistics import median
from time import perf_counter

from tests.test_modules import root

# isort: split
from modules.knowledge.chroma_kb import ChromaDocumentStore


def main():
    """12 条短规则和 12 条长规则，每条都有独立的校验码。"""
    rows = []
    queries = []
    for i in range(24):
        path = root / f"rule{i}.md"
        code = f"zone{i:03d}"
        body = f"{code} 每周一次。"
        if i % 2:
            body += "每次清点物资后由值班员核对数量并登记在案。"
        path.write_text("## 制度\n" + body, "utf8")
        rows.append((path.name, path))
        queries.append((code, path.name))
    store = ChromaDocumentStore(root / "bench")
    store.sources = lambda: iter(rows)
    start = perf_counter()
    stats = store.sync()
    assert not stats["failed_files"]
    print(
        "chunks",
        stats["total_chunks"],
        "sync_ms",
        round((perf_counter() - start) * 1000),
    )
    store.search(queries[0][0], top_k=3)
    times = []
    # 检查来源和正文，防止只凭文件名或其他文档的相似词判为命中。
    for _ in range(3):
        correct = 0
        for code, name in queries:
            start = perf_counter()
            hits = store.search(code, top_k=3)
            times.append((perf_counter() - start) * 1000)
            correct += any(h["source"] == name and code in h["content"] for h in hits)
        print("hit@3", correct, "/", len(queries))
    print("median_ms", round(median(times), 2))


if __name__ == "__main__":
    main()
