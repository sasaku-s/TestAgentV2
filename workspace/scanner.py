"""预览、变动检测和两种索引共用同一套只读目录规则。"""

import os
import stat
from fnmatch import fnmatch
from pathlib import Path

TYPES = ("md", "txt", "pdf", "docx", "csv", "xlsx")
SKIP = {".git", ".obsidian", ".trash", ".venv", "node_modules", "__pycache__"}


def linked(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def validate(item, blocked):
    raw = Path(item["path"].strip())
    if not raw.is_absolute() or str(raw).startswith(chr(92) * 2) or linked(raw):
        raise ValueError("请选择本机绝对目录，不能使用网络路径或链接。")
    path = raw.resolve(strict=True)
    if not path.is_dir() or path == Path(path.anchor):
        raise ValueError("请选择具体文件夹。")
    for other in blocked:
        other = Path(other).resolve()
        if path.is_relative_to(other) or other.is_relative_to(path):
            raise ValueError("目录与已有挂载或应用数据目录重叠。")
    types = sorted(set(item["types"]).intersection(TYPES))
    if not types:
        raise ValueError("至少选择一种文件类型。")
    return {
        "path": str(path),
        "name": item["name"].strip()[:64] or path.name,
        "deep": item.get("deep") is True,
        "hidden": item.get("hidden") is True,
        "types": types,
        "exclude": item.get("exclude", "").strip()[:512],
    }


def _entries(item):
    """复用 DirEntry 的无跟随属性，目录展开前再次检查链接，避免穿越挂载边界。"""
    from shared.index_progress import tick

    root = Path(item["path"])
    patterns = [s.strip().lower() for s in item["exclude"].split(";") if s.strip()]
    stack = [root]
    while stack:
        folder = stack.pop()
        tick()
        if linked(folder) or not folder.is_dir() or folder.resolve() != folder:
            raise OSError("目录不可用")
        children = []
        with os.scandir(folder) as entries:
            for i, entry in enumerate(sorted(entries, key=lambda e: e.name)):
                if i % 128 == 0:
                    tick()
                name = entry.name.lower()
                if (
                    name in SKIP
                    or name.startswith(("~$", ".env"))
                    or entry.is_symlink()
                ):
                    continue
                info = entry.stat(follow_symlinks=False)
                flags = getattr(info, "st_file_attributes", 0)
                if flags & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    continue
                if item["hidden"] and (
                    name.startswith(".") or flags & stat.FILE_ATTRIBUTE_HIDDEN
                ):
                    continue
                path = folder / entry.name
                rel = path.relative_to(root).as_posix()
                if any(fnmatch(name, p) or fnmatch(rel.lower(), p) for p in patterns):
                    continue
                if stat.S_ISDIR(info.st_mode) and item["deep"]:
                    children.append(path)
                elif (
                    stat.S_ISREG(info.st_mode)
                    and path.suffix.lower()[1:] in item["types"]
                ):
                    yield rel, path, info
        stack.extend(reversed(children))


def walk(item):
    for rel, path, _ in _entries(item):
        yield rel, path


def sources(mounts, extensions):
    for item in mounts:
        if item["enabled"]:
            for rel, path in walk(item):
                if path.suffix.lower() in extensions:
                    yield "mounts/" + item["id"] + "/" + rel, path


def snapshot(mounts):
    return {
        "mounts/" + item["id"] + "/" + rel: (info.st_size, info.st_mtime_ns)
        for item in mounts
        if item["enabled"]
        for rel, _, info in _entries(item)
    }
