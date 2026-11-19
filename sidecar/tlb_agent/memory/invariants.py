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
        # 本轮各工具被调用次数。用来判断「某条经验的前提条件是否成立」，
        # 见 applicable_signatures。
        self._tool_call_counts: dict[str, int] = {}
        # 本轮触发过的全部经验签名（含工具轮与最终答案轮）。经验成败判定
        # 不能只看最后一次 check_final_answer：repeat_tool 这类规则在工具轮
        # 就已触发，收尾时再查一次是查不到的，会被误记成 success。
        self.violated_signatures: set[str] = set()

    def note_violations(self, violations: list[Any]) -> None:
        """记录本轮已触发的签名，供收尾时统一回填经验成败。"""
        for v in violations or []:
            sig = getattr(v, "signature", "")
            if sig:
                self.violated_signatures.add(str(sig))

    def applicable_signatures(self) -> set[str]:
        """本轮**可能被违反**的经验签名集合，即前提条件成立的规则。

        这是经验成败判定的关键：一条「引用已加载时不要声称不知道」的经验，
        在本轮根本没加载任何引用时**什么都没证明**。把它记为 success 会让
        success_count 只反映「跑过多少次」，而不是「拦住过多少次」——
        与原来只记 hit 的错误一样，只是换了个字段名。

        所以 success 只在「前提成立且未触发」时记；前提不成立的轮次不投票。
        """
        out: set[str] = set()
        if self.loaded_paths:
            out.add("mention_loaded_but_claimed_unknown")
            out.add("redundant_list_or_read_after_mention_loaded")
        # repeat_tool 要连续 3 次同参才触发；只要本轮调用过 2 次，
        # 这条规则就已经处在「可能触发」的位置上。
        for name, count in self._tool_call_counts.items():
            if count >= 2:
                out.add(f"repeat_tool:{name}")
        # 最终输出必然产出，泄漏检查在任何一轮都可评估。
        out.add("protocol_leak_in_final")
        return out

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
        for name in names:
            self._tool_call_counts[name] = self._tool_call_counts.get(name, 0) + 1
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
        self.note_violations(out)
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
        self.note_violations(out)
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
        self.note_violations(out)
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
