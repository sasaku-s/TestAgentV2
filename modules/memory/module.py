from agent_core import Tool
from registry import Module

from .manage import enabled, manage, recall as auto_recall
from .tools import build_memory_tools


def register(fast, options):
    remember, recall, clear = build_memory_tools(fast)
    return Module(
        tools=[
            Tool(remember, writes=True),
            Tool(recall, parallel=True, visible=enabled),
            Tool(clear, approval=True, writes=True),
        ],
        services={"memory_manager": manage},
        recall=auto_recall,
    )
