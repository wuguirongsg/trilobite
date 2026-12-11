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
# 12 在真实会话上不够用：当时 total_turns=17，被切掉的 P0/P1 那段恰好是
# 「后来为什么改方向」的来源，注释里的折中理由并不成立。改成 20 并以
# MAX_LEDGER_CHARS 兜体积——回合数不是成本，字符数才是。
MAX_TURNS = 20
# 台账整体体积上限。回合再多也要能装进 ~2.5K tokens，否则它自己就成了负担。
MAX_LEDGER_CHARS = 5000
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
# 且只看这条文本的收尾几行：整篇扫描会把正文里的列表项也当成待办。
OPEN_TAIL_LINES = 3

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
# 抽不出内容时 build_tool_evidence 返回的占位：留着只会占位置。
_PLACEHOLDER_EVIDENCE = ("...", "…", "-", "—")

# --- 注入前缀 -----------------------------------------------------------------
# 台账注入到用户消息前部后，下一轮读到的 HumanMessage 已经是「台账 + 用户原话」。
# 若原样再抽一遍，台账就会把自己当成用户说的话记回去：实测真实会话里出现了
# 约束区重复条目、以及「[12] 用户：【会话状态｜系统自动维护…」这种自指回合。
_LEDGER_HEAD = "【会话状态｜"
_INJECT_SEP = "\n———\n"

# --- 历史工具轨迹 -------------------------------------------------------------
# 已完成回合的工具轨迹不是 ToolMessage，而是渲染成纯文本塞在 assistant 消息里
# （见 _render_tool_trace）。只认 ToolMessage 就必然把 did 抽成空——真实会话里
# 11 个历史回合的 did 全是 []，因果链正好断在这里。
_TRACE_HEAD = "【历史工具轨迹"
_TRACE_EMPTY_MARK = "（输出已省略"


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
    """剥掉台账注入前缀，只留用户真正敲进去的话。

    注入格式固定为首行标注 + 台账块 + ``———`` + 用户原话；没有就原样返回。
    """
    if not text.startswith(_LEDGER_HEAD):
        return text
    head, sep, tail = text.partition(_INJECT_SEP)
    if not sep:
        # 分隔符缺失（旧版本或人工粘贴）：退化成「丢掉首行标注及其后的台账块」，
        # 找不到台账块尾巴时至少不把整段自指内容当用户原话。
        return ""
    return tail.lstrip("\n")


_BULLET = re.compile(r"^[-*•·]\s*|^\d+[.、．)]\s*")


def _clean_bullet(text: str) -> str:
    """去掉列表符号：用户用「1. xxx」列举时，渲染层不要再多叠一层 ``- ``。"""
    return _BULLET.sub("", text.strip()).strip()


# 渲染层统一给每条规则加 ``- ``，所以「以 - 开头」本身就是叠加痕迹；
# 编号（``1.``）是用户自己写的结构，不能跟着剥。
_LIST_PREFIX = re.compile(r"^[-*•·]\s+")


def _normalize_rules(rules) -> list[str]:
    """清掉约束区的叠加前缀并去重。

    旧版注入前缀没被剥离时，台账会把自己渲染出的「- 1. …」当成用户新说的话
    再收一遍，约束区于是叠成「- 1.」「- - 1.」「- - - 1.」——同一句话多层。
    这种脏数据落盘后不会自愈：新抽取的规则为空时 write_ledger 会继承旧规则。
    所以读取与写入两侧都归一化，让它收敛回一条。
    """
    out: list[str] = []
    for raw in rules or []:
        text = str(raw or "").strip()
        # 逐层剥：污染是每轮叠一层的，一次替换去不干净。
        while True:
            stripped = _LIST_PREFIX.sub("", text).strip()
            if stripped == text:
                break
            text = stripped
        if text and text not in out:
            out.append(text)
    return out


