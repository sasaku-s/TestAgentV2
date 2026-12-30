import atexit
from uuid import uuid4

import streamlit as st

import config
from agent_core import Session
from app import Application

st.set_page_config(page_title="TestAgent V2", page_icon="💬")


@st.cache_resource
def load():
    app = Application()
    app.index.start()
    atexit.register(app.close)
    return app


st.title("TestAgent V2")
if not config.LLM_API_KEY:
    st.info(
        "请通过环境变量或项目目录下的 .env 设置 LLM_BASE_URL、LLM_MODEL 和 LLM_API_KEY 后重启。"
    )
    st.stop()
app = load()
agent = app.agent
with st.sidebar:
    st.header("会话")
    user = st.text_input("本机用户（仅用于本地切换）", "local").strip()
    if not user:
        st.stop()
    if st.button("新建对话"):
        st.session_state["thread"] = uuid4().hex[:12]
    thread = st.text_input("会话名称", key="thread", value="default").strip()
    if not thread:
        st.stop()
    s = Session(user, thread)
    st.caption("已启用模块 · " + (" / ".join(app.modules.items) or "无"))
    extensions = [ext for m in app.modules.items.values() for ext in m.extensions]
    if extensions:
        files = st.file_uploader(
            "上传共享资料", type=extensions, accept_multiple_files=True
        )
        if files and st.button("保存并同步"):
            from pathlib import Path

            config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            for f in files:
                name = Path(f.name).name
                if ":" in name or Path(name).suffix.lower()[1:] not in extensions:
                    st.error("不支持的文件")
                    continue
                try:
                    with (config.UPLOAD_DIR / name).open("xb") as target:
                        target.write(f.getvalue())
                except FileExistsError:
                    st.warning("已跳过同名文件 " + name)
            st.json(app.index.run())
        if config.UPLOAD_DIR.exists():
            with st.expander("已上传资料"):
                for path in sorted(config.UPLOAD_DIR.iterdir()):
                    if path.is_file() and path.suffix.lower()[1:] in extensions:
                        st.write(path.name)
                        if st.checkbox(
                            "确认移除", key="confirm" + path.name
                        ) and st.button("移除并同步", key="remove" + path.name):
                            path.unlink()
                            app.index.run()
                            st.rerun()
    if any(m.sync for m in app.modules.items.values()) and st.button("同步资料"):
        with st.spinner("同步中"):
            st.json(app.index.run())
    for m in app.modules.items.values():
        if m.sidebar:
            m.sidebar(st, s)

state = agent.status(s)
for msg in agent.history(s) + state["messages"]:
    if msg.type in ("human", "ai") and msg.text:
        st.chat_message("user" if msg.type == "human" else "assistant").markdown(
            str(msg.text)
        )
    elif msg.type == "tool":
        st.caption(f"{msg.name} · {msg.status}")


def consume(events):
    with st.chat_message("assistant"):
        output = st.empty()
        answer = ""
        for event in events:
            if event.kind == "text_delta":
                answer += event.data["text"]
                output.markdown(answer + "▌")
            elif event.kind.startswith("tool_"):
                st.caption(event.data["name"] + " · " + event.kind)
            elif event.kind == "turn_failed":
                st.session_state["failure"] = event.data["error"]
    st.rerun()


if failure := st.session_state.pop("failure", None):
    st.error("本轮中断 · " + failure)
if pending := state["pending"]:
    st.warning("等待确认 · " + pending["name"])
    st.json(pending["args"])
    for col, label, choice in zip(st.columns(2), ("同意", "拒绝"), (True, False)):
        if col.button(label, key=label + pending["approval_id"]):
            consume(agent.resume(s, pending["approval_id"], choice))
elif state["active"]:
    st.warning("上一轮尚未完成")
    if st.button("继续执行"):
        consume(agent.retry(s))
    if st.button("终止本轮"):
        agent.abandon(s, state["request_id"])
        st.rerun()
elif text := st.chat_input("发送消息"):
    st.chat_message("user").write(text)
    consume(agent.stream(s, text))
