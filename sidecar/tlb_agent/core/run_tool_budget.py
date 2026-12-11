"""单 run 内工具输出的上下文预算：早期结果换回一行证据。

P1 的证据化只作用于「跨回合历史」；而一个 run 里几十上百次工具调用的原始输出
全部都留在当前 messages 里，直到撞上窗口裁剪才有人管。实测 run 0518de8c：
104 次工具调用，单次输入从 49,737 单调涨到 141,861 tokens，而压缩阈值是窗口
70% = 734K，全程没触发过——也就是说这段增长在设计上没有对手。

这里在每次模型调用前做一次确定性瘦身，不调模型、不改消息结构：

- 最近 ``keep_recent`` 条工具结果原样保留（模型正在用它们推理）；
- 更早的、且长于 ``min_chars`` 的输出换成一行「动作证据」（复用 P1 的
  ``build_tool_evidence``）；
- 累计体积超过 ``budget_chars`` 时一次性降到 ``budget_chars // 2``。

为什么要一次降到位而不是超一点挤一点：prompt 缓存按前缀复用，改动一条早期
消息会让它之后的缓存全部失效。批量折叠把「改动前缀」的次数压到最低，折叠完
之后新增内容只是追加，缓存重新稳定。

原始输出没有丢：工具执行时已写入运行账本与前端会话存储，需要细节时让模型
重新调用那个工具，拿到的反而是新鲜证据。
"""

from __future__ import annotations

from dataclasses import dataclass

from langchain_core.messages import ToolMessage

from tlb_agent.core.tool_evidence import build_tool_evidence

# 单 run 内工具输出的目标体积，约 7–8K tokens。
DEFAULT_BUDGET_CHARS = 30_000
# 最近的工具结果原样保留：模型正在据此推理，换成证据会丢掉手上的细节。
DEFAULT_KEEP_RECENT = 6
# 短输出（路径回显、状态确认）本身就很便宜，折叠只损失信息、省不下什么。
DEFAULT_MIN_CHARS = 600
# 证据行前缀，同时充当幂等标记：已折叠的消息不再二次折叠。
EVIDENCE_PREFIX = "【已省略"


@dataclass(frozen=True)
class CondenseStats:
    """一次折叠的记账。``remaining_chars`` 只统计仍在预算内的候选输出。"""

    replaced: int = 0
    saved_chars: int = 0
    remaining_chars: int = 0

    @property
    def changed(self) -> bool:
        return self.replaced > 0


def _tool_names(messages: list) -> dict[str, str]:
    """按 tool_call_id 索引工具名：ToolMessage 自身不带名字。"""
    names: dict[str, str] = {}
    for message in messages:
        calls = getattr(message, "tool_calls", None)
        if not calls:
            continue
        for call in calls:
            if isinstance(call, dict):
                call_id, name = call.get("id"), call.get("name")
            else:
                call_id, name = getattr(call, "id", None), getattr(call, "name", None)
            if call_id and name:
                names[str(call_id)] = str(name)
    return names


def _folded(content: str) -> bool:
    return content.startswith(EVIDENCE_PREFIX)


def _folded_content(size: int, evidence: str) -> str:
    return f"{EVIDENCE_PREFIX}{size}字符原始输出；需要细节请重新调用该工具】{evidence}"


def condense_tool_outputs(
    messages: list,
    *,
    budget_chars: int = DEFAULT_BUDGET_CHARS,
    keep_recent: int = DEFAULT_KEEP_RECENT,
    min_chars: int = DEFAULT_MIN_CHARS,
) -> tuple[list, CondenseStats]:
    """把过量的早期工具输出折叠成一行证据。

    返回新的消息列表（未改动时原样返回入参），以及折叠记账。消息数量、顺序与
    tool_call_id 配对全部不变——只替换 ToolMessage 的文本内容。
    """
    positions = [i for i, m in enumerate(messages) if isinstance(m, ToolMessage)]
    if not positions:
        return messages, CondenseStats()

    protected = set(positions[-keep_recent:]) if keep_recent > 0 else set()
    names = _tool_names(messages)

    candidates: list[tuple[int, int]] = []
    total = 0
    for index in positions:
        content = messages[index].content
        # 多模态 content（图片块等）不是可折叠的文本，跳过。
        if not isinstance(content, str):
            continue
        if index in protected or _folded(content) or len(content) < min_chars:
            continue
        candidates.append((index, len(content)))
        total += len(content)

    if total <= budget_chars:
        return messages, CondenseStats(remaining_chars=total)

    target = budget_chars // 2
    result = list(messages)
    replaced = 0
    saved = 0
    for index, size in candidates:  # 旧消息优先折叠
        if total <= target:
            break
        message = messages[index]
        evidence = build_tool_evidence(
            names.get(str(message.tool_call_id), ""), message.content
        )
        folded = _folded_content(size, evidence)
        result[index] = message.model_copy(update={"content": folded})
        gained = size - len(folded)
        total -= gained
        saved += gained
        replaced += 1

    if not replaced:
        return messages, CondenseStats(remaining_chars=total)
    return result, CondenseStats(
        replaced=replaced, saved_chars=saved, remaining_chars=total
    )
