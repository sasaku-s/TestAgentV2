"""长期记忆工具：对接 MemoryStore（多租户隔离、语义冲突消解与 HITL 清空审批）。"""

from langchain_core.tools import tool

from agent_core import current_session
from shared.identity import owner

from .database import lock
from .extractor import SECRET
from .repository import Repository
from .retrieval import selected
from .schemas import MAX_CONTENT
from .store import get_memory_store


@tool
def recall_user_facts(
    query: str,
) -> str:
    """
    按语义检索当前用户的长期记忆（个人背景、偏好、过往约定等）。
    注意：user_id 由系统自动注入，严格隔离不同用户。
    """
    items = selected(current_session(), query)
    if not items:
        return "没有找到与该问题相关的长期记忆。"
    lines = [
        f"- [{m['kind']}] {m['content']}（状态：{m.get('state', 'active')}）"
        for m in items
    ]
    return "\n".join(lines)


@tool
def clear_my_memories() -> str:
    """
    清空当前用户在本工作区的长期记忆与候选，全局记忆保留（高危操作，执行前会强制暂停等待人工确认，无需口头二次确认，直接调用本工具由系统 interrupt() 弹窗审批）。
    """
    with lock:
        repo = Repository(current_session())
        store = get_memory_store()
        repo.recover(store)
        ids = [r["id"] for r in store.entries(repo.local)]
        deleted_count = len(repo.records(False)) + len(ids)
        repo.clear_local(ids)
        repo.recover(store, ids)
    return (
        f"已清空本工作区的个人记忆及候选，全局记忆保留（共删除 {deleted_count} 条）。"
    )


def build_memory_tools(base_llm) -> list:
    """组装记忆工具列表；通过工厂参数注入 base_llm，避免反向依赖 agent.py。"""

    @tool
    def remember_user_fact(
        content: str,
        kind: str = "fact",
    ) -> str:
        """
        为当前用户记住一条长期事实或偏好（仅写入当前工作区，冲突由用户核对）。
        注意：user_id 由系统自动注入，模型无需也不应填写。
        """

        if SECRET.search(content) or not content.strip() or len(content) > MAX_CONTENT:
            return "涉及敏感信息或长度无效，未保存。"
        repo = Repository(current_session())
        with lock:
            repo.recover(get_memory_store())
        if any(r["content"] == content for r in repo.records(repo.policy()["shared"])):
            return "已有同一条记录，请在记忆中心核对。"
        result = get_memory_store().remember_smart(
            user_id=owner(),
            content=content,
            kind=kind if kind in ("fact", "preference", "habit") else "fact",
            llm=base_llm,
        )
        repo.changed()
        return result

    return [remember_user_fact, recall_user_facts, clear_my_memories]
