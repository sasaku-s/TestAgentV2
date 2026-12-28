from agent_core import Tool
from registry import Module

from .extractor import Organizer
from .manage import manage
from .repository import enabled
from .retrieval import Recall
from .tools import build_memory_tools


def register(fast, options):
    remember, recall, clear = build_memory_tools(fast)
    organizer = Organizer(fast)
    return Module(
        tools=[
            Tool(remember, writes=True),
            Tool(
                recall, parallel=True, visible=enabled, allowed=lambda s, _: enabled(s)
            ),
            Tool(clear, approval=True, writes=True),
        ],
        services={
            "memory_manager": manage,
            "memory_proposals": organizer.propose_recent,
        },
        recall=Recall(),
        organizer=organizer,
    )
