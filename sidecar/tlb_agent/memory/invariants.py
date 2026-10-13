"""确定性运行不变量检查（不消耗 LLM）。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from tlb_agent.memory.tool_execution import classify_tool_result


_UNKNOWN_PATTERNS = (
    re.compile(r"不知道.*(哪一篇|哪篇|是哪)"),
    re.compile(r"不确定.*(哪一篇|哪篇|目标笔记|是哪)"),
    re.compile(r"没有.*(指明|指定|提到).*(笔记|文章)"),
    re.compile(r"don'?t know which (note|article)", re.I),
    re.compile(r"not sure which (note|article)", re.I),
)

# DSML 命名空间有 ASCII/全角竖线、单/双竖线、可带空格等多种写法；只认 <|DSML|
# 会漏掉全角与双竖线变体（实测泄漏正是双全角竖线）。单独出现「DSML」一词
# （例如正文在讨论这个协议）不算泄漏，必须带竖线包裹。
_PROTOCOL_LEAK = re.compile(
    r"([|｜]{1,2}\s*DSML\s*[|｜]|【引用笔记|tool_call_id|TLB_HOST_TOKEN)",
    re.I,
)


@dataclass(frozen=True)
class Violation:
    code: str
    message: str
    correction: str
    signature: str


class InvariantChecker:
    """三个时点可调用：工具选择后旁白、每轮工具后、最终输出前。"""

    def __init__(self, *, mention_statuses: list[dict[str, str]] | None = None) -> None:
        # [{path, title, status}] status in loaded|truncated|failed
        self.mention_statuses = list(mention_statuses or [])
        self.loaded_paths = {
            m["path"] for m in self.mention_statuses if m.get("status") == "loaded"
        }
        self._last_tool_attempt: tuple[str, str, str, str] | None = None
        self._same_stalled_attempts = 0

    def check_narration(self, narration: str) -> list[Violation]:
        text = narration or ""
        out: list[Violation] = []
        if self.loaded_paths and any(p.search(text) for p in _UNKNOWN_PATTERNS):
            titles = ", ".join(
                m.get("title") or m.get("path", "")
                for m in self.mention_statuses
                if m.get("status") == "loaded"
            )
            out.append(
                Violation(
                    code="MENTION_IDENTITY_CONTRADICTION",
                    message=f"上下文已加载引用笔记，但旁白声称不知道目标：{titles}",
                    correction=(
                        f"自检发现当前已明确引用 {titles}，刚才的旁白不准确，"
                        "已改为直接使用引用正文，不再重复 list_dir/read_file。"
                    ),
                    signature="mention_loaded_but_claimed_unknown",
                )
            )
        return out

    def check_tool_round(
        self,
        tool_names: list[str],
        *,
        narration: str = "",
    ) -> list[Violation]:
        out = self.check_narration(narration)
        names = list(tool_names or [])
        if self.loaded_paths:
            redundant = [n for n in names if n in {"list_dir", "read_file"}]
            # read_file 仅在 truncated 时允许；loaded 时禁止
            if "list_dir" in redundant or (
                "read_file" in redundant
                and all(m.get("status") != "truncated" for m in self.mention_statuses)
            ):
                out.append(
                    Violation(
                        code="REDUNDANT_NOTE_LOOKUP",
                        message="引用正文已加载，不应再调用 list_dir/read_file",
                        correction="已阻止重复笔记查找，请直接基于已加载正文继续。",
                        signature="redundant_list_or_read_after_mention_loaded",
                    )
                )
        return out

    def check_tool_results(self, executions: list[dict[str, Any]]) -> list[Violation]:
        """工具执行后识别真正停滞的重复，而不是把同名工具视为循环。

        搜索、分页和分段读取本来就会连续使用同一工具。只有工具名、参数以及
        结果状态都相同，且成功结果没有变化（或同一调用持续失败）时，才累计
        为无进展尝试。参数或成功结果发生变化都会重置计数。
        """
        out: list[Violation] = []
        for execution in executions:
            name = str(execution.get("name") or "")
            args = execution.get("args") or {}
            output = str(execution.get("output") or "")
            try:
                args_key = json.dumps(args, ensure_ascii=False, sort_keys=True, default=str)
            except (TypeError, ValueError):
                args_key = repr(args)

            status = classify_tool_result(name, output)
            # 成功调用只有返回内容也不变才算停滞；失败调用的错误文案可能包含
            # 动态请求 ID，因此按失败状态归一化，避免无限重试同一个坏请求。
            result_key = output.strip() if status == "success" else status
            attempt = (name, args_key, status, result_key)
            if attempt == self._last_tool_attempt:
                self._same_stalled_attempts += 1
            else:
                self._last_tool_attempt = attempt
                self._same_stalled_attempts = 1

            if self._same_stalled_attempts == 3:
                out.append(
                    Violation(
                        code="REPEATED_TOOL_LOOP",
                        message=f"同一 {name} 调用连续三次未取得新结果",
                        correction=(
                            f"检测到 {name} 使用相同参数连续三次未取得新结果，"
                            "请调整参数或策略；若现有信息已足够，请直接回答用户。"
                        ),
                        signature=f"repeat_tool:{name}",
                    )
                )
        return out

    def check_final_answer(self, answer: str) -> list[Violation]:
        text = answer or ""
        out: list[Violation] = []
        if _PROTOCOL_LEAK.search(text):
            out.append(
                Violation(
                    code="PROTOCOL_LEAK",
                    message="最终回答泄漏了内部协议标记",
                    correction="已检测到内部标记泄漏，请用干净自然语言重述结论，不要输出协议片段。",
                    signature="protocol_leak_in_final",
                )
            )
        out.extend(self.check_narration(text))
        return out

    @staticmethod
    def experience_rule(violation: Violation) -> str:
        mapping = {
            "MENTION_IDENTITY_CONTRADICTION": (
                "当 mention 状态为 loaded 时，用户说「这篇/这篇文章」优先绑定当前 @ 条目；"
                "旁白不得声称不知道目标笔记。"
            ),
            "REDUNDANT_NOTE_LOOKUP": (
                "引用正文状态为 loaded 时，不重复 list_dir/read_file，直接使用已加载正文。"
            ),
            "REPEATED_TOOL_LOOP": "同一工具连续失败或无进展时，停止重复并改用其他路径或向用户说明。",
            "PROTOCOL_LEAK": "最终回答不得包含 DSML/内部系统标记，只用自然语言。",
        }
        return mapping.get(violation.code, violation.correction)
