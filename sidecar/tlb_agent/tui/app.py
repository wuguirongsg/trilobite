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
import os
import re
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Any

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual import events
from textual.markup import MarkupError
from textual.screen import ModalScreen
from textual.widgets import Button, Collapsible, Input, Markdown, Static

from . import __version__
from .client import ServerError, TuiClient, tool_output_text
from .commands import COMMANDS, Command, candidates, help_text, lookup
from .instance import Instance
from .render import (
    clip,
    extract_surface,
    host_only_hint,
    is_path_refusal,
    path_boundary_hint,
    surface_text,
    tool_params_text,
)
from .workspace import WorkspaceBinding, workspace_binding
from .sessions import Session, SessionError, SessionStore
from .settings import TuiSettings, load_settings, save_settings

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

/* 正文流：所有消息都挂在这里，输入行排在它后面，随流一起滚动。 */
#stream {
    height: auto;
}

/* 弹性占位：正文不满一屏时把输入行顶到状态栏正上方（下方不留大片空白）；
   正文超出一屏时 fr 解析为 0（滚动容器按视口高度分配剩余空间），
   输入行就紧跟正文末尾随流上滚。 */
#stream-filler {
    height: 1fr;
    min-height: 0;
}

#composer {
    height: auto;
    margin: 1 0 0 0;
}

/* run 进行中才显示的灰字提示（display: none → 可见时是一行）。 */
#run-hint {
    height: 1;
    padding: 0 2;
    color: $text-muted;
    display: none;
}

/* Claude Code 式输入行：单行、无框、无底色，前缀与输入同一行。 */
#prompt-row {
    height: 1;
    padding: 0 2;
    background: transparent;
}

#prompt-prefix {
    width: 2;
    height: 1;
    color: $text-muted;
}

#prompt {
    height: 1;
    width: 1fr;
    padding: 0;
    border: none;
    background: transparent;
    color: $text;
}

#prompt:focus {
    border: none;
    background: transparent;
}

#prompt .input--placeholder {
    color: $text-disabled;
}

/* 命令候选：贴在输入行上方列出。不 dock、不加边框、不加底色方框——
   输入行本身仍是「单行内联、随流滚动」的形态（见 #composer 注释）。 */
#cmd-menu {
    height: auto;
    max-height: 8;
    padding: 0 2;
    display: none;
}

#status {
    height: 1;
    padding: 0 2;
    background: $boost;
    color: $text-muted;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

.user-msg {
    margin: 1 0 0 0;
    padding: 0 1;
    border-left: thick $primary;
}

.assistant-msg {
    margin: 0 0 1 0;
}

.sys-msg {
    margin: 0;
    padding: 0 2;
    color: $text-muted;
}

.err-msg {
    margin: 0;
    padding: 0 2;
    color: $error;
}

.ok-msg {
    margin: 0;
    padding: 0 2;
    color: $success;
}

.surface-msg {
    margin: 0 0 1 0;
    padding: 0 1;
    border-left: solid $secondary 40%;
    color: $text;
}

/* 工具卡不再用四边框：左侧一条细竖线 + 单行标题，展开才看正文。
   margin 必须为 0：相邻工具卡之间留空行会让一串调用看起来像互不相干的事件
   （GUI 里工具卡是紧挨着的一列）。padding-bottom 也要显式归零——textual 的
   Collapsible 默认带 padding-bottom: 1，折叠状态下同样会撑出一行空白。 */
.tool-card {
    margin: 0;
    border-top: none;
    border-left: solid $secondary 40%;
    padding: 0 0 0 1;
}

.tool-card.failed {
    border-left: solid $error 60%;
}

.tool-body {
    padding: 0 1;
    color: $text-muted;
}

