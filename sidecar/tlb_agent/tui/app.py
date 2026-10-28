"""Trilobite TUI 主界面（textual）。

信息架构与 GUI 对话一致，只是换了渲染层：

- 消息流：用户消息左标记 + 助手正文用 ``Markdown`` 增量渲染（``Markdown.get_stream()``，
  不逐 token 重建 widget）；
- 工具卡：``tool_start`` 立刻出一张折叠卡，``tool_end`` 回填输出（截断）与耗时；
- 审批：``auth_required`` 弹模态，**默认焦点在「拒绝」**，应答走 ``/auth/{id}/decision``；
- A2UI：``render_ui`` 的输出降级为带结构的文本，不静默丢弃；
- 状态行：实例地址 / 会话 / run / 状态。

TUI 不重建 agent：所有思考、工具、授权都在 sidecar 里发生，这里只是协议客户端。
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Collapsible, Footer, Input, Markdown, Static

from . import __version__
from .client import ServerError, TuiClient, tool_output_text
from .instance import Instance
from .render import clip, extract_surface, surface_text, tool_params_text
from .sessions import Session, SessionError, SessionStore

HISTORY_TAIL = 12

# 一轮 run 的终态（中文是界面用语，落盘用英文短名，见 ``_RUN_STATE_NAMES``）。
_TERMINAL_STATES = ("完成", "已取消", "失败", "中断")
_RUN_STATE_NAMES = {"完成": "completed", "已取消": "cancelled", "失败": "failed", "中断": "interrupted"}

CSS = """
Screen {
    layout: vertical;
}

#transcript {
    height: 1fr;
    padding: 1 2 0 2;
    scrollbar-size-vertical: 1;
}

#status {
    height: 1;
    padding: 0 2;
    background: $boost;
    color: $text-muted;
}

#prompt {
    dock: bottom;
}

.user-msg {
    margin: 1 0 0 0;
    padding: 0 1;
    border-left: thick $primary;
}

.sys-msg {
    margin: 0;
    padding: 0 1;
    color: $text-muted;
}

.err-msg {
    margin: 0;
    padding: 0 1;
    color: $error;
}

.ok-msg {
    margin: 0;
    padding: 0 1;
    color: $success;
}

.surface-msg {
    margin: 0 0 1 0;
    padding: 0 1;
    border: round $secondary;
    color: $text;
}

.tool-card {
    margin: 0 0 1 0;
    border: round $secondary 40%;
}

.tool-body {
    padding: 0 1;
}

ApprovalScreen {
    align: center middle;
}

#approval-box {
    width: 84%;
    max-width: 110;
    height: auto;
    border: round $warning;
    background: $panel;
    padding: 1 2;
}

.approval-title {
    text-style: bold;
    color: $warning;
    margin-bottom: 1;
}

.approval-detail {
    color: $text;
}

#approval-scroll {
    height: auto;
    max-height: 16;
    margin-bottom: 1;
}

.approval-hint {
    color: $text-muted;
    margin-bottom: 1;
}

#approval-actions {
    height: auto;
    align-horizontal: right;
}

