"""确定性采集管线：URL/文件 → 抓取 → （可选）LLM 摘要 → NoteDraft SSE。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import AsyncIterator

from inknote_agent.core.llm import get_llm
from inknote_agent.core.models import IngestOptions, IngestRequest, LLMSummary, NoteDraft

# 有原文标题时的 prompt
_PROMPT_WITH_TITLE = """\
你是一个专业的笔记整理助手。请将以下内容整理为结构化 Markdown 笔记。

要求：
- 语言：{language}
- 使用原文标题："{title}"，将其原样填入 title 字段
- 结构：核心观点（3-5条）+ 关键概念（若有）+ 延伸思考（留空）
- 提炼一句话摘要（summary 字段）
- 不要照抄原文，用自己的语言整理

原始内容：
{content}

请严格按以下 JSON 格式输出，不要输出任何其他内容：
{{
  "title": "{title}",
  "summary": "...",
  "body_markdown": "..."
}}
"""

# 无原文标题时让 LLM 生成标题
_PROMPT_NO_TITLE = """\
你是一个专业的笔记整理助手。请将以下内容整理为结构化 Markdown 笔记。

要求：
- 语言：{language}
- 请根据内容提炼一个简洁的标题，填入 title 字段
- 结构：核心观点（3-5条）+ 关键概念（若有）+ 延伸思考（留空）
- 提炼一句话摘要（summary 字段）
- 不要照抄原文，用自己的语言整理

原始内容：
{content}

请严格按以下 JSON 格式输出，不要输出任何其他内容：
{{
  "title": "...",
  "summary": "...",
  "body_markdown": "..."
}}
"""


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def _step(step: str, status: str) -> str:
    return _sse({"type": "step", "step": step, "status": status})


def _append_source_link(body_markdown: str, source: str) -> str:
    return body_markdown + f"\n\n---\n\n原文：[{source}]({source})"


def _fetch_raw(source_type: str, source: str, opts: IngestOptions) -> tuple[str, str]:
    """返回 (title, text)。同步，在线程池里调用。"""
    if source_type == "url":
        from inknote_agent.tools.crawler import _fetch_with_stealth, _fetch_with_scrapling
        title, text = _fetch_with_stealth(source) if opts.use_playwright else _fetch_with_scrapling(source)
    else:
        suffix = Path(source).suffix.lower()
        dispatch = {
            ".pdf": "read_pdf",
            ".docx": "read_word",
            ".doc": "read_word",
            ".xlsx": "read_excel",
            ".xls": "read_excel",
            ".pptx": "read_pptx",
            ".ppt": "read_pptx",
        }
        tool_name = dispatch.get(suffix, "read_text")
        from inknote_agent import tools as t
        tool_fn = getattr(t, tool_name)
        text = tool_fn.func(source)
        title = Path(source).stem
    return title, text


async def run_ingest(req: IngestRequest) -> AsyncIterator[str]:
    """Yield SSE 字符串序列，最终事件包含 NoteDraft。"""
    lang = "中文" if req.options.language == "zh" else "English"

    # ── 步骤 1：抓取 ──────────────────────────────────────
    yield _step("fetch", "start")
    try:
        import asyncio
        title, raw_text = await asyncio.get_event_loop().run_in_executor(
            None, _fetch_raw, req.source_type, req.source, req.options
        )
    except Exception as e:
        yield _sse({"type": "error", "message": f"抓取失败：{e}"})
        return
    yield _step("fetch", "done")

    # ── 步骤 2：LLM 摘要 or 保留原文 ─────────────────────
    yield _step("summarize", "start")

    if req.options.mode == "preserve":
        # 保留原文：跳过 LLM，直接组装
        final_title = title or req.source.split("//")[-1].split("/")[0]
        body_markdown = _append_source_link(raw_text, req.source)
        draft = NoteDraft(
            title=final_title,
            summary="",
            body=body_markdown,
            body_markdown=body_markdown,
            source=req.source,
        )
        yield _step("summarize", "done")
        yield _step("assemble", "start")
        yield _step("assemble", "done")
        yield _sse({"type": "done", "draft": draft.model_dump()})
        return

    # summarize 模式：调用 LLM
    prompt_tpl = _PROMPT_WITH_TITLE if title else _PROMPT_NO_TITLE
    prompt = prompt_tpl.format(
        language=lang,
        title=title,
        content=raw_text[:12000],
    )
    llm = get_llm()
    collected = []
    try:
        async for chunk in llm.astream(prompt):
            token = chunk.content if hasattr(chunk, "content") else str(chunk)
            if token:
                collected.append(token)
                yield _sse({"type": "token", "content": token})
    except Exception as e:
        yield _sse({"type": "error", "message": f"LLM 调用失败：{e}"})
        return
    yield _step("summarize", "done")

    # ── 步骤 3：解析 JSON + 组装 NoteDraft ───────────────
    yield _step("assemble", "start")
    full_text = "".join(collected)
    try:
        m = re.search(r"\{.*\}", full_text, re.DOTALL)
        summary_data = LLMSummary.model_validate_json(m.group() if m else full_text)
    except Exception as e:
        yield _sse({"type": "error", "message": f"JSON 解析失败：{e}\n原始输出：{full_text[:200]}"})
        return

    final_title = summary_data.title or title or req.source.split("//")[-1].split("/")[0]
    body_markdown = _append_source_link(summary_data.body_markdown, req.source)

    draft = NoteDraft(
        title=final_title,
        summary=summary_data.summary,
        body=body_markdown,
        body_markdown=body_markdown,
        source=req.source,
    )
    yield _step("assemble", "done")
    yield _sse({"type": "done", "draft": draft.model_dump()})
