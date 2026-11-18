"""An on-demand domain shared by the main Agent and voice Agent."""
import asyncio
import json

from langchain_core.tools import tool
from langchain_core.runnables import RunnableConfig

from tlb_agent.core.app_action_origin import current_call
from tlb_agent.presentations.tools import PresentationRequest, operate, presentation_failure


@tool
async def presentation(action: str, args: dict, config: RunnableConfig) -> str:
    """生成并展示可持久交互结果。先describe获取规范，按draft→prepare→status→validate→commit→show执行。

    库在任务中按需获取，不修改项目依赖。支持动态数学/图形/三维库、状态恢复和外站链接。
    """
    try:
        request = PresentationRequest(action=action, args=args)
        origin = current_call() or {}
        settings = config.get("configurable", {})
        session = str(settings.get("session_id") or settings.get("thread_id") or origin.get("run_id") or "")
        if not session:
            raise ValueError("presentation requires a conversation identity")
        result = await operate(request.action, request.args, owner=f"main:{session}",
                               thread_id=f"main:{session}", turn_id=f"{origin.get('run_id') or session}:assistant")
        if action in {"show", "link", "whiteboard"} and result.get("ok"):
            from tlb_agent.core import host_client
            reference = result["result"]
            opened = await asyncio.to_thread(host_client._post, "/presentations/show",
                {"result_id": reference["result_id"], "revision": reference["revision"]})
            result.update(display_requested=opened.get("opened", False), shown=False)
            # Interactive readiness is independent of the native window opening.
            if reference["kind"] == "presentation" and result["display_requested"]:
                from tlb_agent.presentations.service import get_presentations
                for _ in range(30):
                    if any(value["ready"] and value["display_request_id"] == opened.get("display_request_id")
                           for value in get_presentations().instances.values()):
                        result["shown"] = True
                        break
                    await asyncio.sleep(.25)
        return json.dumps(result, ensure_ascii=False)
    except (ValueError, OSError, KeyError, RuntimeError) as error:
        return json.dumps(presentation_failure(error), ensure_ascii=False)
