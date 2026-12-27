from agent_core import Tool
from registry import Module
from shared.identity import owner

from . import webswitch
from .tools import WEB_TOOLS


def active(s):
    return webswitch.is_on(owner(s))


def sidebar(st, s):
    st.caption("联网已授权" if active(s) else "联网关闭")
    if st.button("关闭联网" if active(s) else "允许联网 15 分钟"):
        webswitch.set_minutes(owner(s), 0 if active(s) else 15)
        st.rerun()


def register(fast, options):
    if options.get("default_access", False) is not False:
        raise ValueError("联网须由用户限时开启")
    return Module(
        tools=[
            Tool(t, parallel=True, visible=active, allowed=lambda s, args: active(s))
            for t in WEB_TOOLS
        ],
        context=lambda s: webswitch.rules(owner(s)),
        sidebar=sidebar,
        services={
            "online": active,
            "set_online": lambda s, on: webswitch.set_minutes(
                owner(s), 15 if on else 0
            ),
        },
        commands={"/web": lambda s, arg: webswitch.command(owner(s), arg)},
    )
