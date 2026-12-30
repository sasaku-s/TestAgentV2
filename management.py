"""Desktop management endpoints. Module facilities are resolved via the registry."""

import json

from agent_core import Session
from shared.model_settings import InvalidSettings, settings


def manage(action, app, s, data):
    if action == "/manage/models":
        return settings(data.get("changes"))
    if not app:
        return {"setup": True}
    services = app.modules.services
    if action == "/manage/exports":
        if "file_manager" not in services:
            raise InvalidSettings("未启用导出模块。")
        return services["file_manager"](s, data, app.agent.store)
    if action == "/manage/index":
        return app.index.diagnostic()
    if action == "/manage/library":
        entries = []
        for key, kind in (("documents", "doc"), ("sheets", "table")):
            if key in services:
                entries.extend(dict(item, kind=kind) for item in services[key]())
        return {
            "items": sorted(entries, key=lambda x: -x["modified"]),
            "sync": app.index.state,
            "search": "retrieval" in services,
        }
    if action == "/manage/reindex":
        return {"stats": app.index.run(data["source"])}
    if action == "/manage/preview":
        key = "chunks" if data["kind"] == "doc" else "sheet_preview"
        return {"items": services[key](data["source"])}
    if action == "/manage/search":
        query = data["query"].strip()
        if not query or len(query) > 1000:
            raise InvalidSettings("请填写 1 至 1000 字的问题。")
        return {"hits": services["retrieval"](query, data.get("source"))}
    if action == "/manage/propose":
        if data.get("confirm") is not True:
            raise InvalidSettings("请先确认整理当前对话。")
        # Use only archived user text from this exact session, never browser-provided excerpts.
        rows = app.agent.store.execute(
            "SELECT seq,rid,body FROM turns WHERE sid=? ORDER BY seq DESC LIMIT 4",
            (s.key,),
        )
        sources = {
            i: (rid, str(json.loads(body)[0]["data"]["content"]))
            for i, rid, body in reversed(rows)
        }
        return {"added": services["memory_proposals"](s, sources)}
    if action == "/manage/memory":
        result = services["memory_manager"](s, data)
        # 批量查询仅使用当前工作区、当前用户的会话，不接受客户端给出的 sid。
        sources = []
        for item in result["items"]:
            item.pop("user_id", None)
            if item.get("thread") and item.get("request"):
                key = (
                    Session(s.user, item["thread"], s.workspace).key,
                    item["request"],
                )
                sources.append((item, key))
        if sources:
            evidence = app.agent.store.evidence(key for _, key in sources)
            for item, key in sources:
                if key in evidence:
                    item["evidence"] = evidence[key]
        return result
    raise InvalidSettings("未知管理操作。")
