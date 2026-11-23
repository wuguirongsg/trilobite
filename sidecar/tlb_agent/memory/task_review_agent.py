"""任务复盘：Reflexion 式模型反思。

复盘的判断权归模型：把「用户本轮原话 / 本轮实际执行过的工具记录 / 助手准备
发出的回答草稿」打包成一次独立的结构化自评，让模型回答「这一轮到底有没有
交付用户要的东西」。

代码只做两件事：
1. 取证与打包（下面这些纯函数，可单测，不依赖模型）；
2. 兜底：模型不可用、超时或输出不可解析时返回 None，由调用方回退到
   task_completion_reflect 的确定性行为检查（那里只校验行为事实，不猜意图）。
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from tlb_agent.memory.task_completion_reflect import is_smalltalk

DEFAULT_TIMEOUT_SECONDS = 20.0
_MAX_TOOL_RECORDS = 24
_MAX_OUTPUT_CHARS = 240
_MAX_GOAL_CHARS = 4000
_MAX_DRAFT_CHARS = 3000
# 没有工具执行时，只有回答足够长（像是真在做一件任务）才值得花一次模型调用。
_DRAFT_FOR_MODEL_THRESHOLD = 600

_SYSTEM_PROMPT = """你是任务复盘（Reflexion 的反思环节）的审查器。你的唯一职责：判断助手这一轮是否真的交付了用户这一轮要的东西。

判断依据只有三样：用户本轮原话、本轮实际执行过的工具记录、助手准备发给用户的回答草稿。

判定原则：
1. 按语义理解用户要的结果，不要因为原话里出现某个字眼就断定要求。例如「你检查一下」通常是要核对现状并给出结论，不等于要求联网检索；「调研」出现在评价或名词里也不等于要求做调研。
2. 缺口必须是「用户明确要的、而这一轮确实没做」的事，并且能在执行记录或草稿里找到证据。不要替用户追加他没要求的工作。
3. 以下算缺口：调用了工具但回答为空；回答只描述过程、没给出用户要的结果；声称做了却没有对应的执行记录。
4. 用户只是问一句话、闲聊、或请求本身已被完整回答——判 ok。
5. 「已经做完」类声称不属于「不确定」范围：回答里说已经改了文件/代码/配置、已经加上某个功能、已经提交、已经发布，而执行记录里没有对应的写入或命令动作（写文件、shell、python 都算）时，必须判不通过（gaps 写清是哪一句声称、缺什么记录）。这是可核对的矛盾，不是语义猜测。
6. 工具记录里带「参数：」时，用它核对声称的落点：说了改了某个文件，就应能在参数或工作区产物证据里看到那个文件。声称改了 X、而产物证据显示 X 不在改动清单里，判不通过。
7. 工作区产物证据只说明「有没有动过东西」，不说明做得好不好：它显示无改动而回答宣称已改完时以证据为准；它显示有改动也不能替回答的质量背书，质量仍按用户目标判断。
8. 除第 5~7 条外，拿不准的语义判断判 ok，并在 summary 里写清不确定点。宁可漏报，不要凭猜测逼助手重做一遍。

