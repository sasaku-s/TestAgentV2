from registry import Module
from agent_core import Tool

from . import get_data_manager, get_table_store
from . import manage
from .tools import build_sql_tools


def sidebar(st, s):
    if st.button("查看可用数据表"):
        with st.expander("表清单", expanded=True):
            for item in get_data_manager().list_tables():
                st.text(item["source"] + " · " + item["table_name"])


def register(fast, options):
    return Module(
        tools=[Tool(t, parallel=True) for t in build_sql_tools()],
        extensions=("csv", "xlsx"),
        sidebar=sidebar,
        reindex=lambda source: get_table_store().sync(force=source),
        sync=lambda: get_table_store().sync(),
        services={
            "sheets": manage.tables,
            "sheet_preview": manage.preview,
            "tables": lambda: get_data_manager().list_tables(),
            "schema_cards": lambda: get_table_store().build_schema_cards(),
        },
    )
