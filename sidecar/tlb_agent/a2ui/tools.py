"""render_ui 工具：把 A2UI 消息交给校验器，返回前端可直接渲染的 surface 快照。

能力开关：默认关闭（`TLB_A2UI_ENABLED` 为真才暴露工具）。关闭时工具不出现在
能力面上，教学提示词也不会注入（见 research_agent 的 guidance 组装）。
I7 会把该开关接到设置页的真实配置项上，此处先走环境变量。
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

from langchain_core.tools import tool

from tlb_agent.a2ui.catalog import CATALOG_ID, THEME_PACKS, catalog_prompt_block
from tlb_agent.a2ui.validator import apply_messages

_ENV_FLAG = "TLB_A2UI_ENABLED"
_TRUTHY = {"1", "true", "yes", "on"}
_SURFACE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_MAX_SUMMARY = 200
_MAX_TITLE = 60

_override: bool | None = None


def a2ui_enabled() -> bool:
    if _override is not None:
        return _override
    return os.environ.get(_ENV_FLAG, "").strip().lower() in _TRUTHY


def set_a2ui_enabled_for_test(value: bool | None) -> None:
    """测试用覆盖；None 表示回到环境变量判定。"""
    global _override
    _override = value


def _build_render_ui(conversation_id: str):
    @tool
    def render_ui(surface_id: str, messages: list, summary: str, title: str = "") -> str:
        """在对话里生成/更新一块界面（A2UI + Material 3）。只在界面比纯文字更能降低用户操作成本时使用。

        适用：多方案或多字段的结构化对比、需要用户选择或填写、表格与数值结果、
        多步操作与状态回显、卡片化的信息摘要。不适用：解释性回答、短结论、代码、
        需要推理链的论证——那些继续用文本。**每次生成都必须同时给出一段可独立
        读懂的文字摘要**，界面是增强而不是唯一载体。
        先分重点与次要项：新闻首页最多展示 8 条，使用一条 NewsItem(prominence=lead)
        和分类 Section(variant=editorial) 内的紧凑 List[NewsItem]。每条必须有独立
        的 headline、summary、source、原文 url；time/imageUrl 只填原文可核实的值。
        不要用单个 Text 罗列标题，也不要把来源写在整个 Section 上。
        对比多字段用 DataTable，关键数值用 Stat。

        Args:
          surface_id: 本次界面的稳定 id（字母数字与 _ -）。同一 id 再次调用即原地更新；
            新界面换新 id。
          messages: A2UI 消息数组，按序生效，只允许四种，每种一条消息一个键：
            - createSurface: {surfaceId, catalogId, theme?: {themeId}}
              首次必须创建；catalogId 固定为 __CATALOG_ID__；
              themeId 可选，取值：__THEME_PACKS__。不确定就用 neutral。
            - updateComponents: {surfaceId, components:[{id, component, props}]}
              扁平邻接表，必须有一个 id 为 "root" 的根组件；同 id 重发即覆盖。
              可用组件与属性见下。
            - updateDataModel: {surfaceId, value:{...}, path?:"/a/b"}
              绑定数据（TextField 的 value 用 {"path":"/字段"} 读取）。
            - deleteSurface: {surfaceId}
          summary: 一句话说明这块界面展示了什么（必填，会进上下文与历史记录）。
          title: 界面顶部可见的短标题（可选，最多 60 字；与 summary 分开）。
            首次创建建议填写，如「今日要闻」；后续更新不填则保留原标题。
            __COMPONENTS__
            children 是子组件 id 列表；gap 取 none/xs/s/m/l/xl；
            当前 L2 提交链路尚未接通，Button.action 会显示为禁用；
            需要用户选择时，请在正文引导用户直接回复，不要绘制无效提交按钮。

        单次最多 40 条消息、60 个组件；单 surface 最多 200 个组件、深度 20。
        校验失败会返回 errors（标准 VALIDATION_FAILED），请修正后重试一次；
        仍失败就改用文本回答，不要反复重试。
        """
        text = str(summary or "").strip()
        visible_title = str(title or "").strip()
        errors: list[dict[str, Any]] = []
        if not _SURFACE_ID_RE.match(str(surface_id or "")):
            errors.append(
                {
                    "code": "VALIDATION_FAILED",
                    "message": "surface_id 必须是 1-64 位的字母数字与 _ -",
                    "path": "/surface_id",
                }
            )
        if not text:
            errors.append(
                {
                    "code": "VALIDATION_FAILED",
                    "message": "summary 必填：请用一句话说明这块界面展示了什么",
                    "path": "/summary",
                }
            )
        elif len(text) > _MAX_SUMMARY:
            text = text[:_MAX_SUMMARY].rstrip()
        if len(visible_title) > _MAX_TITLE:
            errors.append(
                {
                    "code": "VALIDATION_FAILED",
                    "message": f"title 不能超过 {_MAX_TITLE} 字",
                    "path": "/title",
                }
            )
        if errors:
            return json.dumps({"ok": False, "errors": errors}, ensure_ascii=False)

        result = apply_messages(conversation_id, str(surface_id), messages, summary=text, title=visible_title)
        if not result.get("ok"):
            return json.dumps(
                {
                    "ok": False,
                    "errors": result.get("errors", []),
                    "retry_hint": "请按 errors 修正后重试一次；若仍失败，改用文本回答。",
                },
                ensure_ascii=False,
            )
        return json.dumps(
            {
                "ok": True,
                "ui_surface": result,
                "note": "界面已生成；请在回复里同时给出一段可独立读懂的文字摘要。",
            },
            ensure_ascii=False,
        )

    render_ui.description = (
        (render_ui.description or "")
        .replace("__CATALOG_ID__", CATALOG_ID)
        .replace("__THEME_PACKS__", " / ".join(THEME_PACKS))
        .replace("__COMPONENTS__", catalog_prompt_block())
    )
    return render_ui


def build_a2ui_tools(conversation_id: str, *, force: bool = False) -> list:
    """按能力开关返回 A2UI 工具；关闭时返回空列表（工具不暴露）。"""
    if not force and not a2ui_enabled():
        return []
    return [_build_render_ui(conversation_id)]


# 工具目录展示用（设置页只读目录；不受运行开关影响）
A2UI_CATALOG_TOOLS = build_a2ui_tools("__catalog__", force=True)
