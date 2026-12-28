"""启动器的独立检查入口。只能依赖标准库，不导入应用或加载用户配置。"""

import importlib.metadata as metadata
import importlib.util
from pathlib import Path
import re
import sys


def check(root):
    if sys.version_info < (3, 11) or sys.maxsize <= 2**32:
        return "请使用 64 位 Python 3.12 创建项目虚拟环境。"
    if sys.prefix == sys.base_prefix:
        return "未检测到有效的项目虚拟环境。"
    if not importlib.util.find_spec("pip"):
        return "项目环境缺少 pip，请先运行 .\\.venv\\Scripts\\python.exe -m ensurepip"
    missing = []
    try:
        from packaging.version import Version
    except ImportError:
        missing.append("packaging")
        Version = None
    for line in (root / "requirements.txt").read_text("utf8").splitlines():
        spec = re.fullmatch(r"([\w.-]+)>=(\S+)", line.strip())
        if not spec:
            continue
        name, minimum = spec.groups()
        try:
            installed = metadata.version(name)
        except metadata.PackageNotFoundError:
            missing.append(name)
            continue
        if Version and Version(installed) < Version(minimum):
            missing.append(line.strip())
    if missing:
        return "缺少依赖或版本过低：" + "、".join(missing)
    try:
        __import__('tkinter')
        __import__('sqlite3')
    except ImportError:
        return "请修复 Python 安装，勾选 Tcl/Tk 和 SQLite 支持。"
    return ""


if __name__ == "__main__":
    try:
        message = check(Path(__file__).resolve().parents[1])
    except Exception:
        message = "无法检查 Python 环境，请检查 requirements.txt 与虚拟环境。"
    if message:
        print(message)
        sys.exit(1)