.tool-params {
    padding: 0 1;
    color: $text-muted;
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


_DIFF_ADDED = re.compile(r'"added":\s*(\d+)')
_DIFF_REMOVED = re.compile(r'"removed":\s*(\d+)')


def diff_counts(output: str) -> tuple[int, int] | None:
    """从工具输出里取 ``+N/-M``：diff 类工具会带 ``added``/``removed`` 字段。"""
    if not output:
        return None
    added = _DIFF_ADDED.search(output)
    removed = _DIFF_REMOVED.search(output)
    if added is None or removed is None:
        return None
    return int(added.group(1)), int(removed.group(1))


def display_width(text: str) -> int:
    """终端列宽（CJK 记 2 列）：截断必须按列算，否则中文状态栏会溢出折行。"""
    width = 0
    for char in text:
        width += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
    return width


def status_segments(
    *,
    state: str,
    run_id: str,
    port: int,
    model: str,
    context: str,
) -> list[str]:
    """状态栏字段，**按重要度从高到低排列**：窄屏先丢末尾的模型名，再丢上下文，
    状态 / run / 端口永远不丢。"""
    segments = [state, f"run {run_id[:8]}" if run_id else "无 run", f"端口 {port}"]
    if context:
        segments.append(context)
    if model:
        segments.append(model)
    return segments


def fit_status(segments: list[str], width: int) -> str:
    """按列宽裁剪：超宽就从头到尾保留，丢掉后面的次要字段。"""
    kept = list(segments)
    while len(kept) > 1 and display_width(" · ".join(kept)) > width:
        kept.pop()
    text = " · ".join(kept)
    if display_width(text) > width:
        # 单字段本身就超宽（常见于超长模型名）：硬截，但仍保住状态字段。
        keep = ""
        for char in text:
            if display_width(keep + char) > width:
                break
            keep += char
        text = keep
    return text


def model_label(item: dict[str, Any] | None) -> str:
    """模型显示名 ``provider/model``（没有 provider 时只显示模型名）。

    ``/model`` 的清单、``/status`` 与下发用的 ``llm_override`` 共用它，
    保证「界面显示的就是发下去的那一个」。
    """
    if not item:
        return ""
    provider = str(item.get("provider") or "").strip()
    model = str(item.get("model") or "").strip()
    if provider and model:
        return f"{provider}/{model}"
    return model or provider


# 值里代表换行：输入行仍是单行内联渲染，屏幕上显示为 ``↵``。
# 用私有区单字符而不是 ``\n``——1 字符对 1 字符替换，光标下标与渲染列宽都不偏移。
LINE_BREAK = "\ue000"
LINE_BREAK_GLYPH = "↵"


def expand_line_breaks(value: str) -> str:
    """把输入行里的行分隔符还原成真换行（提交给 sidecar 前调用）。"""
    return value.replace(LINE_BREAK, "\n")


def collapse_line_breaks(text: str) -> str:
    """把真换行折叠成行分隔符（写进输入行前调用）。"""
    return text.replace("\r\n", "\n").replace("\r", "\n").replace(LINE_BREAK, " ")


class MultilineInput(Input):
    """单行内联渲染的多行输入（Claude Code 习惯）。

    textual 的 ``Input`` 是单行组件，且它的 ``_on_paste`` 只取粘贴内容的首行
    （``event.text.splitlines()[0]``）——多行粘贴会被悄悄截断。这里保持"一行高、
    无边框"的外观（换行用 ``↵`` 标记，见 ``LINE_BREAK``），但值里保留换行语义：

    - Enter：提交（沿用父类绑定，不拦截）；
    - Shift+Enter：插入换行、不提交；
    - 行尾反斜杠 + Enter：反斜杠换成换行、不提交（Claude Code 习惯）；
    - 整段粘贴（bracketed paste）：全部内容进同一个值，一次 Enter 只提交一次。
    """

    def _on_key(self, event: events.Key) -> None:
        if self._command_menu_key(event):
            return
        if event.key in ("shift+enter", "shift+return"):
            event.prevent_default()
            event.stop()
            self.insert_text_at_cursor(LINE_BREAK)
            return
        if event.key == "enter" and self._line_continuation():
            event.prevent_default()
            event.stop()

    def _command_menu_key(self, event: events.Key) -> bool:
        """命令候选菜单开着时，↑↓ / Enter / Esc 先由菜单消费。

        菜单状态归 App（它是命令清单的所有者），这里只做转发：用 ``getattr`` 探测
        而不是 import，避免输入组件反向依赖主界面。
        """
        handler = getattr(self.app, "command_menu_key", None)
        if handler is None or not handler(event.key):
            return False
        event.prevent_default()
        event.stop()
        return True

    def _line_continuation(self) -> bool:
        """光标前一个字符是反斜杠时，把它换成换行（吞掉反斜杠本身）。"""
        position = self.cursor_position
        if position <= 0 or self.value[position - 1] != "\\":
            return False
        self.replace(LINE_BREAK, position - 1, position)
        return True

    def _on_paste(self, event: events.Paste) -> None:
        text = collapse_line_breaks(event.text or "")
        # 复制整行时常带尾部换行：留着会在正文末尾多出空行。
        text = text.rstrip("\n")
        if text:
            self.insert_text_at_cursor(text.replace("\n", LINE_BREAK))
        event.prevent_default()
        event.stop()

    @property
    def _value(self) -> Text:
        """渲染用的单行文本：行分隔符显示成 ``↵``（同为 1 列，光标不偏）。"""
        return Text(
            self.value.replace(LINE_BREAK, LINE_BREAK_GLYPH),
            no_wrap=True,
            overflow="ignore",
            end="",
        )


def _event_call_id(event: dict[str, Any]) -> str | None:
    """tool_start / tool_end 上的调用 id；旧事件没有该字段。"""
    value = event.get("call_id")
    return value if isinstance(value, str) and value else None


class ToolCard(Collapsible):
    """一次工具调用：单行标题（``⏺ 名字 · 耗时 · +N/-M``），展开看参数/输出。"""

    def __init__(self, name: str, params: Any, call_id: str | None = None) -> None:
        self._params_text = tool_params_text(params)
        self._head = Static(_text(self._params_text or "…"), classes="tool-params")
        self._body = Static(_text("（执行中…）"), classes="tool-body")
        super().__init__(
            Vertical(self._head, self._body),
            title=f"⏺ {name}",
            collapsed=True,
            classes="tool-card",
        )
        self.tool_name = name
        # 后端 tool_start 携带的调用 id：并发同名工具只靠名字无法区分结果归属。
        self.call_id = call_id
        self._started = time.time()
        # 配对状态放在组件自身上：卡片被卸载后不会再被误当成"待回填"。
        self.completed = False

    @property
    def summary(self) -> str:
        return self._params_text

    def finish(
        self,
        body_text: str,
        *,
        failed: bool = False,
        diff: tuple[int, int] | None = None,
    ) -> None:
        self.completed = True
        elapsed = time.time() - self._started
        mark = "✗" if failed else "⏺"
        counts = diff if diff is not None else diff_counts(body_text)
        parts = [f"{mark} {self.tool_name}", f"{elapsed:.1f}s"]
        if counts is not None:
            parts.append(f"+{counts[0]}/-{counts[1]}")
        self.title = " · ".join(parts)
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
        Binding("ctrl+c", "interrupt", "取消 / 退出", priority=True, show=False),
        # priority=True 是必需的：Input 自己吞掉 Ctrl-D（删除右侧字符），
        # 非优先绑定在输入框聚焦时根本收不到，真机上表现为「Ctrl-D 退不出去」。
        Binding("ctrl+d", "quit_app", "退出", priority=True, show=False),
        Binding("f1", "help", "命令", show=False),
        Binding("question_mark", "help", "帮助", show=False),
    ]

    def __init__(
        self,
        instance: Instance,
        *,
        client: TuiClient | None = None,
        store: SessionStore | None = None,
        session: Session | None = None,
        workspace: WorkspaceBinding | None = None,
    ) -> None:
        super().__init__()
        self.instance = instance
        self.client = client or TuiClient(instance.base_url)
        self.store = store or SessionStore()
        self.session = session or self.store.create()
        # 工作区 = 启动目录（启动器/入口已解析好；直接构造时按当前目录兜底）。
        self.workspace = workspace or workspace_binding(Path.cwd(), instance.data_root)
        self.auto_connect = client is None
        self._stream: Any = None
        self._stream_widget: Markdown | None = None
        self._assistant_parts: list[str] = []
        self._thought_parts: list[str] = []
        self._run_id = ""
        self._run_task: asyncio.Task | None = None
        self._run_session_id = ""
        self._busy = False
        self._write_count = 0
        self._state = "空闲"
        self._model = ""
        self._context_percent: float | None = None
        self._context_tokens: int | None = None
        # 本地偏好（主题 / 是否显示思考过程），落 ``<数据根>/tui/settings.json``。
        self.settings: TuiSettings = load_settings(instance.data_root)
        # 命令候选菜单状态：候选列表 + 当前高亮下标（只在输入以 / 开头且无空格时非空）。
        self._cmd_candidates: list[Command] = []
        self._cmd_index = 0

    # ── 布局 ────────────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        # 输入行不 dock：它排在正文流后面，跟着内容一起上滚（Claude Code 式单行输入）。
        with VerticalScroll(id="transcript"):
            yield Vertical(id="stream")
            yield Static(id="stream-filler")
            with Vertical(id="composer"):
                # 命令候选在输入行**上方**：不 dock、无边框，输入行形态不变。
                yield Static(id="cmd-menu")
                yield Static("", id="run-hint")
                with Horizontal(id="prompt-row"):
                    yield Static(_text("› "), id="prompt-prefix")
                    yield MultilineInput(
                        placeholder="给主智能体发消息（/ 命令，? 帮助）",
                        id="prompt",
                    )
        yield Static(id="status")

    async def on_mount(self) -> None:
        self._apply_saved_theme()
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
        await self._report_workspace()
        self._refresh_status()
        self.query_one("#prompt", Input).focus()
        if self.auto_connect:
            asyncio.create_task(self._check_health())

    async def _report_workspace(self) -> None:
        """启动时说清「这个终端以哪个目录为工作区」，未登记则给一行可操作提示。

        不打印这句的话，用户遇到的第一个问题一定是「为什么不读我的文件」——
        模型那边只会说「未绑定项目」，而终端里没有绑定入口。
        """
        await self._system_line(f"工作区：{self.workspace.describe()}")
        hint = self.workspace.hint()
        if hint:
            await self._system_line(hint)

    def _transcript(self) -> Vertical:
        """消息流容器（正文都挂这里；输入行是它的兄弟节点，不会被一起清掉）。"""
        return self.query_one("#stream", Vertical)

    def _scroller(self) -> VerticalScroll:
        return self.query_one("#transcript", VerticalScroll)

    def _scroll_end(self) -> None:
        """滚到流尾，让输入行始终露出来。

        新挂载的组件要到下一帧才参与布局结算：当帧拿到的 ``max_scroll_y`` 是旧值，
        滚过去也仍差一截（真机抓屏抓到过输入行被挤出视口）。而 ``is_vertical_scroll_end``
        在虚拟高度还没更新时会是"假到底"（scroll_y == 旧的 max），所以判定不能只看它，
        要看真实几何：输入区是否还在滚动视口里。还差就补滚，直到露出来（有界 8 帧）。
        """
        self._scroll_end_now()
        self.call_after_refresh(lambda: self._scroll_end_settle(0))

    def _scroll_end_settle(self, attempts: int) -> None:
        if not self._composer_clipped():
            return
        self._scroll_end_now()
        if attempts < 8:
            self.call_after_refresh(lambda: self._scroll_end_settle(attempts + 1))

    def _composer_clipped(self) -> bool:
        """输入区下沿是否落到滚动视口之外（= 布局还没结算完 / 没滚到底）。"""
        composer = next(iter(self.query("#composer")), None)
        scroller = next(iter(self.query("#transcript")), None)
        if composer is None or scroller is None:
            return False
        return composer.region.bottom > scroller.region.bottom

    def _scroll_end_now(self) -> None:
        for scroller in self.query("#transcript"):
            scroller.scroll_end(animate=False)

    def _set_busy(self, busy: bool) -> None:
        """run 进行中：输入行仍可见可打字，但不可提交（不排队，避免 409 与文本错位）。"""
        self._busy = busy
        # 退出过程中组件可能已卸载，用查询循环而不是 query_one，避免抛 NoMatches。
        for hint in self.query("#run-hint"):
            hint.update(_text("正在运行 · Ctrl-C 取消") if busy else _text(""))
            hint.styles.display = "block" if busy else "none"
        self._scroll_end()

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

    def _refresh_status(self, width: int | None = None) -> None:
        context = ""
        if self._context_percent is not None:
            context = f"上下文 {self._context_percent:.0f}%"
        elif self._context_tokens is not None:
            context = f"上下文 {self._context_tokens} tok"
        segments = status_segments(
            state=self._state,
            run_id=self._run_id,
            port=self.instance.port,
            model=self._model,
            context=context,
        )
        # 状态栏左右各 2 列 padding，这里要扣掉，否则文字会被裁在边框上。
        total = width if width is not None else (self.size.width or 80)
        self.query_one("#status", Static).update(_text(fit_status(segments, max(20, total - 4))))

    def on_resize(self, event: events.Resize) -> None:
        """窗口宽度变了要按新列宽重排状态栏。

        不重排的话，窄屏会沿用宽屏算好的那行文字，被 ``text-overflow: ellipsis``
        从尾部砍掉——最坏情况连「状态」都被截成省略号。这里按新宽度重新挑字段：
        先丢模型名，再丢上下文，状态 / run / 端口保留。
        """
        width = event.size.width or self.size.width
        self._refresh_status(width)
        self._scroll_end()

    def _apply_saved_theme(self) -> None:
        """启动时读回上次选的主题；名字已不存在（textual 升级改名）就静默忽略。"""
        theme = (self.settings.theme or "").strip()
        if theme and theme in self.available_themes:
            self.theme = theme

    # ── 输入与命令 ──────────────────────────────────────────────────────────

    def on_input_changed(self, event: Input.Changed) -> None:
        """输入行内容变化 → 刷新命令候选（删掉斜杠/打空格即自动关闭）。"""
        if getattr(event.input, "id", "") != "prompt":
            return
        self._update_command_menu(event.value)

    def _update_command_menu(self, value: str) -> None:
        found = candidates(value)
        if not found:
            self._close_command_menu()
            return
        if [item.name for item in found] != [item.name for item in self._cmd_candidates]:
            # 候选集合变了才重置高亮：否则每敲一个字符都跳回第一项，↑ 选的位会丢。
            self._cmd_index = 0
        self._cmd_candidates = found
        self._cmd_index = max(0, min(self._cmd_index, len(found) - 1))
        self._render_command_menu()

    def _render_command_menu(self) -> None:
        menu = next(iter(self.query("#cmd-menu")), None)
        if menu is None:
            return
        if not self._cmd_candidates:
            menu.update(Text(""))
            menu.styles.display = "none"
            return
        text = Text()
        for index, command in enumerate(self._cmd_candidates):
            selected = index == self._cmd_index
            text.append(f"{'›' if selected else ' '} {command.label}", style="bold" if selected else "dim")
            text.append(f"  {command.description}\n", style="bold" if selected else "dim")
        menu.update(text)
        menu.styles.display = "block"
        self._scroll_end()

    def _close_command_menu(self) -> None:
        self._cmd_candidates = []
        self._cmd_index = 0
        menu = next(iter(self.query("#cmd-menu")), None)
        if menu is not None:
            menu.update(Text(""))
            menu.styles.display = "none"

    def command_menu_key(self, key: str) -> bool:
        """候选菜单的按键语义；返回 True 表示这个键已被菜单消费。

        - ↑/↓：在候选里移动高亮（循环）；
        - Enter：执行高亮那条命令；需要参数的命令（``<id>``）只把它补全进输入行；
        - Esc：关掉菜单，输入行里的字原样留着。
        """
        if not self._cmd_candidates:
            return False
        if key in ("up", "down"):
            step = -1 if key == "up" else 1
            self._cmd_index = (self._cmd_index + step) % len(self._cmd_candidates)
            self._render_command_menu()
            return True
        if key == "escape":
            self._close_command_menu()
            return True
        if key == "enter":
            command = self._cmd_candidates[self._cmd_index]
            prompt = self.query_one("#prompt", Input)
            self._close_command_menu()
            if command.requires_argument:
                prompt.value = f"/{command.name} "
                prompt.cursor_position = len(prompt.value)
                return True
            prompt.value = ""
            self._run_command(f"/{command.name}")
            return True
        return False

    def on_input_submitted(self, event: Input.Submitted) -> None:
        raw = event.value or ""
        # 输入行里换行以行分隔符存放（见 MultilineInput），提交前还原成真换行。
        text = expand_line_breaks(raw).strip()
        if text.startswith("/"):
            # 命令不是"新回合"：/status、/cancel、/new 在跑的时候也要能用。
            event.input.value = ""
            self._run_command(text)
            return
        if self._busy:
            # 运行中不排队、也不清空：把原文回填到输入行，让用户自己决定改成什么。
            event.input.value = raw
            self.notify("正在运行，先 Ctrl-C 取消再发送", severity="warning")
            return
        event.input.value = ""
        if not text:
            return
        if text == "?":
            # 沿用「? 就是帮助」的老习惯，但映射走命令清单，不再另存一份。
            self._run_command("/help")
            return
        self._run_task = asyncio.create_task(self._turn(text))

    def _run_command(self, raw: str) -> None:
        """按 :data:`~tlb_agent.tui.commands.COMMANDS` 分派；清单之外没有第二份映射。"""
        parts = raw[1:].split()
        token = parts[0].lower() if parts else ""
        argument = " ".join(parts[1:]).strip()
        if not token:
            self._close_command_menu()
            return
        command = lookup(token)
        if command is None:
            self.notify(f"未知命令 /{token}，按 F1 看全部命令", severity="warning")
            return
        handler = getattr(self, command.handler, None)
        if handler is None:
            self.notify(f"命令 /{command.name} 未实现（缺 {command.handler}）", severity="warning")
            return
        result = handler(argument)
        if asyncio.iscoroutine(result):
            asyncio.create_task(result)

    def _cmd_help(self, argument: str) -> None:
        self._print_help()

    def _print_help(self) -> None:
        asyncio.create_task(self._system_line(help_text()))

    def action_help(self) -> None:
        self._print_help()

    def _cmd_quit(self, argument: str) -> None:
        self.exit()

    def _cmd_new(self, argument: str) -> None:
        self._switch_session(self.store.create())

    def _cmd_cancel(self, argument: str) -> None:
        self._cancel_active()

    def _cmd_status(self, argument: str) -> None:
        self._print_status()

    def _print_status(self) -> None:
        lines = [
            f"实例：{self.instance.describe()}",
            f"数据根：{self.instance.data_root}",
            f"工作区：{self.workspace.root}",
            f"项目：{self._workspace_project_line()}",
            f"会话：{self.session.id}（{self.session.title or '未命名'}，{len(self.session.messages)} 条）",
            f"会话文件：{self.store.path_for(self.session.id)}",
            f"run：{self._run_id or '无'} · 状态：{self._state}",
            f"模型：{self._current_model_label()}",
            f"主题：{self.theme}",
        ]
        asyncio.create_task(self._system_line("\n".join(lines)))

    def _workspace_project_line(self) -> str:
        """``/status`` 里的一行：命中登记项目就报 id 与标题，否则说清「未登记」。"""
        project = self.workspace.project
        if project is None:
            return f"未登记（{self.workspace.root.name or self.workspace.root} 不在项目登记表里）"
        return f"{project.title or '（无标题）'} · {project.project_id}"

    def _switch_session(self, session: Session) -> None:
        self.session = session
        transcript = self._transcript()
        self.clear_widgets()
        transcript.mount(Static(_text(f"已切到会话 {session.id}"), classes="sys-msg"))
        self._refresh_status()
        self._run_task = asyncio.create_task(self._replay_history())

    def clear_widgets(self) -> None:
        """只清正文流：输入行在 ``#composer`` 里，``/new`` 不该把输入框一起删掉。"""
        for child in list(self._transcript().children):
            child.remove()

    async def _cmd_sessions(self, argument: str = "") -> None:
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

    async def _cmd_skills(self, argument: str = "") -> None:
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

    async def _cmd_plans(self, argument: str = "") -> None:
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

    # ── 模型（/model） ──────────────────────────────────────────────────────

    def _model_catalog(self) -> list[dict[str, str]]:
        """可用模型清单：``<数据根>/config.json`` 的 ``llm_profiles``。

        只取 provider / model / base_url 三个字段——profile 里本来就没有密钥，
        这里也不去别处找密钥：终端只负责选「用哪个模型」，凭据始终在 sidecar 手里。

        config.json 缺失或没有 profiles 时退化为当前进程的 ``TLB_LLM_*`` 一项，
        用户仍可用 ``/model provider/model`` 手输。
        """
        catalog: list[dict[str, str]] = []
        path = Path(self.instance.data_root) / "config.json"
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = {}
        profiles = payload.get("llm_profiles") if isinstance(payload, dict) else None
        if isinstance(profiles, dict):
            for provider, models in profiles.items():
                if not isinstance(models, dict):
                    continue
                for key, profile in models.items():
                    entry = profile if isinstance(profile, dict) else {}
                    model = str(entry.get("model") or key or "").strip()
                    if not model:
                        continue
                    catalog.append(
                        {
                            "provider": str(provider).strip(),
                            "model": model,
                            "base_url": str(entry.get("base_url") or "").strip(),
                        }
                    )
        if not catalog:
            model = os.environ.get("TLB_LLM_MODEL", "").strip()
            if model:
                catalog.append(
                    {
                        "provider": os.environ.get("TLB_LLM_PROVIDER", "").strip(),
                        "model": model,
                        "base_url": os.environ.get("TLB_LLM_BASE_URL", "").strip(),
                    }
                )
        catalog.sort(key=lambda item: (item["provider"], item["model"]))
        return catalog

    def _current_model_label(self) -> str:
        """``/status`` 用的一行：会话覆盖优先，否则显示服务端本轮的全局模型。"""
        override = self.session.llm_override
        if override:
            return f"{model_label(override)}（本会话）"
        return f"{self._model}（全局）" if self._model else "全局配置"

    def _cmd_model(self, argument: str) -> None:
        choice = (argument or "").strip()
        if not choice:
            asyncio.create_task(self._show_models())
            return
        if choice.lower() in ("default", "reset", "none", "全局"):
            self.session.llm_override = None
            self.settings.model = ""
            # 清掉「上一轮实际用的模型」：恢复全局后下一轮用哪个模型由服务端决定，
            # 继续显示旧值会让人以为仍在用那个模型（/status 会写成「全局」自相矛盾）。
            self._model = ""
            self._save_settings()
            self._save_session()
            asyncio.create_task(
                self._system_line("本会话模型已恢复全局配置（覆盖已清除，下一轮生效）。", ok=True)
            )
            self._refresh_status()
            return
        picked = self._pick_model(self._model_catalog(), choice)
        if picked is None:
            asyncio.create_task(
                self._system_line(f"没有匹配的模型：{choice}。输入 /model 看清单，或 /model provider/model 手输。", error=True)
            )
            return
        # 会话级绑定：随每次 /chat/runs 下发 llm_override，不改服务端全局配置。
        self.session.llm_override = {
            "provider": picked["provider"],
            "model": picked["model"],
            "baseUrl": picked["base_url"] or None,
        }
        self.settings.model = model_label(picked)
        self._save_settings()
        self._save_session()
        asyncio.create_task(
            self._system_line(
                f"本会话模型 → {model_label(picked)}（下一轮生效；/model default 恢复全局）", ok=True
            )
        )
        self._refresh_status()

    @staticmethod
    def _pick_model(catalog: list[dict[str, str]], choice: str) -> dict[str, str] | None:
        """按序号 / ``provider/model`` / 裸模型名挑一个；手输 ``provider/model`` 也接受。"""
        text = choice.strip()
        if text.isdigit():
            index = int(text) - 1
            return catalog[index] if 0 <= index < len(catalog) else None
        lowered = text.lower()
        for item in catalog:
            if model_label(item).lower() == lowered:
                return item
        same_name = [item for item in catalog if item["model"].lower() == lowered]
        if len(same_name) == 1:
            return same_name[0]
        if "/" in text:
            provider, _, model = text.partition("/")
            if provider.strip() and model.strip():
                # 清单里没有也允许：新加的 provider 不必先改 config.json。
                return {"provider": provider.strip(), "model": model.strip(), "base_url": ""}
        return same_name[0] if same_name else None

    async def _show_models(self) -> None:
        catalog = self._model_catalog()
        current = self.session.llm_override
        lines = [f"当前：{self._current_model_label()}"]
        if not catalog:
            lines.append("config.json 里没有 llm_profiles，也没有 TLB_LLM_* 环境变量。")
            lines.append("可以直接手输：/model provider/model")
        else:
            lines.append("可用模型（/model <序号> 选择）：")
            for index, item in enumerate(catalog, start=1):
                mark = "←" if current and model_label(current) == model_label(item) else " "
                lines.append(f"{index:>2}) {model_label(item)} {mark}".rstrip())
            lines.append("/model default 恢复全局配置")
        await self._system_line("\n".join(lines))

    # ── 设置（/setting） ────────────────────────────────────────────────────

    def _cmd_setting(self, argument: str) -> None:
        parts = (argument or "").split()
        item = parts[0].lower() if parts else ""
        value = " ".join(parts[1:]).strip()
        if not item:
            asyncio.create_task(self._show_settings())
            return
        if item in ("model", "模型"):
            self._cmd_model(value)
            return
        if item in ("theme", "主题"):
            if not value:
                asyncio.create_task(self._show_themes())
                return
            self._set_theme(value)
            return
        if item in ("thoughts", "思考"):
            self._set_thoughts(value)
            return
        asyncio.create_task(
            self._system_line(f"未知设置项：{item}（可用：model / theme / thoughts）", error=True)
        )

    async def _show_settings(self) -> None:
        thoughts = "开" if self.settings.show_thoughts else "关"
        await self._system_line(
            "\n".join(
                [
                    "设置（写入 <数据根>/tui/settings.json，不含任何密钥）：",
                    f"  model     {self._current_model_label()}   → /setting model 或 /model",
                    f"  theme     {self.theme}（共 {len(self.available_themes)} 个内置主题）   → /setting theme",
                    f"  thoughts  显示思考过程：{thoughts}   → /setting thoughts on|off",
                ]
            )
        )

    def _set_theme(self, value: str) -> None:
        themes = sorted(self.available_themes)
        theme = value.strip()
        if theme.isdigit():
            index = int(theme) - 1
            theme = themes[index] if 0 <= index < len(themes) else ""
        if not theme or theme not in self.available_themes:
            asyncio.create_task(
                self._system_line(f"没有这个主题：{value}。输入 /setting theme 看清单。", error=True)
            )
            return
        before = self.theme
        self.theme = theme
        self.settings.theme = theme
        saved = self._save_settings()
        asyncio.create_task(self._system_line(f"界面主题 {before} → {theme}（已写入 {saved}）", ok=True))
        self._refresh_status()

    def _set_thoughts(self, value: str) -> None:
        flag = (value or "").strip().lower()
        if not flag:
            self.settings.show_thoughts = not self.settings.show_thoughts
        elif flag in ("on", "1", "true", "yes", "开"):
            self.settings.show_thoughts = True
        elif flag in ("off", "0", "false", "no", "关"):
            self.settings.show_thoughts = False
        else:
            asyncio.create_task(self._system_line(f"用法：/setting thoughts on|off（收到 {value}）", error=True))
            return
        state = "开" if self.settings.show_thoughts else "关"
        saved = self._save_settings()
        asyncio.create_task(self._system_line(f"显示思考过程：{state}（已写入 {saved}）", ok=True))

    async def _show_themes(self) -> None:
        themes = sorted(self.available_themes)
        lines = [f"当前主题：{self.theme}（/setting theme <序号|名字> 切换）"]
        for index, name in enumerate(themes, start=1):
            mark = "←" if name == self.theme else " "
            lines.append(f"{index:>2}) {name} {mark}".rstrip())
        await self._system_line("\n".join(lines))

    def _save_settings(self) -> str:
        """落盘偏好；失败只提示不抛——设置存不下不该让界面卡住。"""
        try:
            return str(save_settings(self.instance.data_root, self.settings))
        except OSError as exc:
            self.log.warning(f"设置保存失败：{exc}")
            return "（保存失败）"

    def _save_session(self) -> None:
        try:
            self.store.save(self.session)
        except SessionError as exc:
            self.log.warning(f"会话保存失败：{exc}")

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
        self._set_busy(True)
        try:
            await self._turn_inner(text)
        finally:
            self._set_busy(False)

    async def _turn_inner(self, text: str) -> None:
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
                # 会话级模型绑定（/model 选的）随每一轮下发；未选则不发，服务端用全局配置。
                llm_override=self.session.llm_override,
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
                elif event_type == "context_usage" and not event.get("preserve_current"):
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
        if self._thought_parts and self.settings.show_thoughts:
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
        self._stream_widget = markdown
        self._stream = Markdown.get_stream(markdown)
        return self._stream

    async def _write_token(self, chunk: str) -> None:
        stream = await self._ensure_stream()
        await self._safe_stream_write(stream, chunk)
        self._write_count += 1
        # 每块都跟到底：输入行在流尾，不滚就看不到自己正在打的字。
        self._scroll_end()

    async def _safe_stream_write(self, stream: Any, chunk: str) -> None:
        """Markdown 流写入失败只记日志：单块渲染问题不该让整轮对话中断。"""
        try:
            await stream.write(chunk)
        except (MarkupError, RuntimeError, ValueError) as exc:
            self.log.warning(f"markdown 写入失败：{exc}")

    async def _close_stream(self) -> None:
        stream, self._stream = self._stream, None
        widget, self._stream_widget = self._stream_widget, None
        if stream is None:
            return
        try:
            await stream.stop()
        except (MarkupError, RuntimeError, ValueError):
            # /new、/resume 或退出时组件可能已卸载，关闭流失败属于预期路径。
            self.log.debug("markdown 流在卸载后关闭，忽略")
        if widget is not None and widget.is_mounted and widget.source:
            # 流式 append 走的是增量解析：首帧按极窄宽度排出来的硬换行会被一直保留，
            # 表现为首行只有两三个字。整篇重排一次，按当前宽度重新折行。
            try:
                await widget.update(widget.source)
            except (MarkupError, RuntimeError, ValueError) as exc:
                self.log.warning(f"正文重排失败：{exc}")
        self._scroll_end()

    # ── 工具卡 ──────────────────────────────────────────────────────────────

    async def _mount_tool_start(self, event: dict[str, Any]) -> None:
        name = str(event.get("name") or "tool")
        card = ToolCard(name, event.get("input"), _event_call_id(event))
        await self._transcript().mount(card)
        self._scroll_end()

    def _take_tool_card(self, name: str, call_id: str | None = None) -> ToolCard | None:
        """挑一张未完结的卡片配对：call_id 精确优先，其次同名先进先出，否则兜底最后一张。

        ``call_id`` 是后端 tool_start/tool_end 带来的调用 id：同一轮并发多个同名工具时，
        只有它能区分结果归属。旧事件没有该 id，退回同名先进先出——后端并发批是按调用
        顺序广播 tool_end 的，所以先进先出与真实顺序一致。

        直接查组件树，不另存一份 Python 列表：``/new`` / ``/resume`` 会 ``clear_widgets()``
        卸载旧会话的工具卡，列表里留下的就是指向已卸载组件的残留引用，后续 ``tool_end``
        会写到孤儿组件上（界面上看起来"工具输出消失了"）。
        """
        cards = [card for card in self.query(ToolCard) if not card.completed]
        if call_id:
            for card in cards:
                if card.call_id == call_id:
                    return card
        for card in cards:
            if card.tool_name == name:
                return card
        return cards[-1] if cards else None

    async def _finish_tool(self, event: dict[str, Any]) -> None:
        name = str(event.get("name") or "tool")
        card = self._take_tool_card(name, _event_call_id(event))

        text = tool_output_text(event.get("output"))
        # 越界路径拒绝的工具层文案是英文短语，``_looks_failed`` 认不出来：
        # 这里补判一次，避免工具卡把「拒绝」显示成「成功」。
        failed = _looks_failed(text) or is_path_refusal(text)
        if card is None:
            card = ToolCard(name, {})
            await self._transcript().mount(card)
        card.finish(clip(text), failed=failed, diff=diff_counts(text))
        self._scroll_end()

        # 独立模式（没有 Host）下，Host 中介工具必然失败。给一行「回 GUI」，
        # 而不是把连接错误原样丢在卡片里让用户自己猜；越界读写则给一句人话。
        if failed:
            hint = host_only_hint(name, text) or path_boundary_hint(
                name, text, str(self.workspace.root)
            )
            if hint:
                await self._system_line(hint)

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
        """未绑定项目时服务端会列出可选项目：终端必须把它渲染出来，否则用户无从选择。

        这里的措辞很关键：旧文案只说「绑定入口目前只在 GUI 里」——用户被留在死路上。
        现在先说清本终端**已经有**的工作区根（启动目录），再给两条可执行的路。
        """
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
        lines.append(f"本终端的工作区：{self.workspace.root}（{self._workspace_project_line()}）")
        lines.append(
            "要在这个目录上工作：先 Ctrl-D 退出，cd 到该目录后重新执行 scripts/tlb-tui"
            "（启动目录就是工作区，会自动对上已登记项目）；"
            "也可以直接说清要用上面哪个项目。"
        )
        await self._system_line("\n".join(lines))

    # ── 退出清理 ────────────────────────────────────────────────────────────

    async def on_unmount(self) -> None:
        try:
            await self._close_stream()
        finally:
            try:
                await self.client.aclose()
            except (OSError, RuntimeError, ServerError):
                # 退出路径上的连接关闭失败无需再抛：进程本来就要退了。
                self.log.debug("关闭 HTTP 客户端失败，忽略")


def _looks_failed(output: str) -> bool:
    head = (output or "").lstrip()[:200]
    return head.startswith("工具执行错误") or head.startswith("执行错误") or '"ok": false' in head
