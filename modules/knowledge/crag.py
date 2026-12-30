import json

from langchain_core.messages import HumanMessage, SystemMessage

from agent_core.tools import Result, read_lease
from config import CRAG_MIN_SCORE, KB_TOP_K
from shared.sync import IndexUnavailable

from .store import get_document_store


def feedback(fast):
    def after(value, call, messages, previous):
        text, metrics = value
        result = {"content": text}
        score = metrics["max_rerank_score"]
        low = (
            not metrics["hit_count"]
            or (score is not None and score < CRAG_MIN_SCORE)
            or (score is None and (metrics["max_rrf_score"] or 0) < 0.015)
        )
        if not low or metrics["short_circuited"]:
            return Result(True, result, diagnostics=metrics)
        try:
            prompt = {
                "recent": [str(m.text)[:500] for m in previous[-4:]],
                "question": messages[0].content,
                "query": call["args"]["query"],
            }
            reply = fast.invoke(
                [
                    SystemMessage(
                        content="结合本轮问题和已解析的检索词，只返回一次替代检索短语。"
                    ),
                    HumanMessage(content=json.dumps(prompt, ensure_ascii=False)),
                ]
            )
            query = str(reply.text).strip()[:300]
            if query and query != prompt["query"]:
                # 改写期间同步可能已启动，拒绝在写入中读取半成品。
                with read_lease():
                    hits = get_document_store().search(query=query, top_k=KB_TOP_K)
                result["supplement"] = [
                    {k: h.get(k) for k in ("title", "section", "content")} for h in hits
                ]
        except IndexUnavailable:
            result["supplement_skipped"] = "索引正在同步，仅使用首次检索结果"
        except Exception:  # noqa: BLE001 — 辅助服务失败时保留首次检索并标明降级
            result["rewrite_failed"] = True
        return Result(True, result, diagnostics=metrics)

    return after
