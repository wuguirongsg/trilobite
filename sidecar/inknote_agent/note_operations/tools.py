from __future__ import annotations

import json
from typing import Literal

from langchain_core.tools import tool

from .models import NoteOperationStartRequest
from .service import note_operation_service


@tool
async def analyze_note(
    path: str,
    instruction: str,
    coverage: Literal["auto", "whole", "targeted"] = "auto",
) -> str:
    """分析笔记并生成可恢复的只读 operation。

    适用于长笔记问答、总结、审阅、查找矛盾和提取信息。工具立即返回 task_id；
    结果由界面中的笔记任务卡呈现，不能在返回 task_id 时声称分析已完成。
    """
    operation = await note_operation_service.start(NoteOperationStartRequest(
        note_id=path, instruction=instruction, kind="analyze", coverage=coverage,
    ))
    return json.dumps({"ok": True, "task_id": operation.id, "status": operation.status}, ensure_ascii=False)


@tool
async def transform_note(
    path: str,
    instruction: str,
    output_mode: Literal["replace", "append"] = "replace",
    coverage: Literal["auto", "whole", "targeted"] = "whole",
) -> str:
    """生成整篇笔记的可恢复修改草稿。

    适用于翻译、全文改写、结构整理、格式统一和全篇修订。执行器会自行选择整篇
    或内部结构块处理；完成后只生成草稿，用户必须在任务卡确认后才会应用到正式笔记。
    """
    operation = await note_operation_service.start(NoteOperationStartRequest(
        note_id=path,
        instruction=instruction,
        kind="transform",
        coverage=coverage,
        output_mode=output_mode,
    ))
    return json.dumps({"ok": True, "task_id": operation.id, "status": operation.status}, ensure_ascii=False)


NOTE_OPERATION_TOOLS = [analyze_note, transform_note]
