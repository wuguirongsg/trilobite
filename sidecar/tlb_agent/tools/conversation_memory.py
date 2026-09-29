"""历史会话（情景记忆）检索工具 —— REQ-CONV-MEMORY step B4。

两阶段受控检索，对应设计文档 ``docs/design/2026-09-08-conversation-memory-retrieval.md``：

1. ``search_conversation_history``：在独立 ``conversations-v1`` 向量索引里定位候选片段，
   返回会话 ID、标题、时间、角色与短片段（**不回读全文**）。
2. ``read_conversation_history``：以上一步的 ``conversation_id`` + 命中消息 ID 为锚点，
   受控回读附近原文（``before``/``after`` 条），避免断章取义。

约束：
- 只暴露用户可见内容（user / assistant 正文）；thought / 工具参数从不进入索引，也无从回读。
- 默认按当前项目隔离；跨项目必须显式传 ``project_scope="*"``。
- 默认排除当前会话（避免把「当下这轮」当成历史回忆）。
- 工具用闭包绑定 ``session_id``，与 ``append_project_tools`` 的既有模式一致。

原始会话是权威源，直接读取本地 ``conversations/`` 目录（与 Rust Host 落盘路径一致），
不依赖 host API 额外端点。
"""

from __future__ import annotations

import json
from typing import Optional

from langchain_core.tools import tool

from tlb_agent.core import host_client

_VISIBLE_ROLES = ("user", "assistant")


def _resolve_data_root():
    from tlb_agent.core.paths import data_root

    return data_root()


def _resolve_project_scope(session_id: Optional[str]) -> Optional[str]:
    """当前会话绑定的项目 ID；解析失败返回 None（不过滤）。"""
    if not session_id:
        return None
    try:
        scope = host_client.get_conversation_project_scope(session_id)
        project_id = scope.get("projectId") or scope.get("project_id")
        return str(project_id) if project_id else None
    except Exception:
        return None


def _load_conversation_messages(conversation_id: str) -> Optional[list[dict]]:
    """读取原始会话消息数组；不存在或格式错误返回 None。"""
    path = _resolve_data_root() / "conversations" / f"{conversation_id}.json"
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict) and isinstance(raw.get("messages"), list):
        return raw["messages"]
    return None


def build_conversation_memory_tools(session_id: Optional[str]) -> list:
    """构造绑定当前会话的历史记忆工具（会话 ID 用于排除自身）。"""

    @tool
    def search_conversation_history(
        query: str,
        k: int = 5,
        project_scope: str = "current",
        archive_scope: str = "all",
    ) -> str:
        """在**历史对话**中做语义检索，回忆用户与 Agent 过去具体讨论过什么。

        适用场景：用户说「之前说过」「还记得吗」「上次决定的」；
        或需要核对过去某次讨论的结论、方案、约束时。

        这是**第一阶段**：只返回候选片段的会话 ID、标题、时间与短内容。
        若要查看某处更完整的上下文，请把返回的 conversation_id 与 start_message_id
        传给 read_conversation_history 做受控回读。

        不返回：内部推理（thought）、工具原始参数、原始凭据。默认排除当前会话。

        query: 检索问题或关键词（自然语言）。
        k: 返回候选片段数，默认 5。
        project_scope: "current"（默认，限当前项目）| "*"（跨项目，需谨慎）。
        archive_scope: "all"（默认，含归档，归档仅轻微降权）| "active" | "archived"。
        """
        try:
            from tlb_agent.rag.conversation_index import ConversationSemanticIndex
        except Exception as exc:
            return f"历史会话索引不可用：{exc}"

        if project_scope in ("*", "all", "any"):
            scope: Optional[str] = None
        elif project_scope in ("", "current", "project"):
            scope = _resolve_project_scope(session_id)
        else:
            scope = project_scope

        try:
            index = ConversationSemanticIndex.get(_resolve_data_root())
            hits = index.search(
                query,
                k=max(1, min(int(k), 20)),
                project_scope=scope,
                exclude_conversation_id=session_id,
                archive_scope=archive_scope if archive_scope in ("all", "active", "archived") else "all",
            )
        except Exception as exc:
            return f"历史会话检索失败：{exc}"

        if not hits:
            return "未在历史对话中找到相关内容。若确定之前讨论过，可尝试换用更具体的关键词。"

        blocks = []
        for hit in hits:
            snippet = (hit.get("text") or "").strip()
            if len(snippet) > 400:
                snippet = snippet[:400] + "…"
            archived = "（已归档）" if hit.get("archived") else ""
            blocks.append(
                f"【{hit['title']}{archived}】\n"
                f"conversation_id={hit['conversation_id']}\n"
                f"start_message_id={hit['start_message_id']}\n"
                f"time={hit['created_at']}  speaker={hit['speaker']}\n"
                f"{snippet}"
            )
        return (
            "找到以下历史片段（第一阶段候选，未回读全文）：\n\n"
            + "\n\n---\n\n".join(blocks)
            + "\n\n如需更完整上下文，请把 conversation_id 与 start_message_id 传给"
            " read_conversation_history。"
        )

    @tool
    def read_conversation_history(
        conversation_id: str,
        anchor_message_id: str = "",
        before: int = 5,
        after: int = 10,
    ) -> str:
        """**第二阶段**：受控回读某个历史会话中命中点附近的原文。

        请先用 search_conversation_history 拿到 conversation_id 与 start_message_id，
        再调用本工具，避免无目标地整篇翻会话。

        只返回用户可见消息（user / assistant）；内部推理与工具参数不在此列。

        conversation_id: 来自 search_conversation_history 的结果。
        anchor_message_id: 命中片段起始消息 ID（为空则从会话开头读）。
        before: 锚点前额外回读的消息条数，默认 5。
        after: 锚点后回读的消息条数，默认 10。
        """
        if session_id and conversation_id == session_id:
            return "该会话就是当前对话，无需从历史记忆回读。"

        before = max(0, min(int(before), 50))
        after = max(1, min(int(after), 100))

        messages = _load_conversation_messages(conversation_id)
        if messages is None:
            return f"读取历史会话失败：会话 {conversation_id} 不存在或不可读（可能已被永久删除）。"
        if not messages:
            return f"会话 {conversation_id} 没有可读内容。"

        visible = [
            m for m in messages
            if isinstance(m, dict) and m.get("role") in _VISIBLE_ROLES and str(m.get("content") or "").strip()
        ]
        if not visible:
            return f"会话 {conversation_id} 没有用户可见内容。"

        start = 0
        if anchor_message_id:
            for i, m in enumerate(visible):
                if str(m.get("messageId") or "") == anchor_message_id:
                    start = max(0, i - before)
                    break
        # 窗口 = 锚点前 before 条 + 锚点自身 + 锚点后 after 条
        window = visible[start : start + before + 1 + after]

        lines = []
        for m in window:
            role = m.get("role")
            text = str(m.get("content") or "").strip()
            if len(text) > 2000:
                text = text[:2000] + "…"
            lines.append(f"{role}: {text}")

        header = (
            f"会话 {conversation_id} 原文片段"
            f"（第 {start + 1}–{start + len(window)} 条可见消息，共 {len(visible)} 条）："
        )
        return header + "\n\n" + "\n\n".join(lines)

    return [search_conversation_history, read_conversation_history]
