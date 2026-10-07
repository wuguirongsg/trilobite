"""render_ui 工具：把 A2UI 消息交给校验器，返回前端可直接渲染的 surface 快照。

能力开关：默认关闭（`TLB_A2UI_ENABLED` 为真才暴露工具）。关闭时工具不出现在
能力面上，教学提示词也不会注入（见 research_agent 的 guidance 组装）。
I7 会把该开关接到设置页的真实配置项上，此处先走环境变量。
"""

from __future__ import annotations

import json
import os
import re
from copy import deepcopy
from typing import Any

from langchain_core.tools import tool

from tlb_agent.a2ui.catalog import CATALOG_ID, THEME_PACKS, catalog_prompt_block
from tlb_agent.a2ui.lint import lint_surface
from tlb_agent.a2ui.validator import apply_messages
from tlb_agent.tools.article_preview import get_article_previews, _public_url

_ENV_FLAG = "TLB_A2UI_ENABLED"
_TRUTHY = {"1", "true", "yes", "on"}
_SURFACE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_MAX_SUMMARY = 200
_MAX_TITLE = 60
_MAX_NEWS_PREVIEWS = 8

_override: bool | None = None


def a2ui_enabled() -> bool:
    if _override is not None:
        return _override
    return os.environ.get(_ENV_FLAG, "").strip().lower() in _TRUTHY


def set_a2ui_enabled_for_test(value: bool | None) -> None:
    """测试用覆盖；None 表示回到环境变量判定。"""
    global _override
    _override = value


def _enrich_news_messages(messages: list) -> list:
    """按原文链接补齐模型遗漏的图片和发布时间，不改动模型提交的消息。"""
    enriched = deepcopy(messages)
    stories: list[tuple[dict, str]] = []
    for message in enriched:
        if not isinstance(message, dict):
            continue
        update = message.get("updateComponents")
        if not isinstance(update, dict) or not isinstance(update.get("components"), list):
            continue
        for component in update["components"]:
            if not isinstance(component, dict) or component.get("component") != "NewsItem":
                continue
            props = component.get("props")
            if not isinstance(props, dict) or (props.get("imageUrl") and props.get("time")):
                continue
            url = _public_url(props.get("url"))
            if url:
                stories.append((props, url))
    urls = list(dict.fromkeys(url for _, url in stories))[:_MAX_NEWS_PREVIEWS]
    if not urls:
        return enriched
    previews = {item["url"]: item for item in get_article_previews(urls)}
    for props, url in stories:
        preview = previews.get(url, {})
        if not props.get("imageUrl") and preview.get("image_url"):
            props["imageUrl"] = preview["image_url"]
        if not props.get("time") and preview.get("published_at"):
            props["time"] = preview["published_at"][:40]
    return enriched


def _news_image_coverage(messages: list) -> tuple[int, int]:
    news = images = 0
    for message in messages:
        if not isinstance(message, dict):
            continue
        update = message.get("updateComponents")
        if not isinstance(update, dict) or not isinstance(update.get("components"), list):
            continue
        for component in update["components"]:
            if not isinstance(component, dict) or component.get("component") != "NewsItem":
                continue
            news += 1
            props = component.get("props") or {}
            if isinstance(props, dict) and _public_url(props.get("imageUrl")):
                images += 1
    return news, images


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
        的 headline、summary、source、原文 url；render_ui 会按原文 URL 自动补齐
        可核实的配图和发布时间。新闻界面至少需要一张真实报道配图，
        优先选择原文有配图的报道；无法核实则不编造。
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
            需要用户确认或选择时，优先用 ChoiceGroup（单选 mode="single" 点某项即提交；
            多选 mode="multi" 勾选后点 confirmLabel 提交），不要只在正文里列选项让用户手打。
            Button.action 与 ChoiceGroup.action 均已接通 L2 提交：用户点按会成为一次
            结构化提交回传，据此继续；同一修订、同一组件、同一动作只执行一次。

        单次最多 40 条消息、60 个组件；单 surface 最多 200 个组件、深度 20。
        校验失败会返回 errors（标准 VALIDATION_FAILED），请修正后重试一次；
        仍失败就改用文本回答，不要反复重试。
        界面产出后还有一道确定性设计门禁：命中会返回 design_lint（带 suggestion）
        与 warnings——界面照常产出，但请按 suggestion 用同一 surface_id 修正后再发一次。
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

        enriched = _enrich_news_messages(messages)
        news_count, image_count = _news_image_coverage(enriched)
        if news_count and not image_count:
            return json.dumps({
                "ok": False,
                "errors": [{"code": "VALIDATION_FAILED", "path": "/messages",
                            "message": "新闻界面至少需要一张可核实的报道配图；请换有原文配图的报道链接后重试"}],
                "retry_hint": "请检索带原文配图的报道，不要编造图片地址；若仍无法取得配图，改用文本回答。",
            }, ensure_ascii=False)
        result = apply_messages(conversation_id, str(surface_id), enriched, summary=text, title=visible_title)
        if not result.get("ok"):
            return json.dumps(
                {
                    "ok": False,
                    "errors": result.get("errors", []),
                    "retry_hint": "请按 errors 修正后重试一次；若仍失败，改用文本回答。",
                },
                ensure_ascii=False,
            )
        payload: dict[str, Any] = {
            "ok": True,
            "ui_surface": result,
            "note": "界面已生成；请在回复里同时给出一段可独立读懂的文字摘要。",
        }
        # 生成期软门禁：界面照常产出，但把可自纠的问题回灌给模型。
        design_issues = lint_surface(result.get("components") or [])
        blocking = [item for item in design_issues if item["severity"] == "error"]
        warnings = [item for item in design_issues if item["severity"] != "error"]
        if blocking:
            payload["design_lint"] = blocking
            payload["retry_hint"] = (
                "设计门禁（DESIGN_LINT）指出可自纠的问题：界面已产出，请按每条 suggestion "
                "修正后用同一个 surface_id 再发一次 updateComponents。"
            )
        if warnings:
            payload["warnings"] = warnings
        return json.dumps(payload, ensure_ascii=False)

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
