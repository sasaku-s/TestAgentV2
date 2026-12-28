"""Trusted desktop actions. Only the session determines owner and workspace."""

import json

from config import DATA_DIR

from .repository import Repository, enabled, lock, new_record
from .retrieval import changed
from .store import get_memory_store


def _items(repo, store, shared):
    legacy = [
        dict(
            r,
            legacy=True,
            scope="workspace",
            state="active",
            importance=0.5,
            pinned=False,
        )
        for r in store.entries(repo.local)
    ]
    return sorted(
        legacy + repo.records(shared),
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
        else:
            repo.delete(old)
        return
    if op == "toggle" and legacy:
        store.set_active(repo.local, old["id"], data["enabled"] is True)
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
    saved = repo.save(item, None if legacy else old)
    if legacy:
        try:
            store.delete(repo.local, old["id"])
        except Exception:
            repo.delete(saved)
            raise


def manage(s, data):
    repo = Repository(s)
    store = get_memory_store()
    with lock, store.lock:
        op = data.get("op", "list")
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
        elif op == "clear":
            store.forget_all(repo.local)
            repo.clear_local()
        elif op != "list":
            _edit(repo, store, _items(repo, store, repo.policy()["shared"]), data)
        if op != "list":
            changed()
        policy = repo.policy()
        items = _items(repo, store, policy["shared"])
        for item in items:
            if item.pop("origin", repo.origin) != repo.origin:
                item.pop("thread", None)
                item.pop("request", None)
                item["external"] = True
        return dict(enabled=enabled(s), items=items, **policy)
