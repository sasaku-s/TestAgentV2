from agent_core import Tool
from registry import Module

from . import get_data_manager, get_table_store, manage
from .tools import build_sql_tools


def sidebar(st, s):
    if st.button("查看可用数据表"):
        with st.expander("表清单", expanded=True):
            for item in get_data_manager().list_tables():
                st.text(item["source"] + " · " + item["table_name"])


def register(fast, options):
    return Module(
        # 仅复用本轮表清单与结构。实时查询可能随外部系统变化，始终重新执行。
        tools=[
            Tool(
                t,
                parallel=True,
                cacheable=t.name in {"list_data_tables", "describe_table"},
            )
            for t in build_sql_tools()
        ],
        extensions=("csv", "xlsx"),
        sidebar=sidebar,
        shutdown=lambda: get_table_store().close(),
        reindex=lambda source: get_table_store().sync(force=source),
        sync=lambda: get_table_store().sync(),
        services={
            "sheets": manage.tables,
            "sheet_preview": manage.preview,
            "tables": lambda: get_data_manager().list_tables(),
            "schema_cards": lambda: get_table_store().build_schema_cards(),
        },
    )
