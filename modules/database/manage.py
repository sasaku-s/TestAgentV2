from collections import Counter
from shared.library import inventory
from . import get_table_store
from .duckdb_store import TABULAR_MANIFEST_FILENAME


def tables():
    store = get_table_store()
    counts = Counter(card["source_file"] for card in store.build_schema_cards())
    return inventory(
        store._collect_tabular_files(),
        store.db_path.parent / TABULAR_MANIFEST_FILENAME,
        counts,
        getattr(store, "failures", {}),
    )


def preview(source):
    store = get_table_store()
    return [
        store.describe_table(c["table_name"])
        for c in store.build_schema_cards()
        if c["source_file"] == source
    ]