只输出单个 JSON 对象，不要解释文字，不要 Markdown 围栏：
{"ok": true 或 false, "gaps": ["一句话缺口"], "continue_prompt": "ok 为 false 时给助手的具体补做指令（中文、简洁、可执行）", "summary": "一句话复盘结论（中文、给用户看、不要出现字段名）"}
"""


def _normalize_records(tool_records: Any) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for raw in tool_records or []:
        if hasattr(raw, "model_dump"):
            record = raw.model_dump()
        elif isinstance(raw, dict):
            record = dict(raw)
        else:
            continue
        if not str(record.get("name") or "").strip():
            continue
        normalized.append(record)
    return normalized


def _format_args(record: dict[str, Any]) -> str:
    """取出工具的关键参数摘要（path/command/query…），让复盘看到「改了什么」。"""
    context = record.get("context")
    if not isinstance(context, dict):
        return ""
    raw_args = context.get("args")
    if not isinstance(raw_args, dict):
        return ""
    parts = [f"{key}={value}" for key, value in raw_args.items() if str(value or "").strip()]
    return " ".join(parts)[:240]


def format_tool_records(tool_records: Any) -> str:
    """把本轮工具执行记录压成可读清单（聚合计数 + 参数 + 截断输出）。"""
    records = _normalize_records(tool_records)
    if not records:
        return "（本轮没有执行任何工具）"

    aggregated: dict[str, int] = {}
    for record in records:
        name = str(record.get("name") or "")
        aggregated[name] = aggregated.get(name, 0) + 1
    head = "；".join(f"{name}×{count}" for name, count in aggregated.items())

    lines = [f"按工具聚合：{head}"]
    for record in records[:_MAX_TOOL_RECORDS]:
        output = str(record.get("output") or "").replace("\n", " ").strip()
        if len(output) > _MAX_OUTPUT_CHARS:
            output = output[:_MAX_OUTPUT_CHARS] + "…"
        line = (
            f"- {record.get('name')} [{record.get('status') or 'unknown'}]"
            f" 来源={record.get('source') or 'parent'}"
        )
        args_text = _format_args(record)
        if args_text:
            line += f" 参数：{args_text}"
        if output:
            line += f" 输出：{output}"
        lines.append(line)
    if len(records) > _MAX_TOOL_RECORDS:
        lines.append(f"（其余 {len(records) - _MAX_TOOL_RECORDS} 条记录已省略）")
    return "\n".join(lines)


def build_review_messages(
    *,
    user_goal: str,
    draft_answer: str,
    tool_records: Any,
    workspace_evidence: Any = None,
) -> list[Any]:
    draft = (draft_answer or "").strip()
    if len(draft) > _MAX_DRAFT_CHARS:
        draft = draft[:_MAX_DRAFT_CHARS] + "\n…（草稿后文已截断）"
    goal = (user_goal or "").strip()
    if len(goal) > _MAX_GOAL_CHARS:
        goal = goal[:_MAX_GOAL_CHARS] + "…（原话后文已截断）"
    if workspace_evidence is None:
        evidence_text = "（未采集：本轮没有出现完成声称，或当前无工作区）"
    else:
        summary_fn = getattr(workspace_evidence, "summary", None)
        evidence_text = summary_fn() if callable(summary_fn) else str(workspace_evidence)
    body = "\n".join(
        [
            "【用户本轮原话】",
            goal or "（空）",
            "",
            "【本轮工具执行记录】",
            format_tool_records(tool_records),
            "",
            "【工作区产物证据】",
            evidence_text,
            "",
            "【助手准备发出的回答草稿】",
            draft or "（空）",
            "",
            "请输出 JSON。",
        ]
    )
    return [SystemMessage(content=_SYSTEM_PROMPT), HumanMessage(content=body)]


def _loads_object(text: str) -> dict[str, Any] | None:
    try:
        data = json.loads(text)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def parse_review_payload(text: str) -> dict[str, Any] | None:
    """解析模型输出；容忍 ```json 围栏与前后说明文字。不可用就返回 None。"""
    raw = (text or "").strip()
    if not raw:
        return None
    fenced = re.search(r"```(?:json)?\s*(.+?)```", raw, re.S | re.I)
    if fenced:
        raw = fenced.group(1).strip()

    data = _loads_object(raw)
    if data is None:
        start, end = raw.find("{"), raw.rfind("}")
        if start >= 0 and end > start:
            data = _loads_object(raw[start : end + 1])
    if data is None:
        return None

    raw_ok = data.get("ok")
    if isinstance(raw_ok, bool):
        ok = raw_ok
    elif isinstance(raw_ok, str):
        ok = raw_ok.strip().lower() in {"true", "yes", "1", "ok", "通过"}
    else:
        return None

    gaps = [str(gap).strip() for gap in (data.get("gaps") or []) if str(gap).strip()]
    continue_prompt = str(data.get("continue_prompt") or "").strip()
    summary = str(data.get("summary") or "").strip()
    if not ok and not (gaps or continue_prompt):
        # 判了不通过却给不出任何缺口：当作不可用，交给确定性兜底。
        return None
    return {
        "ok": ok,
        "gaps": gaps,
        "continue_prompt": continue_prompt,
        "summary": summary,
    }


def _coerce_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks: list[str] = []
        for part in content:
            if isinstance(part, dict):
                chunks.append(str(part.get("text") or ""))
            else:
                chunks.append(str(part))
        return "".join(chunks)
    return str(content or "")


def should_call_model(
    *,
    user_goal: str,
    draft_answer: str,
    has_tool_activity: bool,
) -> bool:
    """控制自评成本：寒暄不调；有工具活动必调；纯对话只在回答够长时调。"""
    if is_smalltalk(user_goal):
        return False
    if has_tool_activity:
        return True
    return len((draft_answer or "").strip()) >= _DRAFT_FOR_MODEL_THRESHOLD


async def review_task_completion_with_model(
    *,
    llm: Any,
    user_goal: str,
    draft_answer: str,
    tool_records: Any,
    workspace_evidence: Any = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any] | None:
    """让模型做一次反思；任何失败都返回 None（调用方回退确定性检查）。"""
    messages = build_review_messages(
        user_goal=user_goal,
        draft_answer=draft_answer,
        tool_records=tool_records,
        workspace_evidence=workspace_evidence,
    )
    try:
        response = await asyncio.wait_for(llm.ainvoke(messages), timeout=timeout)
    except Exception:
        return None

    parsed = parse_review_payload(_coerce_text(getattr(response, "content", response)))
    if parsed is None:
        return None

    issues = parsed["gaps"]
    summary = parsed["summary"]
    if parsed["ok"]:
        return {
            "ok": True,
            "issues": [],
            "continue_prompt": "",
            "summary": summary or "任务复盘通过：已对照用户本轮目标检查交付。",
            "visible": True,
            "source": "model",
        }

    if not summary:
        summary = "任务复盘发现缺口：" + "；".join(issues)
    continue_prompt = parsed["continue_prompt"] or (
        "【任务复盘未通过，请继续完成后再结束】问题："
        + "；".join(issues)
        + "。请补做缺失步骤后，用简洁中文向用户说明结果。"
    )
    return {
        "ok": False,
        "issues": issues,
        "continue_prompt": continue_prompt,
        "summary": summary,
        "visible": True,
        "source": "model",
    }
