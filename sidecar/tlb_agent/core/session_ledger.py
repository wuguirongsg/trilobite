"""会话状态台账（P2）：任务 + 每回合一句结论。

只记两样东西：**用户的原话**、**助手回答的收尾结论**。不做语义抽取。

为什么砍到这个程度（值得留档，避免以后又长回去）：

前四版试图用正则从文本里抽出「约束」「待决」「做了什么」，结果是每修一个 bug
冒出一个新 bug——约束靠词表命中 0 条、did 从轨迹文本里抽到的是参数摘要、
待决装进表格行与 ``?? xxx.md``、注入内容被下一轮记回用户原话。共同点很清楚：
这些字段都是对文本的**语义判断**，而正则做不了语义判断。

而真正稳定的只有两样：用户敲进去的原话、助手回答的收尾结论。约束不需要单独
抽——用户原话按回合逐条列着，读的人自己就能看出哪句是要求；「做了什么」也不
需要单独抽——结论句里本来就写着（「改完了，提交 205286d1」）。

两条久经沙场的具体规则：

* **全量重建，不合并。** 旧版靠 merge 把历史回合留在文件里，代价是脏数据一旦
  写入就永久固化：约束叠了三层前缀、自指回合每轮重现，修了四次代码都没能自愈。
  现在每轮从 messages 重建并覆盖，脏数据在下一轮自动消失。
* **注入前缀必须剥。** 台账拼在用户消息前部，下一轮读到的 HumanMessage 已经是
  「台账 + 原话」，不剥就会把台账记回成用户说的话。

纯规则、确定性：同一段 messages 每次渲染一致，不调模型、不漂移、不在关键路径。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from tlb_agent.core.paths import data_root

# 任务：第一条用户消息整条保留（压缩空白），够装下真实的一段话。
MAX_TASK_CHARS = 300
# 回合数上限；真正的收口在 MAX_LEDGER_CHARS。
MAX_TURNS = 20
# 台账整体体积上限。再长它自己就成了负担。
MAX_LEDGER_CHARS = 4000
# 用户侧每回合上限：要能同时装下「先做 P0」和「开始前先把代码都提交一下」。
MAX_USER_CHARS = 160
# 结论只留一句。
MAX_FINAL_CHARS = 90
MIN_SENTENCE_CHARS = 4

_PROGRESS_LINE = re.compile(r"^[.sFExX ]*.*\[\s*\d+%\]$")
_TABLE_RULE = re.compile(r"^\|?[\s:\-|]{4,}\|?$")

# --- 注入前缀 -----------------------------------------------------------------
# 注入格式固定为：首行标注 + 台账块 + ``———`` + 用户原话。
_LEDGER_HEAD = "【会话状态｜"
_INJECT_SEP = "\n———\n"

# 轨迹块永远拼在消息末尾（见 _render_tool_trace 的调用点）。
_TRACE_HEAD = "【历史工具轨迹"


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


def _strip_injected(text: str) -> str:
    """剥掉台账注入前缀，只留用户真正敲进去的话。"""
    if not text.startswith(_LEDGER_HEAD):
        return text
    head, sep, tail = text.partition(_INJECT_SEP)
    return tail.lstrip("\n") if sep else ""


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _strip_code_blocks(text: str) -> str:
    """去掉 ``` 围栏内的内容。

    回答里常用代码块贴台账/日志样本，里面的「任务：…」会被当成结论收走。
    """
    out: list[str] = []
    in_code = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if not in_code:
            out.append(line)
    return "\n".join(out)


def _conclusion_from(text: str) -> str:
    """取本轮收尾结论的第一段实质内容。

    真实回答常以 Markdown 标题、表格或【块头】开头，直接取首行等于没有结论；
    「按当初规划的 5 项算：」这类引导句本身也没内容，要跳到下一行。
    """
    text = _strip_code_blocks(text)
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith(_TRACE_HEAD):
            break
        if line.startswith("【"):
            continue
        if not line or line.startswith("#") or line.startswith("|"):
            continue
        if _TABLE_RULE.match(line) or _PROGRESS_LINE.match(line):
            continue
        if len(line) < MIN_SENTENCE_CHARS:
            continue
        if line.startswith("- ") and "→" in line:
            continue
        if line.endswith(("：", ":")):
            continue
        return _clip(line, MAX_FINAL_CHARS)
    return ""


def _split_turns(messages: list) -> list[dict]:
    """按 HumanMessage 切回合，每回合挂上收尾结论。"""
    turns: list[dict] = []
    current: dict | None = None
    for message in messages:
        if isinstance(message, SystemMessage):
            continue
        if isinstance(message, HumanMessage):
            text = _strip_injected(_text_of(message)).strip()
            if not text:
                continue
            current = {"user": _clip(text, MAX_USER_CHARS), "final": ""}
            turns.append(current)
            continue
        if current is None or not isinstance(message, AIMessage):
            continue
        text = _text_of(message).strip()
        if text:
            current["final"] = _conclusion_from(text)
    for index, turn in enumerate(turns, 1):
        turn["n"] = index
    return turns


def build_ledger(messages: list) -> dict:
    """从对话历史里抽出「任务 + 回合结论」。纯规则，不调模型。"""
    task = ""
    for message in messages:
        if isinstance(message, HumanMessage):
            text = _strip_injected(_text_of(message)).strip()
            if text:
                task = _clip(text, MAX_TASK_CHARS)
                break
    turns = _split_turns(messages)
    return _fit_ledger({
        "task": task,
        "turns": turns[-MAX_TURNS:],
        # 被截掉的回合数要留痕，否则渲染出来像会话是从第 8 轮才开始的。
        "total_turns": len(turns),
    })


def _fit_ledger(ledger: dict) -> dict:
    """按体积收口：从最早的回合开始丢，直到渲染结果进预算。"""
    turns = ledger.get("turns") or []
    while turns and len(render_ledger(ledger)) > MAX_LEDGER_CHARS:
        turns = turns[1:]
        ledger["turns"] = turns
    return ledger


def is_empty(ledger: dict) -> bool:
    return not any(ledger.get(key) for key in ("task", "turns"))


def render_ledger(ledger: dict) -> str:
    """渲染成提示词片段。"""
    lines = ["【会话状态】"]
    if ledger.get("task"):
        lines.append(f"任务：{ledger['task']}")
    turns = ledger.get("turns") or []
    if turns:
        folded = (ledger.get("total_turns") or len(turns)) - len(turns)
        lines.append(f"进展（更早 {folded} 个回合已折叠）：" if folded > 0 else "进展：")
        for turn in turns:
            lines.append(f"[{turn.get('n', '?')}] 用户：{turn.get('user', '')}")
            if turn.get("final"):
                lines.append(f"    → {turn['final']}")
    return "\n".join(lines)


def ledger_path(session_id: str) -> Path:
    return data_root() / "trilobite-chat" / "ledgers" / f"{session_id}.json"


def read_ledger(session_id: str) -> dict | None:
    """读既有台账。任何失败都返回 None：台账是增益，不是依赖。

    旧文件里的 rules/open/did 会被渲染层忽略（它只认 task/turns），无需迁移。
    """
    if not session_id:
        return None
    try:
        path = ledger_path(session_id)
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def write_ledger(session_id: str, messages: list) -> dict | None:
    """全量重建并原子覆盖。任何失败都只返回 None，不影响调用方。

    刻意不与旧文件合并：合并会把历史脏数据永久固化（旧版约束叠了三层前缀、
    自指回合每轮重现，四次修复都没能自愈）。覆盖之后脏数据下一轮自动消失。
    """
    if not session_id:
        return None
    ledger = build_ledger(messages)
    if is_empty(ledger):
        return None
    try:
        path = ledger_path(session_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        return None
    return ledger
