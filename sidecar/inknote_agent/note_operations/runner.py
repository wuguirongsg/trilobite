from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable

from langchain_core.messages import HumanMessage, SystemMessage

from inknote_agent.core import host_client
from inknote_agent.core.llm import get_llm

from .models import NoteOperation
from .store import NoteOperationStore

ONE_SHOT_CHARS = 12_000
CHUNK_CHARS = 6_000
Update = Callable[[NoteOperation], Awaitable[None]]


def split_markdown(body: str, limit: int = CHUNK_CHARS) -> list[str]:
    """按标题/空段落优先切分，避免把围栏代码块拆开。"""
    if len(body) <= limit:
        return [body]

    blocks: list[tuple[str, bool]] = []
    current: list[str] = []
    fenced: list[str] = []
    in_fence = False
    for line in body.splitlines(keepends=True):
        is_fence = line.lstrip().startswith("```") or line.lstrip().startswith("~~~")
        if is_fence and not in_fence:
            if current:
                blocks.append(("".join(current), False))
                current = []
            in_fence = True
            fenced = [line]
            continue
        if in_fence:
            fenced.append(line)
            if is_fence:
                blocks.append(("".join(fenced), True))
                fenced = []
                in_fence = False
            continue
        if not in_fence and line.startswith("#") and current:
            blocks.append(("".join(current), False))
            current = [line]
        else:
            current.append(line)
    if fenced:  # 未闭合围栏也必须作为不可拆分块保留
        blocks.append(("".join(fenced), True))
    if current:
        blocks.append(("".join(current), False))

    chunks: list[str] = []
    buffer = ""
    for block, atomic in blocks:
        if buffer and len(buffer) + len(block) > limit:
            chunks.append(buffer)
            buffer = ""
        if len(block) <= limit or atomic:
            buffer += block
            continue
        # 没有合适标题边界时，退化到段落边界；极长单段再按字符切分。
        for paragraph in block.split("\n\n"):
            paragraph = paragraph + "\n\n"
            if buffer and len(buffer) + len(paragraph) > limit:
                chunks.append(buffer)
                buffer = ""
            while len(paragraph) > limit:
                chunks.append(paragraph[:limit])
                paragraph = paragraph[limit:]
            buffer += paragraph
    if buffer:
        chunks.append(buffer)
    return chunks


def _text(content: object) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return "".join(
            item.get("text", "") if isinstance(item, dict) else str(item)
            for item in content
        ).strip()
    return str(content).strip()


async def _call_llm(*, system: str, user: str) -> str:
    llm = get_llm()
    response = await llm.ainvoke([
        SystemMessage(content=system),
        HumanMessage(content=user),
    ])
    text = _text(response.content)
    if not text:
        raise ValueError("模型返回了空结果")
    return text


async def run_operation(operation: NoteOperation, store: NoteOperationStore, update: Update) -> None:
    """执行完整 operation，并在每个可恢复检查点写入 manifest。"""
    try:
        operation.status = "running"
        operation.updated_at = int(time.time() * 1000)
        await update(operation)

        snapshot = await asyncio.to_thread(host_client.get_note_snapshot, operation.note_id)
        if snapshot.get("encrypted") or snapshot.get("locked"):
            raise ValueError("笔记已加密或锁定，暂不能运行长笔记 operation")
        body = str(snapshot.get("body") or "")
        operation.source_revision = str(snapshot.get("revision") or "")
        operation.source_chars = int(snapshot.get("body_chars") or len(body))
        if not operation.source_revision:
            raise ValueError("笔记快照缺少 revision")

        chunks = split_markdown(body)
        operation.strategy = "one_shot" if len(chunks) == 1 else "structured_chunks"
        operation.total_units = len(chunks)
        operation.completed_units = 0
        operation.metadata["chunk_outputs"] = []
        await update(operation)

        if operation.kind == "analyze":
            partials: list[str] = []
            for index, chunk in enumerate(chunks, start=1):
                partials.append(await _call_llm(
                    system=(
                        "你是 InkNote 的长笔记分析器。只基于给定正文回答用户指令；"
                        "如果这是全文的一部分，输出可供最终综合的简洁事实和结论。"
                    ),
                    user=(
                        f"用户指令：{operation.instruction}\n\n"
                        f"正文第 {index}/{len(chunks)} 部分：\n{chunk}"
                    ),
                ))
                operation.completed_units = index
                operation.metadata["chunk_outputs"] = partials
                await update(operation)
            operation.result = partials[0] if len(partials) == 1 else await _call_llm(
                system="你是 InkNote 的长笔记分析器。综合各部分结论，直接回答用户，不要提及分段。",
                user=f"用户指令：{operation.instruction}\n\n各部分结论：\n\n" + "\n\n---\n\n".join(partials),
            )
            operation.status = "completed"
            operation.updated_at = int(time.time() * 1000)
            await update(operation)
            return

        transformed: list[str] = []
        for index, chunk in enumerate(chunks, start=1):
            transformed.append(await _call_llm(
                system=(
                    "你是 InkNote 的 Markdown 编辑器。按用户指令改写给定正文；"
                    "只输出修改后的 Markdown 正文，不要解释，不要使用代码围栏包裹全文。"
                    "保留标题层级、链接 URL、代码围栏、表格结构和未要求改动的内容。"
                ),
                user=(
                    f"用户指令：{operation.instruction}\n\n"
                    f"正文第 {index}/{len(chunks)} 部分：\n{chunk}"
                ),
            ))
            operation.completed_units = index
            operation.metadata["chunk_outputs"] = transformed
            await update(operation)

        transformed_body = "\n".join(part.rstrip() for part in transformed).strip() + "\n"
        if not transformed_body.strip() or len(transformed) != len(chunks):
            raise ValueError("operation 覆盖率校验失败")
        if operation.output_mode == "append":
            draft = body.rstrip() + "\n\n---\n\n" + transformed_body
        else:
            draft = transformed_body
        draft_path = store.save_draft(operation.id, draft)
        operation.draft_path = str(draft_path)
        operation.metadata.pop("chunk_outputs", None)
        operation.status = "ready_to_apply"
        operation.updated_at = int(time.time() * 1000)
        await update(operation)
    except asyncio.CancelledError:
        operation.status = "cancelled"
        operation.updated_at = int(time.time() * 1000)
        await update(operation)
        raise
    except Exception as exc:
        operation.status = "failed"
        operation.error = str(exc)
        operation.updated_at = int(time.time() * 1000)
        await update(operation)
