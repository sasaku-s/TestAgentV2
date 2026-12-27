"""Unify file metadata from module-owned scanners; client paths are never opened."""

from shared.file_manifest import load_manifest


def inventory(files, manifest_path, counts, failures):
    manifest = load_manifest(manifest_path)["files"]
    items = []
    for source, path in files:
        stat = path.stat()
        record = manifest.get(source, {})
        count = counts.get(source, 0)
        dirty = stat.st_size != record.get("size") or stat.st_mtime_ns != record.get(
            "mtime_ns"
        )
        error = failures.get(source)
        status = (
            "解析失败"
            if error
            else "待同步"
            if dirty
            else "已索引"
            if count
            else "无有效内容"
        )
        items.append(
            dict(
                source=source,
                name=path.name,
                size=stat.st_size,
                modified=int(stat.st_mtime),
                type=path.suffix[1:].upper(),
                status=status,
                count=count,
                error=error,
                uploaded=source.startswith("uploads/"),
            )
        )
    return items
