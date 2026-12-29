"""Trusted desktop actions. Only the session determines owner and workspace."""

import json

from config import DATA_DIR

from .database import lock
from .repository import Repository, enabled
from .schemas import new_record
from .store import get_memory_store


def _items(repo, store, shared, ids=None):
    legacy = [
        dict(
            r,
            legacy=True,
            scope="workspace",
            state="active",
            importance=0.5,
            pinned=False,
        )
        for r in store.entries(repo.local, ids=ids)
    ]
    return sorted(
        legacy + repo.records(shared, ids),
        key=lambda x: x.get("updated", x["created_at"]),
        reverse=True,
    )


def _edit(repo, store, items, data):
    op = data["op"]
    old = (
        next((r for r in items if r["id"] == data.get("id")), None)
        if op != "add"
        else None
    )
    if op != "add" and not old:
        raise ValueError("missing memory")
    legacy = old and old.get("legacy")
    if op == "delete":
        if legacy:
            store.delete(repo.local, old["id"])
            repo.changed()
        else:
            repo.delete(old)
        return
    if op == "toggle" and legacy:
        store.set_active(repo.local, old["id"], data["enabled"] is True)
        repo.changed()
        return
    if op in ("edit", "add"):
        item = new_record(data["content"].strip(), data["type"], manual=True)
        if old:
            for key in (
                "id",
                "created_at",
                "thread",
                "request",
                "origin",
                "active",
                "scope",
                "state",
                "importance",
                "pinned",
                "review",
            ):
                if key in old:
                    item[key] = old[key]
        item.update(
            scope=data.get("scope", item["scope"]),
            state=data.get("state", item["state"]),
            pinned=data.get("pinned", item["pinned"]) is True,
            importance=float(data.get("importance", item["importance"])),
        )
        if item["scope"] == "global" and not repo.policy()["shared"]:
            raise ValueError("sharing disabled")
        if any(
            r["id"] != item.get("id") and r["content"].strip() == item["content"]
            for r in items
        ):
            raise ValueError("duplicate")
    elif op == "toggle":
        item = dict(old, active=data["enabled"] is True)
    elif op == "approve" and old.get("review"):
        item = dict(old, review=False)
    else:
        raise ValueError("unknown operation")
    # Only explicit edits upgrade a legacy record. Keep the old copy until commit.
    repo.save(item, None if legacy else old, legacy=bool(legacy))
    if legacy:
        repo.recover(store, [old["id"]])


def manage(s, data):
    repo = Repository(s)
    store = get_memory_store()
    with lock, store.lock:
        repo.recover(store)
        op = data.get("op", "list")
        if op == "references":
            ids = data["ids"]
            if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                raise ValueError("invalid references")
            if not enabled(s) or not ids:
                return {"enabled": enabled(s), "items": []}
            items = _items(
                repo, store, repo.policy()["shared"], list(dict.fromkeys(ids))
            )
            return {
                "enabled": True,
                "items": [
                    {"id": r["id"], "content": r["content"], "active": True}
                    for r in items
                    if r.get("active", True)
                    and not r.get("review")
                    and r["state"] != "archived"
                ],
            }
        if op in ("clear", "delete", "approve") and data.get("confirm") is not True:
            raise ValueError("confirmation required")
        if op == "policy":
            repo.configure(data["mode"], data["shared"])
        elif op == "preference":
            path = DATA_DIR / "users" / repo.local / "recall.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps({"enabled": data["enabled"] is True}), "utf8")
            temp.replace(path)
            repo.changed()
        elif op == "clear":
            repo.clear_local([r["id"] for r in store.entries(repo.local)])
            repo.recover(store)
        elif op != "list":
            _edit(repo, store, _items(repo, store, repo.policy()["shared"]), data)
        policy = repo.policy()
        items = _items(repo, store, policy["shared"])
        for item in items:
            if item.pop("origin", repo.origin) != repo.origin:
                item.pop("thread", None)
                item.pop("request", None)
                item["external"] = True
        return dict(enabled=enabled(s), items=items, **policy)
