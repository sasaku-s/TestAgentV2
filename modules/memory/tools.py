"""长期记忆工具：对接 MemoryStore（多租户隔离、语义冲突消解与 HITL 清空审批）。"""

from langchain_core.tools import tool

from shared.identity import owner

from .store import get_memory_store


@tool
def recall_user_facts(
    query: str,
) -> str:
    """
    按语义检索当前用户的长期记忆（个人背景、偏好、过往约定等）。
    注意：user_id 由系统自动注入，严格隔离不同用户。
    """
    items = get_memory_store().recall(user_id=owner(), query=query)
    if not items:
        return "没有找到与该问题相关的长期记忆。"
    lines = [f"- [{m['kind']}] {m['content']}（距离：{m['distance']}）" for m in items]
    return "\n".join(lines)


@tool
def clear_my_memories() -> str:
    """
    清空当前登录用户的全部长期记忆（高危操作，执行前会强制暂停等待人工确认，无需口头二次确认，直接调用本工具由系统 interrupt() 弹窗审批）。
    """
    deleted_count = get_memory_store().forget_all(user_id=owner())
    return f"已清空当前用户的全部长期记忆（共删除 {deleted_count} 条）。"


def build_memory_tools(base_llm) -> list:
    """组装记忆工具列表；通过工厂参数注入 base_llm，避免反向依赖 agent.py。"""

    @tool
    def remember_user_fact(
        content: str,
        kind: str = "fact",
    ) -> str:
        """
        为当前用户记住一条长期事实或偏好（若与已有记忆重复或冲突会自动去重/更新）。
        注意：user_id 由系统自动注入，模型无需也不应填写。
        """
        return get_memory_store().remember_smart(
            user_id=owner(), content=content, kind=kind, llm=base_llm
        )

    return [remember_user_fact, recall_user_facts, clear_my_memories]