#approval-actions Button {
    margin-left: 2;
}
"""


def _text(content: str) -> Text:
    """纯文本（不解析 markup）：用户输入与工具输出里出现方括号不该被吃掉。"""
    return Text(content)


class ToolCard(Collapsible):
    """一次工具调用：标题显示状态与耗时，展开看参数/输出。"""

    def __init__(self, name: str, params: Any) -> None:
        body = Static(_text("（执行中…）"), classes="tool-body")
        super().__init__(body, title=f"⚙ {name}", collapsed=True, classes="tool-card")
        self._body = body
        self.tool_name = name
        self._started = time.time()
        self._detail = tool_params_text(params)
        # 配对状态放在组件自身上：卡片被卸载后不会再被误当成"待回填"。
        self.completed = False

    @property
    def summary(self) -> str:
        return self._detail

    def finish(self, body_text: str, *, failed: bool = False) -> None:
        self.completed = True
        elapsed = time.time() - self._started
        mark = "✗" if failed else "✓"
        detail = f" · {self._detail}" if self._detail else ""
        self.title = f"{mark} {self.tool_name}{detail} · {elapsed:.1f}s"
        self._body.update(_text(body_text or "（无输出）"))
        if failed:
            self.add_class("failed")


class ApprovalScreen(ModalScreen[bool]):
    """工具授权弹层；默认焦点在「拒绝」，回车不会意外放行。"""

    BINDINGS = [
        Binding("escape", "deny", "拒绝"),
        Binding("y", "allow", "允许"),
    ]

    def __init__(self, request_id: str, name: str, detail: str) -> None:
        super().__init__()
        self.request_id = request_id
        self.tool_name = name
        self.detail = detail

    def compose(self) -> ComposeResult:
        with Vertical(id="approval-box"):
            yield Static(_text(f"需要授权：{self.tool_name}"), classes="approval-title")
            # 不截断：弹层遮住了正文，这里就是唯一能核对"到底要执行什么"的地方。
            with VerticalScroll(id="approval-scroll"):
                yield Static(_text(self.detail or "（无详情）"), classes="approval-detail")
            yield Static(_text("请在此核对完整内容（↑↓ 滚动）；Esc 拒绝 · y 允许"), classes="approval-hint")
            with Horizontal(id="approval-actions"):
                yield Button("拒绝 (Esc)", id="deny", variant="error")
                yield Button("允许 (y)", id="allow", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#deny", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "allow")

    def action_deny(self) -> None:
        self.dismiss(False)

    def action_allow(self) -> None:
        self.dismiss(True)


class TrilobiteTui(App[None]):
    """终端里的主智能体。"""

    CSS = CSS
    TITLE = "Trilobite TUI"
    SUB_TITLE = "主智能体 · 终端模式"

    BINDINGS = [
        Binding("ctrl+c", "interrupt", "取消 / 退出", priority=True, show=True),
        Binding("ctrl+d", "quit_app", "退出", show=True),
        Binding("f1", "help", "命令", show=True),
    ]

    def __init__(
        self,
        instance: Instance,
        *,
        client: TuiClient | None = None,
        store: SessionStore | None = None,
        session: Session | None = None,
    ) -> None:
        super().__init__()
        self.instance = instance
        self.client = client or TuiClient(instance.base_url)
        self.store = store or SessionStore()
        self.session = session or self.store.create()
        self.auto_connect = client is None
        self._stream: Any = None
        self._assistant_parts: list[str] = []
        self._thought_parts: list[str] = []
        self._run_id = ""
        self._run_task: asyncio.Task | None = None
        self._run_session_id = ""
        self._write_count = 0
        self._state = "空闲"
        self._model = ""
        self._context_percent: float | None = None
        self._context_tokens: int | None = None

    # ── 布局 ────────────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        yield VerticalScroll(id="transcript")
        yield Static(id="status")
        yield Input(placeholder="给主智能体发消息…（Enter 发送，/help 看命令）", id="prompt")
        yield Footer()

    async def on_mount(self) -> None:
        transcript = self._transcript()
        title = self.session.title or "新会话"
        await transcript.mount(
            Static(
                _text(
                    f"Trilobite TUI {__version__} · {self.instance.describe()}\n"
                    f"会话 {self.session.id}（{title}）· 输入 /help 查看命令"
                ),
                classes="sys-msg",
            )
        )
        if self.session.messages:
            await self._replay_history()
        self._refresh_status()
        self.query_one("#prompt", Input).focus()
        if self.auto_connect:
            asyncio.create_task(self._check_health())

    def _transcript(self) -> VerticalScroll:
        return self.query_one("#transcript", VerticalScroll)

    def _scroll_end(self) -> None:
        try:
            self._transcript().scroll_end(animate=False)
        except Exception:  # noqa: BLE001 - 滚动失败不该阻断一轮对话
            pass

    async def _check_health(self) -> None:
        try:
            health = await self.client.health()
        except ServerError as exc:
            await self._system_line(f"连不上 sidecar：{exc}。请确认 Trilobite 仍在运行。", error=True)
            return
        state = str(health.get("status") or "未知")
        if state != "ok":
            await self._system_line(f"sidecar /health 返回 {health}", error=True)

    # ── 会话显示 ────────────────────────────────────────────────────────────

    async def _replay_history(self) -> None:
        tail = self.session.messages[-HISTORY_TAIL:]
        if len(self.session.messages) > len(tail):
            await self._system_line(f"…（仅显示最近 {len(tail)} 条，共 {len(self.session.messages)} 条）")
        for item in tail:
            role = item.get("role")
            content = str(item.get("content") or "")
            if not content:
                continue
            if role == "user":
                await self._mount_user(content)
            else:
                await self._transcript().mount(Markdown(content, classes="assistant-msg"))

    async def _mount_user(self, content: str) -> None:
        await self._transcript().mount(Static(_text(f"› {content}"), classes="user-msg", markup=False))
        self._scroll_end()

    async def _system_line(self, content: str, *, error: bool = False, ok: bool = False) -> None:
        css = "err-msg" if error else ("ok-msg" if ok else "sys-msg")
        await self._transcript().mount(Static(_text(content), classes=css))
        self._scroll_end()

    def _refresh_status(self) -> None:
        run = f"run {self._run_id[:8]}" if self._run_id else "无 run"
        extras: list[str] = []
        if self._model:
            extras.append(self._model)
        if self._context_percent is not None:
            extras.append(f"上下文 {self._context_percent:.0f}%")
        elif self._context_tokens is not None:
            extras.append(f"上下文 {self._context_tokens} tok")
        extras.append(self._state)
        self.query_one("#status", Static).update(
            _text(
                f"{self.instance.base_url} · 会话 {self.session.id[:8]} · {run} · "
                f"回合 {len(self.session.messages)} · " + " · ".join(extras)
            )
        )

    # ── 输入与命令 ──────────────────────────────────────────────────────────

    def on_input_submitted(self, event: Input.Submitted) -> None:
        value = event.value or ""
        event.input.value = ""
        text = value.strip()
        if not text:
            return
        if text.startswith("/"):
            self._run_command(text)
            return
        self._run_task = asyncio.create_task(self._turn(text))

    def _run_command(self, raw: str) -> None:
        parts = raw[1:].split()
        command = parts[0].lower() if parts else ""
        argument = " ".join(parts[1:]).strip()
        handlers = {
            "help": lambda: self.action_help(),
            "quit": lambda: self.exit(),
            "exit": lambda: self.exit(),
            "q": lambda: self.exit(),
            "new": lambda: self._switch_session(self.store.create()),
            "sessions": lambda: asyncio.create_task(self._cmd_sessions()),
            "resume": lambda: asyncio.create_task(self._cmd_resume(argument)),
            "cancel": lambda: self._cancel_active() and None,
            "status": lambda: self._print_status(),
            "skills": lambda: asyncio.create_task(self._cmd_skills()),
            "memory": lambda: asyncio.create_task(self._cmd_memory()),
            "plans": lambda: asyncio.create_task(self._cmd_plans()),
        }
        handler = handlers.get(command)
        if handler is None:
            self.notify(f"未知命令 /{command}，按 F1 看全部命令", severity="warning")
            return
        handler()

    def _print_help(self) -> None:
        help_text = (
            "/help            显示本帮助\n"
            "/new             新建会话\n"
            "/sessions        列出本机 TUI 会话\n"
            "/resume <id>     载入会话（省略 id 取最近一个）\n"
            "/status          当前实例/会话/run 状态\n"
            "/cancel          取消进行中的回合（等同 Ctrl-C）\n"
            "/skills          列出可用技能\n"
            "/memory          列出用户长期记忆条数\n"
            "/plans           列出计划\n"
            "/quit            退出（Ctrl-D 同）\n"
            "其余输入直接发给主智能体；页面里的提交型界面请用文字答复。"
        )
        asyncio.create_task(self._system_line(help_text))

    def action_help(self) -> None:
        self._print_help()

    def _print_status(self) -> None:
        lines = [
            f"实例：{self.instance.describe()}",
            f"数据根：{self.instance.data_root}",
            f"会话：{self.session.id}（{self.session.title or '未命名'}，{len(self.session.messages)} 条）",
            f"会话文件：{self.store.path_for(self.session.id)}",
            f"run：{self._run_id or '无'} · 状态：{self._state}",
        ]
        asyncio.create_task(self._system_line("\n".join(lines)))

    def _switch_session(self, session: Session) -> None:
        self.session = session
        transcript = self._transcript()
        self.clear_widgets()
        transcript.mount(Static(_text(f"已切到会话 {session.id}"), classes="sys-msg"))
        self._refresh_status()
        self._run_task = asyncio.create_task(self._replay_history())

    def clear_widgets(self) -> None:
        for child in list(self._transcript().children):
            child.remove()

    async def _cmd_sessions(self) -> None:
        metas = self.store.list()
        if not metas:
            await self._system_line("还没有 TUI 会话。")
            return
        lines = []
        for meta in metas[:20]:
            stamp = time.strftime("%m-%d %H:%M", time.localtime(meta.updated_at or meta.created_at))
            lines.append(f"{meta.id}  {stamp}  {meta.message_count:>3} 条  {meta.title or '（未命名）'}")
        await self._system_line("TUI 会话：\n" + "\n".join(lines))

    async def _cmd_resume(self, argument: str) -> None:
        try:
            session = self.store.load(argument) if argument else self.store.latest()
        except SessionError as exc:
            await self._system_line(str(exc), error=True)
            return
        if session is None:
            await self._system_line("没有可载入的会话。", error=True)
            return
        self._switch_session(session)

    async def _cmd_skills(self) -> None:
        try:
            skills = await self.client.list_skills()
        except ServerError as exc:
            await self._system_line(f"取技能列表失败：{exc}", error=True)
            return
        items = skills if isinstance(skills, list) else skills.get("skills") or []
        if not items:
            await self._system_line("没有可用技能。")
            return
        lines = []
        for item in items[:30]:
            name = item.get("name") or item.get("id") if isinstance(item, dict) else str(item)
            enabled = item.get("enabled") if isinstance(item, dict) else None
            flag = "" if enabled is None else ("✓" if enabled else "✗")
            lines.append(f"{flag} {name}")
        await self._system_line(f"技能（{len(items)}）：\n" + "\n".join(lines))

    async def _cmd_memory(self) -> None:
        try:
            payload = await self.client.user_memory()
        except ServerError as exc:
            await self._system_line(f"取记忆失败：{exc}（vault 路径未配置时服务端会 400）", error=True)
            return
        items = payload.get("items") if isinstance(payload, dict) else []
        items = items or []
        lines = []
        for item in items[:20]:
            if isinstance(item, dict):
                lines.append(f"· {item.get('content') or item.get('text') or item}")
            else:
                lines.append(f"· {item}")
        await self._system_line(f"用户记忆 {len(items)} 条：\n" + "\n".join(lines) if lines else "用户记忆为空。")

    async def _cmd_plans(self) -> None:
        try:
            plans = await self.client.list_plans()
        except ServerError as exc:
            await self._system_line(f"取计划失败：{exc}", error=True)
            return
        items = plans if isinstance(plans, list) else []
        if not items:
            await self._system_line("没有计划。")
            return
        lines = []
        for plan in items[:20]:
            if isinstance(plan, dict):
                lines.append(f"{plan.get('plan_id') or plan.get('id')}  {plan.get('status') or ''}  {plan.get('title') or ''}")
        await self._system_line(f"计划 {len(items)} 个：\n" + "\n".join(lines))

    # ── 取消 / 退出 ─────────────────────────────────────────────────────────

    def _cancel_active(self) -> bool:
        if not self._run_id or self._run_task is None or self._run_task.done():
            return False
        run_id = self._run_id
        self._state = "取消中"
        self._refresh_status()

        async def _cancel() -> None:
            try:
                await self.client.cancel(run_id)
            except ServerError as exc:
                await self._system_line(f"取消失败：{exc}", error=True)

        asyncio.create_task(_cancel())
        return True

    def action_interrupt(self) -> None:
        if self._cancel_active():
            return
        self.exit()

    def action_quit_app(self) -> None:
        if self._cancel_active():
            self.notify("已请求取消；再按 Ctrl-D 退出", severity="warning")
            return
        self.exit()

    # ── 一轮对话 ────────────────────────────────────────────────────────────

    async def _turn(self, text: str) -> None:
        await self._mount_user(text)
        self.session.append_user(text)
        self._run_session_id = self.session.id
        self._assistant_parts = []
        self._thought_parts = []
        self._state = "提交中"
        self._refresh_status()
        turn_id = uuid.uuid4().hex
        try:
            result = await self.client.start_run(
                self.session.chat_messages(),
                conversation_id=self.session.id,
                turn_id=turn_id,
            )
        except ServerError as exc:
            if exc.status == 409:
                await self._system_line(
                    "该会话已有进行中的回合（GUI 里可能正在跑）；等它结束，或 /new 新建会话。",
                    error=True,
                )
            else:
                await self._system_line(f"提交失败：{exc} {exc.detail}".strip(), error=True)
            self._state = "空闲"
            self._refresh_status()
            return

        run = result.get("run") or {}
        run_id = str(run.get("run_id") or "")
        if not run_id:
            await self._system_line(f"服务端未返回 run：{json.dumps(result)[:300]}", error=True)
            self._state = "空闲"
            self._refresh_status()
            return

        self._run_id = run_id
        self._state = str(result.get("status") or "运行中")
        self._refresh_status()
        await self._consume(run_id)

    async def _consume(self, run_id: str) -> None:
        final_state = "空闲"
        try:
            async for event in self.client.events(run_id):
                event_type = str(event.get("type") or "")
                if event_type == "token":
                    chunk = str(event.get("content") or "")
                    if chunk:
                        self._assistant_parts.append(chunk)
                        await self._write_token(chunk)
                elif event_type == "thought":
                    content = str(event.get("content") or "").strip()
                    if content:
                        self._thought_parts.append(content)
                elif event_type == "tool_start":
                    await self._close_stream()
                    await self._mount_tool_start(event)
                    self._state = f"工具 {event.get('name') or ''}"
                    self._refresh_status()
                elif event_type == "tool_end":
                    await self._finish_tool(event)
                elif event_type == "auth_required":
                    await self._handle_auth(event)
                elif event_type == "approval_decision":
                    await self._show_approval_decision(event)
                elif event_type == "inference_config":
                    model = str(event.get("model") or "")
                    provider = str(event.get("provider") or "")
                    if model:
                        self._model = f"{provider}/{model}" if provider else model
                        self._refresh_status()
                elif event_type == "context_usage":
                    current = event.get("current") or {}
                    percent = current.get("percent") if isinstance(current, dict) else None
                    if isinstance(percent, (int, float)):
                        self._context_percent = float(percent)
                    total = current.get("input_tokens") if isinstance(current, dict) else None
                    if isinstance(total, int):
                        self._context_tokens = total
                    self._refresh_status()
                elif event_type == "project_selection_required":
                    await self._close_stream()
                    await self._show_project_picker(event)
                elif event_type == "reflection":
                    message = str(event.get("content") or "").strip()
                    if message:
                        await self._system_line(f"自检：{message}")
                elif event_type == "queued":
                    self._state = f"排队中（第 {event.get('position')} 位）"
                    self._refresh_status()
                elif event_type == "running":
                    self._state = "运行中"
                    self._refresh_status()
                elif event_type == "error":
                    await self._close_stream()
                    message = str(event.get("message") or event.get("code") or "未知错误")
                    await self._system_line(f"运行失败：{message}", error=True)
                    final_state = "失败"
                elif event_type == "cancelled":
                    await self._close_stream()
                    await self._system_line("已取消。")
                    final_state = "已取消"
                elif event_type == "done":
                    final_state = "完成"
        except ServerError as exc:
            await self._system_line(
                f"事件流中断：{exc}。可用 GUI 或 /status 看这次 run 的最终状态。", error=True
            )
            final_state = "中断"
        finally:
            await self._close_stream()
            await self._flush_assistant()

        self._state = "空闲" if final_state in _TERMINAL_STATES else final_state
        await self._record_run_state(final_state)
        self._run_id = ""
        self._refresh_status()

    async def _record_run_state(self, final_state: str) -> None:
        """把本次 run 的结局写进会话文件：重开后仍能看出上次是取消还是跑完。

        取消路径必须留痕，否则「Ctrl-C 到底取消了没有」只能靠服务端日志回忆。
        """
        status = _RUN_STATE_NAMES.get(final_state)
        if not status or self.session.run_status == status:
            return
        if self._run_session_id and self.session.id != self._run_session_id:
            # 回合跑着的时候用户 /new 或 /resume 切走了：这条结局属于旧会话，
            # 写到当前会话头上会让人以为新会话刚跑完一轮。
            return
        self.session.run_status = status
        try:
            self.store.save(self.session)
        except SessionError as exc:
            await self._system_line(f"会话保存失败：{exc}", error=True)

    async def _flush_assistant(self) -> None:
        text = "".join(self._assistant_parts).strip()
        if text:
            self.session.append_assistant(text)
            if not self.session.title:
                self.session.title = (self.session.last_user_text() or "").strip().replace("\n", " ")[:40]
            try:
                self.store.save(self.session)
            except SessionError as exc:
                await self._system_line(f"会话保存失败：{exc}", error=True)
        if self._thought_parts:
            body = Static(_text(clip("\n".join(self._thought_parts), 3000)), classes="tool-body")
            await self._transcript().mount(
                Collapsible(body, title=f"思考过程 {len(self._thought_parts)} 段", collapsed=True, classes="tool-card")
            )
            self._scroll_end()
        self._thought_parts = []

    # ── 流式正文 ────────────────────────────────────────────────────────────

    async def _ensure_stream(self) -> Any:
        if self._stream is not None:
            return self._stream
        markdown = Markdown("", classes="assistant-msg")
        await self._transcript().mount(markdown)
        self._scroll_end()
        self._stream = Markdown.get_stream(markdown)
        return self._stream

    async def _write_token(self, chunk: str) -> None:
        stream = await self._ensure_stream()
        try:
            await stream.write(chunk)
        except Exception as exc:  # noqa: BLE001 - 渲染失败不该中断对话
            self.log.warning(f"markdown 写入失败：{exc}")
        self._write_count += 1
        if self._write_count % 8 == 0:
            self._scroll_end()

    async def _close_stream(self) -> None:
        stream, self._stream = self._stream, None
        if stream is None:
            return
        try:
            await stream.stop()
        except Exception:  # noqa: BLE001
            pass
        self._scroll_end()

    # ── 工具卡 ──────────────────────────────────────────────────────────────

    async def _mount_tool_start(self, event: dict[str, Any]) -> None:
        name = str(event.get("name") or "tool")
        card = ToolCard(name, event.get("input"))
        await self._transcript().mount(card)
        self._scroll_end()

    def _take_tool_card(self, name: str) -> ToolCard | None:
        """挑一张未完结的卡片配对：同名优先（后进先出），否则兜底最后一张。

        直接查组件树，不另存一份 Python 列表：``/new`` / ``/resume`` 会 ``clear_widgets()``
        卸载旧会话的工具卡，列表里留下的就是指向已卸载组件的残留引用，后续 ``tool_end``
        会写到孤儿组件上（界面上看起来"工具输出消失了"）。
        """
        cards = [card for card in self.query(ToolCard) if not card.completed]
        for card in reversed(cards):
            if card.tool_name == name:
                return card
        return cards[-1] if cards else None

    async def _finish_tool(self, event: dict[str, Any]) -> None:
        name = str(event.get("name") or "tool")
        card = self._take_tool_card(name)

        text = tool_output_text(event.get("output"))
        failed = _looks_failed(text)
        if card is None:
            card = ToolCard(name, {})
            await self._transcript().mount(card)
        card.finish(clip(text), failed=failed)
        self._scroll_end()

        surface = extract_surface(event.get("output"))
        if surface is not None:
            rendered = surface_text(surface)
            if rendered:
                await self._transcript().mount(Static(_text(rendered), classes="surface-msg"))
                self._scroll_end()

    # ── 审批 ────────────────────────────────────────────────────────────────

    async def _handle_auth(self, event: dict[str, Any]) -> None:
        request_id = str(event.get("request_id") or "")
        name = str(event.get("name") or "工具")
        detail = str(event.get("detail") or "")
        self._state = f"等待授权 {name}"
        self._refresh_status()
        approved = await self._ask_approval(request_id, name, detail)
        try:
            await self.client.decide_auth(request_id, approved)
        except ServerError as exc:
            await self._system_line(f"审批应答失败：{exc} {exc.detail}".strip(), error=True)
            return
        await self._system_line(
            f"{'已允许' if approved else '已拒绝'}：{name}", ok=approved, error=not approved
        )
        self._state = "运行中"
        self._refresh_status()

    async def _ask_approval(self, request_id: str, name: str, detail: str) -> bool:
        loop = asyncio.get_running_loop()
        future: asyncio.Future[bool] = loop.create_future()

        def _done(result: bool | None) -> None:
            if not future.done():
                future.set_result(bool(result))

        self.push_screen(ApprovalScreen(request_id, name, detail), _done)
        return await future

    async def _show_approval_decision(self, event: dict[str, Any]) -> None:
        """非 ask_user 档位的判定也要可见：用户需要知道是谁放行了这一行。"""
        name = str(event.get("name") or "工具")
        decision = str(event.get("decision") or "")
        reason = str(event.get("reason") or "")
        source = str(event.get("source") or "")
        mode = str(event.get("mode") or "")
        marks = {"allow": "✓ 放行", "deny": "✗ 拒绝"}
        head = marks.get(decision, decision or "未知结论")
        detail = "；".join(
            item
            for item in (reason, f"来源 {source}" if source else "", f"档位 {mode}" if mode else "")
            if item
        )
        await self._system_line(f"审批 {head}：{name}" + (f"（{detail}）" if detail else ""))

    async def _show_project_picker(self, event: dict[str, Any]) -> None:
        """未绑定项目时服务端会列出可选项目：终端必须把它渲染出来，否则用户无从选择。"""
        projects = event.get("projects") or []
        reason = str(event.get("reason") or "").strip()
        lines = [reason] if reason else []
        for index, project in enumerate(projects[:12], start=1):
            if isinstance(project, dict):
                title = project.get("title") or project.get("name") or project.get("id") or "（未命名）"
                goal = str(project.get("goal") or project.get("stage") or "").strip()[:60]
                pid = project.get("project_id") or project.get("id") or ""
                lines.append(f"{index}) {title}" + (f" — {goal}" if goal else "") + f"（{pid}）")
            else:
                lines.append(f"{index}) {project}")
        lines.append(
            "本终端会话没有项目绑定，绑定入口目前只在 GUI 里；"
            "要在这里读写某个项目的文件，请先在 GUI 把对话绑定到该项目，再回到 TUI。"
        )
        await self._system_line("\n".join(lines))

    # ── 退出清理 ────────────────────────────────────────────────────────────

    async def on_unmount(self) -> None:
        try:
            await self._close_stream()
        finally:
            try:
                await self.client.aclose()
            except Exception:  # noqa: BLE001
                pass


def _looks_failed(output: str) -> bool:
    head = (output or "").lstrip()[:200]
    return head.startswith("工具执行错误") or head.startswith("执行错误") or '"ok": false' in head
