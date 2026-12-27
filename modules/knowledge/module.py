from agent_core import Tool
from registry import Module

from . import manage
from .crag import feedback
from .store import get_document_store
from .tools import build_knowledge_tools


def register(fast, options):
    def startup(services):
        get_document_store().schema_cards = services.get("schema_cards")

    return Module(
        tools=[
            Tool(t, parallel=True, after=feedback(fast))
            for t in build_knowledge_tools()
        ],
        sync_order=10,
        extensions=("pdf", "md", "txt", "docx"),
        reindex=lambda source: get_document_store().sync(force=source),
        sync=lambda: get_document_store().sync(),
        startup=startup,
        services={
            "documents": manage.documents,
            "chunks": manage.chunks,
            "retrieval": manage.search,
        },
    )
