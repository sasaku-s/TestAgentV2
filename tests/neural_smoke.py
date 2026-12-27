"""Standalone real CPU inference check; no .env, project data or network required."""

from pathlib import Path
import os
import tempfile
import sys


def run():
    project = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(project))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        docs = root / "docs"
        docs.mkdir()
        (root / "workspace.yaml").write_text("name: test", "utf8")
        os.environ.update(
            TESTAGENT_V2_ISOLATED="1",
            V2_STORAGE_DIR=tmp,
            V2_CHROMA_DIR=str(root / "chroma"),
            V2_WORKSPACE_CONFIG=str(root / "workspace.yaml"),
            V2_KNOWLEDGE_BASE_DIR=str(docs),
            V2_MODEL_CACHE_DIR=str(project / "models"),
            EMBED_PROVIDER="onnx",
            RERANK_PROVIDER="onnx",
            LLM_API_KEY="mock",
            ANONYMIZED_TELEMETRY="False",
        )
        from modules.knowledge.store import get_document_store
        from shared.neural import scores, vectors
        from modules.memory.store import get_memory_store

        question = "工人如何做好头部防护？"
        samples = [
            "进入施工场地的工人应佩戴安全帽，并在使用前检查帽带是否完好。",
            "报销发票在周一交给财务部统一核算，按项目日期分别归档。",
        ]
        for i, text in enumerate(samples):
            (docs / f"item{i}.txt").write_text(text, "utf8")
        assert len(vectors([question])[0]) == 512
        positive, negative = scores(question, samples)
        assert positive > negative
        store = get_document_store()
        assert store.sync()["updated_files"] == 2
        assert store.sync()["skipped_files"] == 2
        results = store.search(question, diagnostic=True)
        assert (
            results
            and results[0]["source"] == "item0.txt"
            and "rerank_score" in results[0]
        )
        mem = get_memory_store()
        mem.remember("reader", "回答先给结论")
        assert mem.recall("reader", "回答先给结论")
        print(
            "BGE CPU: 512 dimensions; positive %.4f, negative %.4f; top-1, recall and sync passed"
            % (positive, negative)
        )


if __name__ == "__main__":
    run()
