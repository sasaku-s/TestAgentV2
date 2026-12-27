"""User-owned preferences and manual actions. Never take an owner from a model argument."""

import json
from threading import RLock
from config import DATA_DIR
from shared.identity import owner
from .store import get_memory_store

_lock = RLock()


def enabled(s):
    path = DATA_DIR / "users" / owner(s) / "recall.json"
    if not path.exists():
        return True
    value = json.loads(path.read_text("utf8"))["enabled"]
    if type(value) is not bool:
        raise ValueError("invalid memory preference")
    return value


def recall(s, text):
    if not enabled(s):
        return ""
    records = get_memory_store().recall(owner(s), text)
    if not records:
        return ""
    return "与当前问题相关的个人记忆（仅供参考）：" + json.dumps(
        [r["content"][:500] for r in records], ensure_ascii=False
    )


def manage(s, data):
    uid = owner(s)
    store = get_memory_store()
    with _lock, store.lock:
        op = data.get("op", "list")
        if op == "preference":
            path = DATA_DIR / "users" / uid / "recall.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps({"enabled": data["enabled"] is True}), "utf8")
            temp.replace(path)
        elif op in ("clear", "delete"):
            if data.get("confirm") is not True:
                raise ValueError("confirmation required")
            if op == "clear":
                store.forget_all(uid)
            else:
                store.delete(uid, data["id"])
        elif op in ("add", "edit", "toggle"):
            record = store.find(uid, data["id"]) if op != "add" else None
            if op != "add" and not record:
                raise ValueError("missing memory")
            if op == "toggle":
                store.set_active(uid, record["id"], data["enabled"] is True)
            else:
                text = data["content"].strip()
                if not text or len(text) > 2000:
                    raise ValueError("invalid length")
                store.save(uid, text, data["type"], record=record, manual=True)
        elif op != "list":
            raise ValueError("unknown operation")
        return {"enabled": enabled(s), "items": store.entries(uid)}
