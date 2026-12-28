"""目录清单仅保存用户明确选择的路径和模型偏好，绝不保存凭据。"""

import json, os, tempfile
from pathlib import Path
from uuid import uuid4
from .scanner import validate, walk


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf8", dir=path.parent, delete=False
    ) as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(f.name, path)


def blank(name):
    return dict(name=name, mounts=[], watch=True, models={})


class Catalog:
    def __init__(self, root, legacy=False, protected=()):
        self.root = Path(root)
        self.file = self.root / "workspaces.json"
        self.original = self.file.read_bytes() if self.file.exists() else None
        self.protected = [self.root, *protected]
        if self.file.exists():
            self.data = json.loads(self.file.read_text("utf8"))
            self.check()
        else:
            self.data = dict(
                active="legacy" if legacy else "",
                items={"legacy": blank("原有工作区")} if legacy else {},
            )

    def check(self):
        for key, profile in self.data["items"].items():
            if set(profile["models"]) - {
                "EMBED_PROVIDER",
                "EMBED_MODEL",
                "RERANK_PROVIDER",
                "RERANK_MODEL",
            }:
                raise ValueError("未知的模型配置")
            for item in profile["mounts"]:
                if (
                    len(item["id"]) != 32
                    or not item["id"].isalnum()
                    or not Path(item["path"]).is_absolute()
                ):
                    raise ValueError("挂载信息错误")
                for field in ("name", "deep", "hidden", "types", "exclude", "enabled"):
                    if field not in item:
                        raise ValueError("挂载规则不完整")
            if key != "legacy" and (len(key) != 32 or not key.isalnum()):
                raise ValueError("工作区编号错误")
            if not profile["name"] or not isinstance(profile["mounts"], list):
                raise ValueError("工作区配置损坏")
        if self.data["active"]:
            self.current

    @property
    def current(self):
        return self.data["items"][self.data["active"]]

    def apply(self, action, d):
        items = self.data["items"]
        if action in ("create", "rename"):
            name = d["name"].strip()
            if (
                not name
                or len(name) > 32
                or any(x["name"] == name for x in items.values())
            ):
                raise ValueError("名称为空、过长或已存在。")
            if action == "create":
                key = uuid4().hex
                items[key] = blank(name)
                self.data["active"] = key
            else:
                self.current["name"] = name
        elif action == "switch":
            if d["id"] not in items:
                raise ValueError("工作区不存在")
            self.data["active"] = d["id"]
        elif action == "watch":
            self.current["watch"] = d["enabled"] is True
        elif action == "models":
            # 自定义服务和密钥由全局设置管理。这里仅选择推理方式及模型名。
            prefs = {}
            for prefix, extra in [("EMBED", "hash"), ("RERANK", "none")]:
                mode = d[prefix]
                if mode not in ("", "api", "local", "onnx", extra):
                    raise ValueError("推理方式无效")
                if mode:
                    prefs[prefix + "_PROVIDER"] = mode
                    if mode in ("api", "local") and d[prefix + "_MODEL"].strip():
                        prefs[prefix + "_MODEL"] = d[prefix + "_MODEL"].strip()
            self.current["models"] = prefs
        else:
            mounts = self.current["mounts"]
            key = d.get("id", "")
            old = next((m for m in mounts if m["id"] == key), None)
            if key and not old:
                raise ValueError("挂载已变更，请刷新。")
            if action in ("preview", "mount"):
                blocked = self.protected + [m["path"] for m in mounts if m != old]
                m = validate(d, blocked)
                sample = []
                count = 0
                for rel, _ in walk(m):
                    count += 1
                    if len(sample) < 5:
                        sample.append(rel)
                if action == "preview":
                    return dict(count=count, sample=sample)
                m.update(id=key or uuid4().hex, enabled=True)
                if old:
                    mounts.remove(old)
                mounts.append(m)
            elif old and action == "detach":
                # 最后一个目录解除后也须等待旧索引清理完成才能检索。
                self.current["managed"] = True
                mounts.remove(old)
            elif old and action == "toggle":
                old["enabled"] = not old["enabled"]
            else:
                raise ValueError("未知操作")
        self.check()
        # 不覆盖另一启动器或外部编辑器保存的更新。
        if self.file.exists() and self.file.read_bytes() != self.original:
            raise ValueError("工作区配置已被修改，请重新启动。")
        save(self.file, self.data)
        self.original = self.file.read_bytes()
