"""Desktop management endpoints. Module facilities are resolved via the registry."""

import json
from agent_core import Session
from shared.model_settings import settings, InvalidSettings


def manage(action, app, s, data):
    if action == "/manage/models":
        return settings(data.get("changes"))
    if not app:
        return {"setup": True}
    services = app.modules.services
    if action == "/manage/index":
        return app.index.state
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
        # Resolve evidence by scoped turn ID. Do not duplicate entire user messages in Chroma.
        for item in result["items"]:
            item.pop("user_id", None)
            if item.get("thread") and item.get("request"):
                source = Session(s.user, item["thread"], s.workspace)
                rows = app.agent.store.execute(
                    "SELECT body FROM turns WHERE sid=? AND rid=?",
                    (source.key, item["request"]),
                )
                if rows:
                    item["evidence"] = str(
                        json.loads(rows[0][0])[0]["data"]["content"]
                    )[:800]
        return result
    raise InvalidSettings("未知管理操作。")