def _is_self_reference(user: object) -> bool:
    """这个回合的「用户原话」其实是台账自己被记回去的。

    注入前缀未被剥离时（旧版本）会产生这种回合：user 整段是「【会话状态｜…」。
    它会长期留在落盘台账里，每轮注入都重现一次，所以读取与合并时都丢弃。
    """
    return str(user or "").lstrip().startswith("【会话状态")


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
    evidence = _drop_progress(evidence)
    # 「原则：」「=== 标题 ===」这类只有引导词、没有内容，说明不了做了什么。
    if evidence.endswith(("：", ":")) or evidence in _PLACEHOLDER_EVIDENCE:
        return ""
    return evidence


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


def _first_substantive(lines: list[str], start: int, window: int = 8) -> str:
    for index in range(start, min(start + window, len(lines))):
        line = lines[index].strip()
        if not line or _TABLE_RULE.match(line) or _PROGRESS_LINE.match(line):
            continue
        if line.startswith(("- ", "【")):
            continue
        return line
    return ""


def _did_from_trace(text: str) -> list[str]:
    """从 assistant 消息里的历史工具轨迹块抽「动作 → 结论」。

    轨迹由 ``_render_tool_trace`` 生成为**纯文本**（``- 工具(参数) → 结论``），
    不是 ToolMessage。只认 ToolMessage 就必然把 did 抽成空——真实会话里 11 个
    历史回合的 did 全是 []，因果链断在这里。

    带原始输出的旧回合形如 ``- 工具(参数) →`` 换行接输出，取输出的首个实质行；
    已被折叠的回合直接带一行证据，原样收下。
    """
    if _TRACE_HEAD not in text:
        return []
    lines = text.splitlines()
    start = next(
        (i for i, line in enumerate(lines) if line.startswith(_TRACE_HEAD)), 0
    )
    found: list[str] = []
    for index in range(start + 1, len(lines)):
        line = lines[index].strip()
        if not line.startswith("- ") or "→" not in line:
            continue
        call, _, rest = line[2:].partition("→")
        call = call.strip()
        evidence = rest.strip()
        if not evidence:
            evidence = _first_substantive(lines, index + 1)
        elif evidence.startswith(_TRACE_EMPTY_MARK):
            evidence = ""
        # 「原则：」这类只有引导词、内容在别处的行，收进来只占位置。
        if (
            evidence.endswith(("：", ":"))
            or _THIN_EVIDENCE.match(evidence)
            or evidence in _PLACEHOLDER_EVIDENCE
        ):
            evidence = ""
        if evidence:
            found.append(
                _clip(f"{call}: {_clip(evidence, CONCLUSION_CHARS)}", MAX_DID_CHARS)
            )
        elif call:
            # 连输出都被省略时，至少留下「调过什么」——那是重查的入口。
            found.append(_clip(call, MAX_DID_CHARS))
    return found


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


_NUMBERED = re.compile(r"^\s*\d+[.、．)]\s*(.+)$")


def _numbered_items(text: str) -> list[str]:
    """用户用编号条列要求时，每一项都算约束——这是位置信号，不靠词表。

    真实会话里「1. 关于 P2…应该优先优化这个 / 2. 关于 P3 我觉得可以晚一点再定」
    的第二条不含任何约束词，只靠 ``_RULE_MARK`` 会整条漏掉，而用户明确列举就是
    明确要求。前两版都栽在「用词表猜语义」，这里改用结构。
    """
    found: list[str] = []
    for raw in text.splitlines():
        match = _NUMBERED.match(raw)
        if not match:
            continue
        item = _clean_bullet(match.group(1))
        if len(item) >= MIN_SENTENCE_CHARS and not _OPEN_MARK.search(item):
            found.append(_clip(item, MAX_USER_CHARS))
    return found


def _dedup_key(text: str) -> str:
    """去重键：忽略首尾空白与句末标点。

    同一句要求在相邻两轮被重复陈述时，一处带句号一处不带，直接字符串比较会
    在约束区留下两条一模一样的条目。
    """
    return _clean_bullet(text).rstrip("。．.；;！!，,").strip()


