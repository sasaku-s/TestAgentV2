"""首次启动只创建新文件。任何已有配置（含空文件）均由用户自己维护。"""

import importlib.util
import os
import sys

import config
from shared.model_settings import InvalidSettings, settings

ONNX = {"EMBED": "bge-small-zh-v1.5", "RERANK": "bge-reranker-base"}


def status(root=None, models=None):
    root = root or config.PROJECT_DIR
    models = models or config.MODEL_CACHE_DIR
    # 不解析或向页面返回用户已有文件和密钥。
    if os.path.lexists(root / ".env"):
        return {"needed": False}
    return {
        "needed": True,
        "python": sys.version.split()[0],
        "onnx": {
            prefix: all(
                (models / name / f).is_file()
                for f in ("tokenizer.json", "model_quantized.onnx")
            )
            for prefix, name in ONNX.items()
        },
        "local": importlib.util.find_spec("sentence_transformers") is not None,
    }


def create(values, root=None):
    path = (root or config.PROJECT_DIR) / ".env"
    data = {}

    def required(key):
        value = values.get(key)
        if not isinstance(value, str) or not value.strip():
            raise InvalidSettings("请填写 " + key + "。")
        data[key] = value.strip()

    for field in ("LLM_MODEL", "LLM_BASE_URL", "LLM_API_KEY"):
        required(field)
    for prefix in ONNX:
        key = prefix + "_PROVIDER"
        required(key)
        if data[key] in ("api", "local"):
            required(prefix + "_MODEL")
        if data[key] == "api":
            required(prefix + "_API_BASE")
            required(prefix + "_API_KEY")
    # 与普通模型设置共用 URL、端点换钥和 dotenv 转义校验。
    return settings(data, path, create_only=True)
