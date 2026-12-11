"""会话状态台账（P2 影子阶段）：只生成、只落盘，不注入提示词。

现有的历史压缩是「每轮把老历史重新喂给模型写一段 300 字摘要」，有三个问题：

1. 输入每条只取前 400 字符、输出上限 300 字——用户那句「先别提交」「只列主题
   不铺正文」几乎必然被按「重要性」概括掉；
2. 每轮从原始记录重建，同一段历史这轮和上轮的摘要措辞不同，模型拿到的前情
   一直在漂；
3. 站在关键路径上同步调模型，用户直接感觉卡。

台账换一个思路：不是「摘要历史」，而是维护一份**结构固定、字段稳定**的任务
状态。要求有固定位置，就不会因为「概括得简洁」而消失。

本模块是影子阶段实现：纯规则抽取、不调模型、不改变 messages、不参与提示词
装配。它的产出落盘到 ``<data_root>/trilobite-chat/ledgers/<session>.json``，
供观察和人工审阅；等质量稳定后再决定是否注入，以及注入哪几个字段。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from tlb_agent.core.paths import data_root
from tlb_agent.core.tool_evidence import build_tool_evidence, summarize_tool_args

# 目标只留首行摘要，够定位即可；完整原话在会话里。
MAX_GOAL_CHARS = 200
MAX_ITEM_CHARS = 120
MAX_REQUESTS = 6
MAX_CONSTRAINTS = 8
MAX_DONE = 8
# 「已完成」单独给额度：参数摘要和结论各占一半，别让长命令把 exit 码挤没了。
MAX_DONE_CHARS = 150
ARG_CHARS = 50
CONCLUSION_CHARS = 70
MAX_OPEN = 5
# 太短的句子（「好的」「继续」）没有约束含义，不参与抽取。
MIN_SENTENCE_CHARS = 4
# 只回看最近几条 assistant 文本找未决问题。
OPEN_SCAN_MESSAGES = 3

_SENTENCE_SPLIT = re.compile(r"[。；;！!？?\n]+")
# 找问句时不能把问号当分隔符——切掉之后就没有问号可匹配了。
_QUESTION_SPLIT = re.compile(r"[。；;！!\n]+")
_OPEN_MARK = re.compile(r"[?？]")
# 用户约束的指令词。刻意保守：宁可漏，也不要凑一堆「我优先考虑」这类废话。
_CONSTRAINT_MARK = re.compile(
    r"不要|别再|别忘|别用|别给|禁止|不许|只能|必须|务必|先不|暂不|优先|"
    r"只列|只给|只跑|只做|照实|确认后|确认再|不用"
)
# run_tool_budget 折叠后的一行证据，直接取「】」之后的结论。
_FOLDED_PREFIX = "【已省略"
# 测试框架的进度条（".......F. [ 38%]"）不是结论，留着只会挤掉真正有用的部分。
_PROGRESS_LINE = re.compile(r"^[.sFExX]+.*\[\s*\d+%\]$")
_EVIDENCE_SEP = " · "


def _text_of(message) -> str:
    """取消息的纯文本：多模态 content 只拼文本块，图片等忽略。"""
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
        return "\n".join(parts)
    return ""


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _tool_names(messages: list) -> dict[str, tuple[str, dict]]:
    """按 tool_call_id 索引「工具名 + 参数」：ToolMessage 自身两者都不带。"""
    found: dict[str, tuple[str, dict]] = {}
    for message in messages:
        for call in getattr(message, "tool_calls", None) or []:
            if isinstance(call, dict):
                call_id, name = call.get("id"), call.get("name")
                args = call.get("args")
            else:
                call_id, name = getattr(call, "id", None), getattr(call, "name", None)
                args = getattr(call, "args", None)
            if call_id and name:
                found[str(call_id)] = (str(name), args if isinstance(args, dict) else {})
    return found


def _drop_progress(evidence: str) -> str:
    parts = [
        part.strip()
        for part in evidence.split(_EVIDENCE_SEP)
        if part.strip() and not _PROGRESS_LINE.match(part.strip())
    ]
    return _EVIDENCE_SEP.join(parts)


def _evidence_of(name: str, content: str) -> str:
    """已被折叠的输出直接取现成结论，避免整行前缀混进台账。"""
    if content.startswith(_FOLDED_PREFIX):
        _, _, rest = content.partition("】")
        evidence = rest.strip()
    else:
        evidence = build_tool_evidence(name, content)
    return _drop_progress(evidence)


def _constraints_from(text: str) -> list[str]:
    found = []
    for sentence in _SENTENCE_SPLIT.split(text):
        sentence = sentence.strip()
        if len(sentence) < MIN_SENTENCE_CHARS:
            continue
        if _CONSTRAINT_MARK.search(sentence):
            found.append(_clip(sentence, MAX_ITEM_CHARS))
    return found


def _open_from(text: str) -> list[str]:
    found = []
    for sentence in _QUESTION_SPLIT.split(text):
        sentence = sentence.strip()
        if len(sentence) >= MIN_SENTENCE_CHARS and _OPEN_MARK.search(sentence):
            found.append(_clip(sentence, MAX_ITEM_CHARS))
    return found


def build_ledger(messages: list) -> dict:
    """从一段对话历史里抽取结构化状态。纯规则，不调模型。"""
    goal = ""
    user_texts: list[str] = []

    for message in messages:
        if not isinstance(message, HumanMessage):
            continue
        text = _text_of(message)
        if not text.strip():
            continue
        if not goal:
            goal = _clip(text.strip().splitlines()[0], MAX_GOAL_CHARS)
        user_texts.append(text)

    # 最近几条用户消息的首句就是「这一轮在要什么」。不靠关键词筛选：实测真实
    # 会话里用户的约束常写成「先看效果再提交」「照上次那样」，全角祈使句反而少。
    requests: list[str] = []
    for text in user_texts[-MAX_REQUESTS:]:
        head = _clip(text.strip().splitlines()[0], MAX_ITEM_CHARS)
        if head and head not in requests:
            requests.append(head)

    constraints: list[str] = []
    for text in user_texts:
        for item in _constraints_from(text):
            if item not in constraints:
                constraints.append(item)

    calls = _tool_names(messages)
    done: list[str] = []
    for message in messages:
        if not isinstance(message, ToolMessage):
            continue
        content = message.content
        if not isinstance(content, str) or not content.strip():
            continue
        name, args = calls.get(str(message.tool_call_id), ("", {}))
        evidence = _evidence_of(name, content)
        if not evidence:
            continue
        # 带上关键参数：「shell_exec: exit=0」连看三条等于没说，带上跑了什么才有用。
        # 参数和结论各自限量，否则一条长命令会把 exit 码整段挤掉。
        if name:
            label = f"{name}({_clip(summarize_tool_args(args), ARG_CHARS)})"
            line = f"{label}: {_clip(evidence, CONCLUSION_CHARS)}"
        else:
            line = _clip(evidence, CONCLUSION_CHARS)
        line = _clip(line, MAX_DONE_CHARS)
        if line not in done:
            done.append(line)

    assistant_texts = [
        _text_of(m) for m in messages if isinstance(m, AIMessage) and _text_of(m).strip()
    ]
    open_items: list[str] = []
    for text in assistant_texts[-OPEN_SCAN_MESSAGES:]:
        open_items.extend(_open_from(text))

    return {
        "goal": goal,
        "requests": requests[-MAX_REQUESTS:],
        # 约束取「最近」的先保留：用户的修订会覆盖早先要求，截断时宁留新的。
        "constraints": constraints[-MAX_CONSTRAINTS:],
        "done": done[-MAX_DONE:],
        "open": open_items[-MAX_OPEN:],
    }


def is_empty(ledger: dict) -> bool:
    return not any(
        ledger.get(key) for key in ("goal", "requests", "constraints", "done", "open")
    )


def render_ledger(ledger: dict) -> str:
    """渲染成提示词片段。影子阶段不调用，留给后续注入决策使用。"""
    lines = ["【会话状态】"]
    if ledger.get("goal"):
        lines.append(f"目标：{ledger['goal']}")
    for title, key in (
        ("最近请求", "requests"),
        ("用户约束", "constraints"),
        ("已完成", "done"),
        ("未决", "open"),
    ):
        items = ledger.get(key) or []
        if not items:
            continue
        lines.append(f"{title}：")
        lines.extend(f"- {item}" for item in items)
    return "\n".join(lines)


def ledger_path(session_id: str) -> Path:
    return data_root() / "trilobite-chat" / "ledgers" / f"{session_id}.json"


def write_ledger(session_id: str, messages: list) -> dict | None:
    """生成台账并原子落盘。任何失败都只返回 None，不影响调用方。"""
    if not session_id:
        return None
    ledger = build_ledger(messages)
    if is_empty(ledger):
        return None
    path = ledger_path(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return ledger
