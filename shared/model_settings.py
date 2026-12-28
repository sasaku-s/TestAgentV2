"""Local model editor. The browser never receives stored credentials."""

import io
import os
import tempfile
import threading
from urllib.parse import urlsplit
from dotenv.parser import parse_stream
import config

_lock = threading.Lock()
FIELDS = (
    "LLM_MODEL",
    "LLM_BASE_URL",
    "FAST_LLM_MODEL",
    "FAST_LLM_BASE_URL",
    "EMBED_PROVIDER",
    "RERANK_PROVIDER",
    "EMBED_MODEL",
    "RERANK_MODEL",
    "EMBED_API_BASE",
    "RERANK_API_BASE",
)
KEYS = ("LLM_API_KEY", "FAST_LLM_API_KEY", "EMBED_API_KEY", "RERANK_API_KEY")


class InvalidSettings(ValueError):
    pass


def endpoint(value):
    u = urlsplit(value)
    if (
        not u.hostname
        or u.username
        or u.password
        or u.query
        or u.fragment
        or any(c in value for c in " \\")
    ):
        raise InvalidSettings("地址不能带账号、查询参数或空格。")
    if u.scheme != "https" and not (
        u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1")
    ):
        raise InvalidSettings("外部服务需使用 HTTPS。")
    return value.rstrip("/")


def settings(changes=None, path=None, *, create_only=False):
    if path is None:
        path = (
            config.DATA_DIR
            if os.environ.get("TESTAGENT_V2_ISOLATED")
            else config.PROJECT_DIR
        ) / ".env"
    with _lock:
        if create_only and os.path.lexists(path):
            raise InvalidSettings("检测到已有 .env，未覆盖。请重新启动以沿用该配置。")
        raw = path.read_bytes() if path.exists() else b""
        parts = list(parse_stream(io.StringIO(raw.decode("utf-8-sig"))))
        saved = {}
        for item in parts:
            if item.error or (item.key in saved and item.key in FIELDS + KEYS):
                raise InvalidSettings(".env 格式错误或字段重复，未改动原件。")
            if item.key:
                saved[item.key] = item.value or ""
        defaults = {
            "LLM_BASE_URL": config.LLM_BASE_URL,
            "LLM_MODEL": config.LLM_MODEL,
            "EMBED_PROVIDER": config.EMBED_PROVIDER,
            "RERANK_PROVIDER": config.RERANK_PROVIDER,
        }
        values = {k: saved.get(k, defaults.get(k, "")) for k in FIELDS}
        if changes is None:
            for key in FIELDS:
                if key.endswith(("_URL", "_BASE")) and values[key]:
                    try:
                        endpoint(values[key])
                    except ValueError:
                        values[key] = ""
            return dict(
                values=values,
                configured={k: bool(saved.get(k) or os.environ.get(k)) for k in KEYS},
            )
        if set(changes) - set(FIELDS + KEYS):
            raise InvalidSettings("不支持的字段")
        # Blank key inputs always mean keep. New hosts cannot inherit old credentials.
        update = {
            k: v.strip() for k, v in changes.items() if k not in KEYS or v.strip()
        }
        if any(
            any(c in v for c in ("\r", "\n", "\x00", "'", "${", "\\"))
            for v in update.values()
        ):
            raise InvalidSettings("字段中含不支持的控制符或引号。")
        next_values = values | update
        if not next_values["LLM_MODEL"] or not next_values["LLM_BASE_URL"]:
            raise InvalidSettings("请填写主模型和地址。")
        for key, secret in zip(
            ("LLM_BASE_URL", "FAST_LLM_BASE_URL", "EMBED_API_BASE", "RERANK_API_BASE"),
            KEYS,
        ):
            new = next_values[key]
            if new and key in update:
                endpoint(new)
            if (
                new.rstrip("/") != values[key].rstrip("/")
                and secret not in update
                and (new or key == "FAST_LLM_BASE_URL")
            ):
                raise InvalidSettings("更换服务地址时，请同时提供对应的新密钥。")
        for prefix in ("EMBED", "RERANK"):
            provider = next_values[prefix + "_PROVIDER"]
            if provider not in (
                "local",
                "api",
                "onnx",
                "hash" if prefix == "EMBED" else "none",
            ):
                raise InvalidSettings("未知推理方式")
            if (
                provider == "api"
                and any(k.startswith(prefix + "_") for k in update)
                and not all(next_values[prefix + k] for k in ("_MODEL", "_API_BASE"))
            ):
                raise InvalidSettings("API 模式需要独立的模型名和地址。")

        def fmt(key):
            return key + "='" + update[key] + "'\n"

        output = "".join(
            fmt(p.key) if p.key in update else p.original.string for p in parts
        )
        output += "\n" + "".join(fmt(k) for k in update if k not in saved)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            tmp.write(output.encode("utf8"))
        try:
            if (path.read_bytes() if path.exists() else b"") != raw:
                raise InvalidSettings("配置已变化，请重新打开。")
            if create_only:
                # Windows 的 rename 在目标已存在时失败。其他平台用硬链接保证同样语义。
                try:
                    if os.name == "nt":
                        os.rename(tmp.name, path)
                    else:
                        os.link(tmp.name, path)
                except FileExistsError:
                    raise InvalidSettings(
                        "已有 .env，原文件已保留，请重新启动。"
                    ) from None
            else:
                os.replace(tmp.name, path)
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)
        return {"restart": True}
