"""工具声明必须能被 Gemini 原生传输接受。

Gemini 的 functionDeclarations 要求每个参数节点都有类型。裸注解（`steps: list`）
会被转成 `{"type": "array", "items": {}}`，网关对整份请求直接返回
`400 Bad Request`（message 为空），且错误里不指出是哪个参数——非常难排查。

实测（opencode / gemini-4-argon-contributor）：
- `list`        → items: {}                      → 400
- `list[str]`   → items: {type: string}          → 200
- `list[dict]`  → items: {type: object, ...}     → 200

因此这里对工具 schema 做静态体检，把这类问题挡在发版前。
"""

from __future__ import annotations

from typing import Any

import pytest

from tlb_agent.a2ui.tools import A2UI_CATALOG_TOOLS
from tlb_agent.agents.research_agent import _BASE_TOOLS
from tlb_agent.analysis.checkpoint import ANALYSIS_TOOLS
from tlb_agent.plans.plan_tools import PLAN_TOOLS
from tlb_agent.tools.knowledge_base import ZIM_TOOLS
from tlb_agent.tools.memory_tools import MEMORY_TOOLS

_TYPED_KEYS = ("type", "anyOf", "oneOf", "allOf", "$ref", "enum", "const")


def _untyped_nodes(node: Any, path: str = "") -> list[str]:
    """返回 schema 中缺少类型信息的节点路径。"""
    problems: list[str] = []
    if isinstance(node, dict):
        # 空 schema（`{}`）正是裸 `list` 产生的 items，必须判为无类型；
        # 早期版本用 `if node and ...` 把空字典跳过了，导致漏报。
        if not any(key in node for key in _TYPED_KEYS):
            problems.append(path or "<root>")
        for name, child in (node.get("properties") or {}).items():
            problems.extend(_untyped_nodes(child, f"{path}.{name}" if path else name))
        if "items" in node:
            problems.extend(_untyped_nodes(node["items"], f"{path}[]"))
        for key in ("anyOf", "oneOf", "allOf"):
            for index, child in enumerate(node.get(key) or []):
                problems.extend(_untyped_nodes(child, f"{path}<{key}[{index}]>"))
    return problems


def _all_tools() -> list:
    from tlb_agent.plans.plan_tools import build_conversation_plan_tools

    return (
        list(_BASE_TOOLS)
        + list(ANALYSIS_TOOLS)
        + list(PLAN_TOOLS)
        + list(build_conversation_plan_tools("__schema_probe__"))
        + list(A2UI_CATALOG_TOOLS)
        + list(ZIM_TOOLS)
        + list(MEMORY_TOOLS)
    )


def _schema_of(tool: Any) -> dict[str, Any]:
    """取工具参数的完整 JSON schema。

    LangChain 的 `BaseTool.args` 只包含 properties 映射（不含 type=object 包装），
    直接当 schema 遍历会把根节点误判成无类型。
    """
    args_schema = getattr(tool, "args_schema", None)
    if args_schema is not None:
        if hasattr(args_schema, "model_json_schema"):
            return args_schema.model_json_schema()
        if hasattr(args_schema, "schema"):
            return args_schema.schema()
    return {"type": "object", "properties": dict(getattr(tool, "args", None) or {})}


@pytest.mark.parametrize("tool", _all_tools(), ids=lambda tool: tool.name)
def test_tool_schema_has_no_untyped_nodes(tool) -> None:
    problems = _untyped_nodes(_schema_of(tool))
    assert not problems, (
        f"工具 {tool.name} 的参数缺少类型注解：{problems}。"
        "裸 `list`/`dict` 会被转成空 schema，Gemini 原生传输对整份请求返回 400。"
        "请写成 list[str] / list[dict] 等具体类型。"
    )


def test_checker_flags_empty_items_schema() -> None:
    """体检函数自身要能识别 `items: {}`——这是裸 `list` 的确切产物。"""
    schema = {"type": "object", "properties": {"steps": {"type": "array", "items": {}}}}
    assert _untyped_nodes(schema) == ["steps[]"]


def test_analysis_outline_steps_declared_as_object_array() -> None:
    """本次 400 的直接原因：steps 曾被声明成无类型数组。"""
    outline = next(tool for tool in ANALYSIS_TOOLS if tool.name == "submit_analysis_outline")
    steps = _schema_of(outline)["properties"]["steps"]
    assert steps["type"] == "array"
    assert steps["items"].get("type") == "object"
