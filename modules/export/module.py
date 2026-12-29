from agent_core import Tool
from registry import Module
from shared.identity import owner

from .exporter import list_exports
from .service import build_services
from .tools import export_document_tool


def sidebar(st, s):
    for path in list_exports(owner(s)):
        st.download_button(
            path.name, path.read_bytes(), file_name=path.name, key=str(path)
        )


def register(fast, options):
    return Module(
        tools=[Tool(export_document_tool, writes=True)],
        sidebar=sidebar,
        services={
            "downloads": lambda s: list_exports(owner(s)),
            **build_services(fast),
        },
        commands={
            "/files": lambda s, arg: (
                "\n".join(str(p) for p in list_exports(owner(s))) or "暂无文件"
            )
        },
    )
