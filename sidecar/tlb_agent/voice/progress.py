"""Public execution state and paced narration, independent of model tool choice."""
from __future__ import annotations

import asyncio
import time

from .speech_lang import detect_speech_language

PROGRESS_INTERVAL_SECONDS = 20

# Labels describe a real execution stage; no arguments, source text or percentages.
STAGES = {
    "select_voice_task_route": ("判断任务分工", "Choosing task routing"),
    "b_delegate": ("向B提交任务", "Handing the task to B"),
    "b_task_status": ("查询B任务进度", "Checking B task status"),
    "list_desktop_apps": ("核对桌面应用", "Checking desktop applications"),
    "context_compression": ("整理会话上下文", "Compressing conversation context"),
    "inspect_screen": ("识别屏幕", "Reading screen"),
    "inspect_camera": ("识别画面", "Reading camera"),
    "read_image": ("识别图片", "Reading image"),
    "load_presentation": ("加载展示规范", "Loading guidance"),
    "load_tool_pack": ("加载任务工具", "Loading tools"),
    "read_voice_tool_context": ("回读本轮资料", "Reviewing earlier evidence"),
    "list_mcp_tools": ("查找 MCP 工具", "Finding MCP tools"),
    "call_mcp_tool": ("调用 MCP 服务", "Calling an MCP service"),
    "speak_text": ("讲解当前步骤", "Explaining"),
    "wait_for_user_response": ("等待你的回应", "Waiting for your reply"),
    "python_repl": ("执行计算", "Running calculation"),
    "calculator": ("核对计算", "Checking calculation"),
    "shell_exec": ("执行命令", "Running command"),
    "shell_exec_global": ("执行命令", "Running command"),
    "read_file": ("读取资料", "Reading file"),
    "fetch_webpage": ("读取网页", "Reading webpage"),
    "web_search": ("检索资料", "Searching"),
    "present_markdown": ("保存完整讲解", "Saving explanation"),
    "show_voice_result": ("打开结果面板", "Opening result"),
    # 模型流的一次瞬时断连正在退避重发（REQ-311）。它不是工具步骤，但必须可见：
    # 静默等三秒和「卡死」在用户侧无法区分。
    "model_retry": ("网络抖动，正在重试", "Retrying after a network glitch"),
}
PRESENTATION_STAGES = {
    "describe": ("读取展示规范", "Reading guidance"),
    "draft": ("生成交互页面", "Creating page"),
    "prepare": ("准备页面资源", "Preparing resources"),
    "status": ("等待页面检查", "Waiting for checks"),
    "validate": ("校验交互页面", "Checking page"),
    "commit": ("保存交互结果", "Saving result"),
    "show": ("打开交互面板", "Opening page"),
    "whiteboard": ("准备可编辑白板", "Preparing whiteboard"),
    "whiteboard_step": ("更新白板并讲解", "Updating and explaining the board"),
    "inspect": ("查看画面状态", "Inspecting scene"),
    "act": ("更新演示画面", "Updating scene"),
    "cancel": ("停止页面任务", "Stopping page task"),
    "link": ("保存网页链接", "Saving link"),
    "open_link": ("打开网页", "Opening webpage"),
}


class VoiceProgress:
    def __init__(self, req, emit):
        self.emit = emit
        # 语言以本轮算好的 req.language 为准（REQ-299）：主动开口没有本轮用户话语，
        # 按消息现猜只会猜成中文，进度播报就会和正式回答说两种语言。
        self.lang = (str(getattr(req, "language", "") or "")
                     or detect_speech_language(req.messages[-1].content))
        self.english = self.lang == "en"
        self.step = 0
        self.state = None
        self.since = time.monotonic()
        self.last_speech = self.since
        self.seen_tool = False

    def spoken(self):
        self.last_speech = time.monotonic()

    def acknowledgement(self, tool: str, action: str = "") -> str:
        """One brief intention, never a completion or permission claim."""
        if self.lang not in {"zh", "en", ""}:
            return ""  # Other languages use the model's task-specific opening.
        if tool == "load_tool_pack":
            return "Okay, I'll check the tools for this task first." if self.english else "好，我先准备这次任务需要的工具。"
        labels = PRESENTATION_STAGES.get(action) if tool == "presentation" else STAGES.get(tool)
        if labels:
            return (f"Okay, I'll start by {labels[1].lower()}." if self.english
                    else f"好，我先{labels[0]}。")
        return "Okay, I'll check the current state first." if self.english else "好，我先核对当前状态，再继续。"

    async def begin(self, tool="", action="", *, status="running", key="", permission=False):
        if tool:
            self.seen_tool = True
        if not self.state or self.state["step_id"] != key:
            self.step += 1
            self.since = time.monotonic()
        labels = (PRESENTATION_STAGES.get(action, ("准备交互页面", "Preparing page")) if tool == "presentation"
                  else STAGES.get(tool, ("整理下一步", "Planning next step") if not tool else ("执行工具步骤", "Running tool")))
        if status == "generating" and tool and not (tool == "presentation" and action in {"", "draft"}):
            labels = ("准备" + labels[0], "Preparing: " + labels[1].lower())
        self.state = {"step_id": key, "step": self.step, "tool": tool, "action": action,
                      "label": (("Checking tool permission" if self.english else "核对工具权限") if permission else labels[int(self.english)]), "status": status}
        await self.publish()

    async def finish(self, *, ok=True, waiting=False):
        if self.state:
            self.state["status"] = "waiting" if waiting else "completed" if ok else "failed"
            if self.state["tool"] == "speak_text":
                self.spoken()
            await self.publish()

    async def publish(self):
        if self.emit and self.state:
            await self.emit({"type": "tool_progress", **self.state,
                             "elapsed_ms": max(0, int((time.monotonic() - self.since) * 1000))})

    async def narrate(self, speech):
        serial = 0
        while True:
            await asyncio.sleep(min(1, PROGRESS_INTERVAL_SECONDS))
            if speech.busy:
                self.spoken()
                continue
            state = self.state
            if (not self.seen_tool or not state or state["tool"] == "wait_for_user_response"
                    or state["status"] not in {"running", "generating", "waiting"}
                    or time.monotonic() - self.last_speech < PROGRESS_INTERVAL_SECONDS):
                continue
            await self.publish()
            label = state["label"]
            if self.english:
                text = f"I'm still working on this step: {label.lower()}. It hasn't finished yet."
            elif state["status"] == "generating" and state["tool"] == "presentation":
                text = "我在生成交互页面代码，还没开始校验。"
            else:
                text = f"还在{label}，这一步尚未完成。"
            serial += 1
            receipt = await speech.speak(text, f"runtime-progress-{serial}", kind="status")
            self.spoken()
            if receipt.get("playback_completed") is not True:
                return  # Do not stack/retry speech whose playback is unknown.