def _rules_from(text: str) -> list[str]:
    found = _numbered_items(text)
    seen = {_dedup_key(item) for item in found}
    for sentence in _CLAUSE_SPLIT.split(text):
        sentence = _clean_bullet(sentence)
        if len(sentence) < MIN_SENTENCE_CHARS:
            continue
        # 问句是讨论，不是约束：「那你建议是先做 P2 还是 P3-b？」不该进约束区。
        if _OPEN_MARK.search(sentence):
            continue
        if _RULE_MARK.search(sentence):
            item = _clip(sentence, MAX_USER_CHARS)
            key = _dedup_key(item)
            if key not in seen:
                seen.add(key)
                found.append(item)
    return found


def _strip_code_blocks(text: str) -> str:
    """去掉 ``` 围栏内的内容。

    回答里常有代码块用来展示台账/日志样本，里面的「任务：…」「【会话状态】」
    会被当成结论或约束收走——真实回放里结论一度变成「任务：今天折腾这个上下文的
    问题…（原文 130 字）」。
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

    真实回答常以 Markdown 标题（``## 完成度``）或表格开头，直接取首行会把
    标题当成结论——回放里 4 个回合的「结论」全是 ``## xxx``，等于没有。
    命中实质段落后取整段而非首句：「任务跑完了。先说一件出乎意料的事：这个
    任务本身不成立」里，有价值的是第二句。
    """
    text = _strip_code_blocks(text)
    for raw in text.splitlines():
        line = raw.strip()
        # 轨迹块永远拼在消息末尾（见 _render_tool_trace 的调用点），它之后没有正文。
        if line.startswith(_TRACE_HEAD):
            break
        # 【会话状态】【历史 Deep Analysis…】这类块头是引用或回放，不是结论。
        if line.startswith("【"):
            continue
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


def _is_open_candidate(sentence: str) -> bool:
    """「待决」只收真问题。

    回放里这个槽位曾装进表格行、``?? docs/design/…`` 的 git status 输出、一段
    JSON 片段，以及助手回答里引用的台账行——全是排版残留，没有一条是待办。
    """
    if "|" in sentence or "→" in sentence:
        return False
    if sentence.startswith(("??", "{", "}", '"', "[", "【", "-")):
        return False
    if '":' in sentence or "http://" in sentence or "https://" in sentence:
        return False
    return True


def _open_from(text: str) -> list[str]:
    """未决问题只看回答收尾几行。

    整篇扫描会把正文里的条目当成待办——实测「**``open`` 加过滤**：现在装的是
    表格行…」这种列表项被收进过待决区。提问在结构上有位置：在回答末尾。
    """
    if _TRACE_HEAD in text:
        text = text.split(_TRACE_HEAD)[0]
    text = _strip_code_blocks(text)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    found = []
    for line in lines[-OPEN_TAIL_LINES:]:
        for sentence in _CLAUSE_SPLIT.split(line):
            sentence = _clean_bullet(sentence)
            if len(sentence) < MIN_SENTENCE_CHARS or not _OPEN_MARK.search(sentence):
                continue
            if not _is_open_candidate(sentence):
                continue
            item = _clip(sentence, MAX_USER_CHARS)
            if item not in found:
                found.append(item)
    return found


