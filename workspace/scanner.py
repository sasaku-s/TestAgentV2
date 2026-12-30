"""预览、变动检测和两种索引共用同一套只读目录规则。"""

import os
from pathlib import Path
import stat
from fnmatch import fnmatch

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
    return dict(
        path=str(path),
        name=item["name"].strip()[:64] or path.name,
        deep=item.get("deep") is True,
        hidden=item.get("hidden") is True,
        types=types,
        exclude=item.get("exclude", "").strip()[:512],
    )


def fail(error):
    raise error


def walk(item):
    from shared.index_progress import tick

    root = Path(item["path"])
    if linked(root) or not root.is_dir() or root.resolve() != root:
        raise OSError("目录不可用")
    patterns = [s.strip().lower() for s in item["exclude"].split(";") if s.strip()]

    def allowed(path):
        name = path.name.lower()
        if linked(path) or name in SKIP or name.startswith(("~$", ".env")):
            return False
        if item["hidden"] and (
            name.startswith(".")
            or getattr(path.stat(), "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_HIDDEN
        ):
            return False
        return not any(
            fnmatch(name, p) or fnmatch(path.relative_to(root).as_posix().lower(), p)
            for p in patterns
        )

    for folder, dirs, files in os.walk(root, onerror=fail):
        base = Path(folder)
        dirs[:] = sorted(d for d in dirs if allowed(base / d)) if item["deep"] else []
        tick()
        for i, name in enumerate(sorted(files)):
            if i % 128 == 0:
                tick()
            p = base / name
            if p.suffix.lower()[1:] in item["types"] and allowed(p) and p.is_file():
                yield p.relative_to(root).as_posix(), p


def sources(mounts, extensions):
    for item in mounts:
        if item["enabled"]:
            for rel, path in walk(item):
                if path.suffix.lower() in extensions:
                    yield "mounts/" + item["id"] + "/" + rel, path


def snapshot(mounts):
    return {
        key: (s.st_size, s.st_mtime_ns)
        for key, path in sources(mounts, {"." + t for t in TYPES})
        for s in [path.stat()]
    }
