"""会话状态台账（P2）：回合对 + 固定骨架。

上一版（提交 b83c5e5b）按消息类别抽五个字段：goal / requests / constraints /
done / open。真实回放暴露三个缺陷：

1. ``goal`` 只装得下第一句，而目标在长任务里是演进的（优化上下文 → 做 P0 →
   验证 P3-a → 讨论 P2/P3-b），越往后越像过时新闻；
2. ``requests`` 单独不可读——用户真实说法是「可以，按照你的建议来吧」这类应答，
   语义完全依赖 agent 上一轮的提议，只记这一半等于信息量归零；
3. ``done`` 记的是动作（``shell_exec(...): exit=0``），不是过程，看不出为什么
   做、得出什么、下一轮为什么改方向。

改成按**回合对**记录：每条 = 「用户此刻要什么」+「因此做了什么 / 得出结论」。
因果只存在于这两半的配对里，分开记就没了。

三条实现原则（都来自真实数据，不是设计偏好）：

* 用户侧按**位置**保留原话，不靠关键词筛选——实测真实会话里用户从不说「你必须」，
  说的是「开始前先把代码都提交一下」，关键词抽取在其中命中 0 条。
* 纯规则、确定性：同一段历史每次抽出来都一样，不漂移；不需要在关键路径调模型。
* 早期回合会被压缩掉，所以落盘时与既有台账合并，避免长会话脉络随压缩丢失。

本模块仍不改变 messages、不参与提示词装配；是否注入由调用方决定。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from tlb_agent.core.paths import data_root
from tlb_agent.core.tool_evidence import build_tool_evidence, summarize_tool_args

# 长期目标：第一条用户消息。整条保留（压缩空白），上限够装下真实的一段话。
MAX_TASK_CHARS = 300
# 回合数：早期回合靠 task + rules 兜住，细节只留最近的。
# 12 是在真实会话上量的折中：8 会把 P0/P1 那段决策脉络整个切掉，而那段正是
# 「后来为什么改方向」的来源。
MAX_TURNS = 12
# 用户侧每回合上限：要能同时装下「先做 P0」和「开始前先把代码都提交一下」。
MAX_USER_CHARS = 160
# 每回合动作条数：取「第一条 + 最后一条」能同时看到开查什么、得出什么。
MAX_TURN_DID = 2
MAX_DID_CHARS = 130
ARG_CHARS = 40
CONCLUSION_CHARS = 80
# 结论（该回合 assistant 的收尾文字）只留一句，够表达「因此得到什么」。
MAX_FINAL_CHARS = 90
MAX_RULES = 6
MAX_OPEN = 5
MIN_SENTENCE_CHARS = 4
# 只回看最后一条 assistant 文本找未决问题：更早的提议早已被答复或推翻，
# 混进来会让「待决」长期停在过期问题上。
OPEN_SCAN_MESSAGES = 1

# 跨回合的硬约束：这类句子短、单看不起眼，但丢了最容易出错，所以原文留。
_RULE_MARK = re.compile(
    r"不要|别再|别忘|别用|别给|禁止|不许|只能|必须|务必|先不|暂不|优先|"
    r"只列|只给|只跑|只做|照实|确认后|确认再|不用|先看|先做"
)
_SENTENCE_SPLIT = re.compile(r"[。；;！!？?\n]+")
# 抽约束时不能按问号切：切掉问号之后，问句就不再像问句，
# 「那你建议是先做 P2 还是 P3-b？」会被当成「先做」这类指令收进约束区。
_CLAUSE_SPLIT = re.compile(r"[。；;！!\n]+")
_OPEN_MARK = re.compile(r"[?？]")
# run_tool_budget 折叠后的一行证据，直接取「】」之后的结论。
_FOLDED_PREFIX = "【已省略"
# 测试框架的进度条（".......F. [ 38%]"）不是结论，留着只会挤掉真正有用的部分。
_PROGRESS_LINE = re.compile(r"^[.sFExX ]*.*\[\s*\d+%\]$")
# Markdown 表格的分隔行（|---|:--:|）也不承载结论。
_TABLE_RULE = re.compile(r"^\|?[\s:\-|]{4,}\|?$")
_EVIDENCE_SEP = " · "
# 只有退出码、没有实际内容的证据说明不了「做了什么」，优先让位给有内容的。
_THIN_EVIDENCE = re.compile(r"^exit=-?\d+$")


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


def _did_line(message: ToolMessage, calls: dict) -> str:
    content = message.content
    if not isinstance(content, str) or not content.strip():
        return ""
    name, args = calls.get(str(message.tool_call_id), ("", {}))
    evidence = _evidence_of(name, content)
    if not evidence:
        return ""
    if name:
        # 无参数工具（get_current_time 之类）不加空括号，避免 `name(): 结论` 这种噪音。
        arg_text = _clip(summarize_tool_args(args), ARG_CHARS) if args else ""
        label = f"{name}({arg_text})" if arg_text else name
        return _clip(f"{label}: {_clip(evidence, CONCLUSION_CHARS)}", MAX_DID_CHARS)
    return _clip(evidence, CONCLUSION_CHARS)


def _pick_did(lines: list[str]) -> list[str]:
    """一次回合里几十条工具调用，只留能看懂来龙去脉的两条。

    取「第一条有实质内容的 + 最后一条有实质内容的」：前者说明从哪查起，后者
    说明最终得到什么。中间的过程交给 assistant 的收尾结论承载。
    """
    deduped: list[str] = []
    for line in lines:
        if line and line not in deduped:
            deduped.append(line)
    if not deduped:
        return []
    substantive = [x for x in deduped if not _THIN_EVIDENCE.match(x.rsplit(": ", 1)[-1])]
    pool = substantive or deduped
    if len(pool) <= MAX_TURN_DID:
        return pool
    return [pool[0], pool[-1]]


def _rules_from(text: str) -> list[str]:
    found = []
    for sentence in _CLAUSE_SPLIT.split(text):
        sentence = sentence.strip()
        if len(sentence) < MIN_SENTENCE_CHARS:
            continue
        # 问句是讨论，不是约束：「那你建议是先做 P2 还是 P3-b？」不该进约束区。
        if _OPEN_MARK.search(sentence):
            continue
        if _RULE_MARK.search(sentence):
            found.append(_clip(sentence, MAX_USER_CHARS))
    return found


def _conclusion_from(text: str) -> str:
    """取本轮收尾结论的第一段实质内容。

    真实回答常以 Markdown 标题（``## 完成度``）或表格开头，直接取首行会把
    标题当成结论——回放里 4 个回合的「结论」全是 ``## xxx``，等于没有。
    命中实质段落后取整段而非首句：「任务跑完了。先说一件出乎意料的事：这个
    任务本身不成立」里，有价值的是第二句。
    """
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("|"):
            continue
        if _TABLE_RULE.match(line) or _PROGRESS_LINE.match(line):
            continue
        if len(line) < MIN_SENTENCE_CHARS:
            continue
        # 运行时回放块（「- write_file(...) → 已更新：...」）不是回答内容。
        if line.startswith(("【历史工具轨迹", "- ")) and "→" in line:
            continue
        # 「按当初规划的 5 项算：」这类引导句本身没有结论，内容在下一行。
        if line.endswith(("：", ":")):
            continue
        return _clip(line, MAX_FINAL_CHARS)
    return ""


def _open_from(text: str) -> list[str]:
    found = []
    for sentence in _CLAUSE_SPLIT.split(text):
        sentence = sentence.strip()
        if len(sentence) >= MIN_SENTENCE_CHARS and _OPEN_MARK.search(sentence):
            found.append(_clip(sentence, MAX_USER_CHARS))
    return found


def _split_turns(messages: list, calls: dict) -> list[dict]:
    """按 HumanMessage 切回合，把每回合的工具证据与收尾结论挂回去。"""
    turns: list[dict] = []
    current: dict | None = None
    for message in messages:
        if isinstance(message, SystemMessage):
            continue
        if isinstance(message, HumanMessage):
            text = _text_of(message).strip()
            if not text:
                continue
            current = {"user": _clip(text, MAX_USER_CHARS), "did": [], "final": ""}
            turns.append(current)
            continue
        if current is None:
            continue
        if isinstance(message, ToolMessage):
            line = _did_line(message, calls)
            if line:
                current["did"].append(line)
            continue
        if isinstance(message, AIMessage):
            # 工具轮的 commentary 也会落到这里；取最后一条非空文本即收尾结论。
            text = _text_of(message).strip()
            if text:
                current["final"] = _conclusion_from(text)
    for index, turn in enumerate(turns, 1):
        turn["n"] = index
        turn["did"] = _pick_did(turn.pop("did"))
    return turns


def build_ledger(messages: list) -> dict:
    """从一段对话历史里抽出「目标 + 回合对 + 约束 + 待决」。纯规则，不调模型。"""
    calls = _tool_names(messages)
    turns = _split_turns(messages, calls)

    task = ""
    rules: list[str] = []
    open_items: list[str] = []
    assistant_texts: list[str] = []
    for message in messages:
        if isinstance(message, HumanMessage):
            text = _text_of(message).strip()
            if not text:
                continue
            if not task:
                task = _clip(text, MAX_TASK_CHARS)
            for item in _rules_from(text):
                if item not in rules:
                    rules.append(item)
        elif isinstance(message, AIMessage):
            text = _text_of(message).strip()
            if text:
                assistant_texts.append(text)

    for text in assistant_texts[-OPEN_SCAN_MESSAGES:]:
        for item in _open_from(text):
            if item not in open_items:
                open_items.append(item)

    return {
        "task": task,
        # 约束取「最近」的先保留：用户的修订会覆盖早先要求，截断时宁留新的。
        "rules": rules[-MAX_RULES:],
        "turns": turns[-MAX_TURNS:],
        # 被 MAX_TURNS 截掉的回合数要留痕，否则渲染出来像是从第 8 轮才开始的会话。
        "total_turns": len(turns),
        "open": open_items[-MAX_OPEN:],
    }


def is_empty(ledger: dict) -> bool:
    return not any(ledger.get(key) for key in ("task", "rules", "turns", "open"))


def render_ledger(ledger: dict) -> str:
    """渲染成提示词片段：固定骨架，槽位在就一定有内容，不靠概括取舍。"""
    lines = ["【会话状态】"]
    if ledger.get("task"):
        lines.append(f"任务：{ledger['task']}")
    rules = ledger.get("rules") or []
    if rules:
        lines.append("用户约束（原话）：")
        lines.extend(f"- {item}" for item in rules)
    turns = ledger.get("turns") or []
    if turns:
        folded = (ledger.get("total_turns") or len(turns)) - len(turns)
        if folded > 0:
            lines.append(f"进展（更早 {folded} 个回合已折叠）：")
        else:
            lines.append("进展：")
        for turn in turns:
            lines.append(f"[{turn.get('n', '?')}] 用户：{turn.get('user', '')}")
            for item in turn.get("did") or []:
                lines.append(f"    → {item}")
            if turn.get("final"):
                lines.append(f"    → 结论：{turn['final']}")
    open_items = ledger.get("open") or []
    if open_items:
        lines.append("待决：")
        lines.extend(f"- {item}" for item in open_items)
    return "\n".join(lines)


def ledger_path(session_id: str) -> Path:
    return data_root() / "trilobite-chat" / "ledgers" / f"{session_id}.json"


def read_ledger(session_id: str) -> dict | None:
    """读既有台账。任何失败都返回 None：台账是增益，不是依赖。"""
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


def _merge_turns(old: dict | None, new: list[dict]) -> list[dict]:
    """历史被压缩后本次 messages 会缺早期回合，把既有台账里的补回来。"""
    if not old:
        return new
    fresh = {turn.get("user") for turn in new}
    carried = [
        turn for turn in (old.get("turns") or [])
        if isinstance(turn, dict) and turn.get("user") not in fresh
    ]
    merged = carried + new
    merged = merged[-MAX_TURNS:]
    for index, turn in enumerate(merged, 1):
        turn = dict(turn)
        turn["n"] = index
        merged[index - 1] = turn
    return merged


def write_ledger(session_id: str, messages: list) -> dict | None:
    """生成台账并原子落盘。任何失败都只返回 None，不影响调用方。"""
    if not session_id:
        return None
    ledger = build_ledger(messages)
    if is_empty(ledger):
        return None
    old = read_ledger(session_id)
    if old:
        ledger["turns"] = _merge_turns(old, ledger["turns"])
        if not ledger["rules"]:
            ledger["rules"] = old.get("rules") or []
        if not ledger["task"]:
            ledger["task"] = old.get("task") or ""
        # 合并后总回合数取两者较大值：被压缩掉的早期回合已在旧台账里计过数。
        ledger["total_turns"] = max(
            int(ledger.get("total_turns") or 0),
            int(old.get("total_turns") or 0),
            len(ledger["turns"]),
        )
    path = ledger_path(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return ledger
