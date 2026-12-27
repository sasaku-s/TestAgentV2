from functools import lru_cache


@lru_cache(maxsize=1)
def get_memory_store():
    from .chroma_memory import ChromaMemoryStore

    return ChromaMemoryStore()
