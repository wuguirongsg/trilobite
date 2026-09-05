"""remember / recall 用户记忆工具。"""

from __future__ import annotations

from langchain_core.tools import tool

from inknote_agent.core.settings import AgentSettings
from inknote_agent.memory.user_memory import UserMemoryStore


def _store() -> UserMemoryStore:
    return UserMemoryStore(AgentSettings().inknote_vault_path)


@tool
def remember(content: str, kind: str = "preference") -> str:
    """把用户明确要求记住的偏好、主题或事实写入长期记忆。

    content: 要记住的内容（一句话，清晰具体）
    kind: preference / topic / fact / other
    """
    try:
        entry = _store().remember(content, kind=kind or "preference", source="agent")
    except ValueError as e:
        return f"记住失败：{e}"
    return f"已记住（{entry['kind']}）：{entry['content']}"


@tool
def recall(query: str, k: int = 5) -> str:
    """检索与当前问题相关的用户长期记忆。

    query: 检索关键词或问题摘要
    k: 返回条数，默认 5
    """
    hits = _store().recall(query, k=max(1, min(10, int(k or 5))))
    if not hits:
        return "未找到相关记忆。"
    lines = [f"- [{h.get('kind')}] {h.get('content')}" for h in hits]
    return "相关记忆：\n" + "\n".join(lines)


MEMORY_TOOLS = [remember, recall]