def _split_turns(messages: list, calls: dict) -> list[dict]:
    """按 HumanMessage 切回合，把每回合的工具证据与收尾结论挂回去。"""
    turns: list[dict] = []
    current: dict | None = None
    for message in messages:
        if isinstance(message, SystemMessage):
            continue
        if isinstance(message, HumanMessage):
            # 注入过的台账前缀必须先剥掉，否则台账会把自己记回用户原话。
            text = _strip_injected(_text_of(message)).strip()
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
            text = _text_of(message).strip()
            if not text:
                continue
            # 已完成回合的工具轨迹是文本块，ToolMessage 路径覆盖不到它们。
            current["did"].extend(_did_from_trace(text))
            # 工具轮的 commentary 也会落到这里；取最后一条非空文本即收尾结论。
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
            text = _strip_injected(_text_of(message)).strip()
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

    return _fit_ledger({
        "task": task,
        # 约束取「最近」的先保留：用户的修订会覆盖早先要求，截断时宁留新的。
        "rules": rules[-MAX_RULES:],
        "turns": turns[-MAX_TURNS:],
        # 被 MAX_TURNS 截掉的回合数要留痕，否则渲染出来像是从第 8 轮才开始的会话。
        "total_turns": len(turns),
        "open": open_items[-MAX_OPEN:],
    })


def _fit_ledger(ledger: dict) -> dict:
    """按体积而不是回合数收口：从最早的回合开始丢，直到渲染结果进预算。

    回合数是间接指标——一个回合可能带两条长证据；真正要控的是注入体积。
    丢掉的回合仍计入 total_turns，渲染时会标注「更早 N 个回合已折叠」。
    """
    turns = ledger.get("turns") or []
    while turns and len(render_ledger(ledger)) > MAX_LEDGER_CHARS:
        turns = turns[1:]
        ledger["turns"] = turns
    return ledger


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


_LEGACY_KEYS = ("goal", "requests", "constraints", "done")


def _migrate_legacy(data: dict) -> dict:
    """旧版（goal/requests/constraints/done）字段就地升级成新结构。

    不迁移会丢掉升级后第一轮注入：新结构的 is_empty 只认 task/rules/turns/open，
    读到旧台账时四键全空，被判定为空直接跳过——真实会话里确实白丢了一轮。
    旧版 requests 与 done 分开记、没有配对关系，无法还原成回合对，只保留能直接
    映射的部分（目标、约束、待决），回合由本轮 messages 重抽。
    """
    if not any(key in data for key in _LEGACY_KEYS):
        return data
    rules = data.get("rules") or data.get("constraints") or []
    if not isinstance(rules, list):
        rules = []
    open_items = data.get("open") or []
    if not isinstance(open_items, list):
        open_items = []
    return {
        "task": data.get("task") or data.get("goal") or "",
        "rules": [str(item) for item in rules if str(item).strip()],
        "turns": data.get("turns") or [],
        "total_turns": int(data.get("total_turns") or 0),
        "open": [str(item) for item in open_items if str(item).strip()],
    }


def read_ledger(session_id: str) -> dict | None:
    """读既有台账。任何失败都返回 None：台账是增益，不是依赖。"""
    if not session_id:
        return None
    try:
        path = ledger_path(session_id)
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        data = _migrate_legacy(data)
        # 旧版留下的脏数据就地收敛：叠加的规则前缀去重、自指回合丢弃。
        data["rules"] = _normalize_rules(data.get("rules"))
        data["turns"] = [
            turn
            for turn in (data.get("turns") or [])
            if isinstance(turn, dict) and not _is_self_reference(turn.get("user"))
        ]
        return data
    except Exception:
        return None


def _merge_turns(old: dict | None, new: list[dict]) -> list[dict]:
    """历史被压缩后本次 messages 会缺早期回合，把既有台账里的补回来。"""
    if not old:
        return new
    fresh = {turn.get("user") for turn in new}
    carried = [
        turn for turn in (old.get("turns") or [])
        if isinstance(turn, dict)
        and turn.get("user") not in fresh
        and not _is_self_reference(turn.get("user"))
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
    # 落盘前再收敛一次：本轮抽取也可能带出不干净的前缀（旧注入残留）。
    ledger["rules"] = _normalize_rules(ledger.get("rules"))
    ledger["turns"] = [
        turn
        for turn in (ledger.get("turns") or [])
        if isinstance(turn, dict) and not _is_self_reference(turn.get("user"))
    ]
    path = ledger_path(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return ledger
