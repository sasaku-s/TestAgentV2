"""Preview indexed chunks, not a second parse of the source file."""

from collections import Counter
from shared.library import inventory
from .store import get_document_store


def documents():
    from .chroma_kb import SYNC_MANIFEST_FILENAME

    store = get_document_store()
    meta = store._get_collection().get(include=["metadatas"])["metadatas"]
    return inventory(
        store.sources(),
        store.chroma_dir / SYNC_MANIFEST_FILENAME,
        Counter(m["source"] for m in meta),
        getattr(store, "failures", {}),
    )


def chunks(source):
    col = get_document_store()._get_collection()
    data = col.get(where={"source": source}, include=["documents", "metadatas"])
    return sorted(
        [
            dict(index=m["chunk_index"], section=m["section"], text=text)
            for text, m in zip(data["documents"], data["metadatas"])
        ],
        key=lambda c: c["index"],
    )


def search(query, source=None):
    store = get_document_store()
    return store.search(query=query, top_k=6, source=source, diagnostic=True)
