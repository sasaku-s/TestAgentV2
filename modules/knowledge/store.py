from functools import lru_cache


@lru_cache(maxsize=1)
def get_document_store():
    from .chroma_kb import ChromaDocumentStore

    return ChromaDocumentStore()
