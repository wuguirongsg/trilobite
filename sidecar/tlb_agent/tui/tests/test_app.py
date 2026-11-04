"""TUI 界面行为：流式正文、工具卡、A2UI 降级、审批应答、取消。

用 textual 的 ``run_test`` 驱动真实组件树 + 一个假客户端（不打网络、不起 sidecar）。
仓库既有测试没有引入 pytest-asyncio，所以这里用 ``asyncio.run`` 包裹而不新增依赖。
真机附着的验收记录见 ``docs/testing/``。
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

from textual import events
from textual.app import App
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Input, Markdown, Static

from tlb_agent.tui.app import (
    LINE_BREAK,
    ApprovalScreen,
    MultilineInput,
    ToolCard,
    TrilobiteTui,
    diff_counts,
    expand_line_breaks,
    fit_status,
    status_segments,
)
from tlb_agent.tui.client import ServerError
from tlb_agent.tui.instance import Instance
from tlb_agent.tui.sessions import SessionStore


class FakeClient:
    """按脚本回放事件；记录 approve/deny 与提交内容。"""

    def __init__(self, events: list[dict], *, start_status: str = "started") -> None:
        self.script = events
        self.start_status = start_status
        self.decisions: list[tuple[str, bool]] = []
        self.sent: list[dict] = []
        self.cancelled: list[str] = []
        self.closed = False

    async def health(self) -> dict:
        return {"status": "ok"}

    async def start_run(
        self, messages, *, conversation_id: str, turn_id: str = "", llm_override: dict | None = None
    ) -> dict:
        self.sent.append(
            {
                "messages": messages,
                "conversation_id": conversation_id,
                "turn_id": turn_id,
                "llm_override": llm_override,
            }
        )
        return {"status": self.start_status, "run": {"run_id": "run-1", "status": self.start_status}}

    async def events(self, run_id: str, *, after_seq: int = 0):
        for index, event in enumerate(self.script):
            payload = dict(event)
            payload.setdefault("seq", index + 1)
            yield payload

    async def cancel(self, run_id: str) -> dict:
        self.cancelled.append(run_id)
        return {"run_id": run_id, "cancelled": True}

    async def decide_auth(self, request_id: str, approved: bool) -> dict:
        self.decisions.append((request_id, approved))
        return {"ok": True}

    async def list_skills(self):
        return [{"name": "self-evolution", "enabled": True}]

    async def list_plans(self):
        return []

    async def aclose(self) -> None:
        self.closed = True


def _instance(tmp_path: Path) -> Instance:
    return Instance(
        base_url="http://127.0.0.1:9",
        port=9,
        source="test",
        data_root=tmp_path,
        instance_id="test",
    )


def _app(tmp_path: Path, client) -> TrilobiteTui:
    return TrilobiteTui(_instance(tmp_path), client=client, store=SessionStore(tmp_path / "sessions"))


async def _wait(pilot, predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await pilot.pause(0.02)
    return predicate()


async def _settle(pilot, app, timeout: float = 3.0) -> None:
    """等布局稳定：直到输入行整行落在滚动视口内。

    只是"等稳定"，不改任何断言：真滚不到底时 ``_wait`` 超时返回，
    后面的可见性断言照样会红（这里不放宽任何阈值）。
    """
    prompt = app.query_one("#prompt", Input)
    transcript = app.query_one("#transcript", VerticalScroll)
    await _wait(
        pilot,
        lambda: prompt.region.height == 1 and prompt.region.bottom <= transcript.region.bottom,
        timeout,
    )
    await pilot.pause()


def _widget_text(widget) -> str:
    """Static 的内容在 textual 8 里是 rich ``Content``，取 ``plain`` 文本。"""
    content = getattr(widget, "content", None)
    if content is None:
        return ""
    plain = getattr(content, "plain", None)
    return plain if isinstance(plain, str) else str(content)


def _assistant_text(app: TrilobiteTui) -> str:
    return "\n".join(widget.source for widget in app.query(Markdown))


def _static_text(app: TrilobiteTui) -> str:
    return "\n".join(_widget_text(widget) for widget in app.query(Static))


def _surface_text(app: TrilobiteTui) -> str:
    return "\n".join(_widget_text(widget) for widget in app.query(".surface-msg"))


def test_streaming_text_and_tool_card(tmp_path: Path) -> None:
    client = FakeClient(
        [
            {"type": "running"},
            {"type": "token", "content": "你好，"},
            {"type": "token", "content": "这是流式正文。"},
            {"type": "tool_start", "name": "read_file", "input": {"path": "a.md"}},
            {"type": "tool_end", "name": "read_file", "output": "文件内容"},
            {"type": "token", "content": "读完了。"},
            {"type": "done"},
        ]
    )
    app = _app(tmp_path, client)

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "读一下 a.md"
            await pilot.press("enter")

            assert await _wait(pilot, lambda: bool(app.query(ToolCard)))
            assert await _wait(pilot, lambda: "读完了。" in _assistant_text(app))

            cards = app.query(ToolCard)
            assert len(cards) == 1
            title = str(cards.first().title)
            # 单行标题：⏺ 名字 · 耗时（参数与输出都在展开体里，标题不再长成一段话）
            assert "read_file" in title and "⏺" in title
            assert "path=a.md" not in title
            assert "path=a.md" in _static_text(app)
            assert "文件内容" in _static_text(app)

    asyncio.run(body())

    assert client.sent and client.sent[0]["messages"][-1]["content"] == "读一下 a.md"
    assert [m["role"] for m in app.session.messages] == ["user", "assistant"]
    assert "读完了。" in app.session.messages[-1]["content"]
    assert SessionStore(tmp_path / "sessions").load(app.session.id).messages[-1]["role"] == "assistant"
    assert client.closed


def test_render_ui_surface_downgraded_to_text(tmp_path: Path) -> None:
    surface_output = (
        '{"ok": true, "ui_surface": {"surface_id": "s1", "title": "候选方案", '
        '"summary": "两个档位", "components": ['
        '{"id": "root", "component": "Column", "props": {"children": ["g"]}}, '
        '{"id": "g", "component": "ChoiceGroup", "props": {"label": "选档位", '
        '"options": ["A 轻量", "B 完整"]}}], "data_model": {}}}'
    )
    client = FakeClient(
        [
            {"type": "tool_start", "name": "render_ui", "input": {"title": "候选方案"}},
            {"type": "tool_end", "name": "render_ui", "output": surface_output},
            {"type": "token", "content": "选一个。"},
            {"type": "done"},
        ]
    )
    app = _app(tmp_path, client)

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "给我两个档位"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: "选档位" in _surface_text(app))
            rendered = _surface_text(app)
            assert "[界面] 候选方案" in rendered
            assert "1) A 轻量" in rendered
            assert "2) B 完整" in rendered

    asyncio.run(body())


def test_auth_prompt_defaults_to_deny(tmp_path: Path) -> None:
    client = FakeClient(
        [
            {"type": "auth_required", "request_id": "req-1", "name": "shell_exec", "detail": "rm -rf x"},
            {"type": "tool_end", "name": "shell_exec", "output": "用户拒绝了执行授权"},
            {"type": "token", "content": "已取消该操作。"},
            {"type": "done"},
        ]
    )
    app = _app(tmp_path, client)

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "清理一下"
            await pilot.press("enter")

            assert await _wait(pilot, lambda: isinstance(app.screen, ApprovalScreen))
            assert app.focused is not None and app.focused.id == "deny"
            await pilot.press("escape")
            assert await _wait(pilot, lambda: bool(client.decisions))

    asyncio.run(body())
    assert client.decisions == [("req-1", False)]


def test_approval_allow(tmp_path: Path) -> None:
    client = FakeClient(
        [
            {"type": "auth_required", "request_id": "req-2", "name": "write_file", "detail": "写 a.md"},
            {"type": "done"},
        ]
    )
    app = _app(tmp_path, client)

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "写文件"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: isinstance(app.screen, ApprovalScreen))
            await pilot.press("y")
            assert await _wait(pilot, lambda: bool(client.decisions))

    asyncio.run(body())
    assert client.decisions == [("req-2", True)]


def test_busy_conversation_is_reported(tmp_path: Path) -> None:
    class BusyClient(FakeClient):
        async def start_run(
            self, messages, *, conversation_id: str, turn_id: str = "", llm_override: dict | None = None
        ) -> dict:
            raise ServerError("POST /chat/runs → HTTP 409", status=409, detail="conversation_busy")

    app = _app(tmp_path, BusyClient([]))

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "继续"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: "已有进行中的回合" in _static_text(app))

    asyncio.run(body())
    assert app.session.messages[-1]["role"] == "user"


def test_ctrl_c_cancel_writes_cancelled_status(tmp_path: Path) -> None:
    """事件流不会自己结束 → Ctrl-C 必须发 cancel；服务端回 cancelled 后要落盘留痕。"""

    class HangingClient(FakeClient):
        """只有收到 cancel 才把 cancelled 事件吐出来（模拟服务端的中断语义）。"""

        async def events(self, run_id: str, *, after_seq: int = 0):
            yield {"type": "running", "seq": 1}
            for _ in range(500):
                if self.cancelled:
                    yield {"type": "cancelled", "seq": 2}
                    return
                await asyncio.sleep(0.02)

    client = HangingClient([])
    app = _app(tmp_path, client)

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "跑个长任务"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: app._run_id == "run-1")
            await pilot.press("ctrl+c")
            assert await _wait(pilot, lambda: bool(client.cancelled))
            # 取消不是静默退出：界面要给出"已取消"，状态回到空闲。
            assert await _wait(pilot, lambda: "已取消" in _static_text(app))
            assert await _wait(pilot, lambda: app._state == "空闲")

    asyncio.run(body())
    assert client.cancelled == ["run-1"]
    payload = json.loads(
        SessionStore(tmp_path / "sessions").path_for(app.session.id).read_text(encoding="utf-8")
    )
    assert payload["run_status"] == "cancelled"


def test_slash_help_and_new_session(tmp_path: Path) -> None:
    app = _app(tmp_path, FakeClient([]))

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            first_session = app.session.id
            app.query_one("#prompt", Input).value = "/help"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: "/resume" in _static_text(app))

            app.query_one("#prompt", Input).value = "/new"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: app.session.id != first_session)

    asyncio.run(body())



def test_resume_replays_previous_session_after_restart(tmp_path: Path) -> None:
    """退出重开：新进程只凭磁盘上的会话文件，就能读回上一轮问答与工具摘要。"""

    store = SessionStore(tmp_path / "sessions")
    previous = store.create(title="上一轮")
    previous.append_user("上一轮的问题")
    previous.append_assistant("上一轮的回答")
    store.save(previous)

    # 全新的 app 实例 = 重开 TUI：不复用旧内存，只读 <数据根>/tui/sessions/ 下的文件。
    app = TrilobiteTui(
        _instance(tmp_path),
        client=FakeClient([]),
        store=SessionStore(tmp_path / "sessions"),
    )

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            assert "上一轮的回答" not in _assistant_text(app)
            app.query_one("#prompt", Input).value = f"/resume {previous.id}"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: "上一轮的回答" in _assistant_text(app))
            assert "上一轮的问题" in _static_text(app)

    asyncio.run(body())
    assert app.session.id == previous.id
    assert [m["role"] for m in app.session.messages] == ["user", "assistant"]



def test_tool_cards_pair_by_call_id_and_tolerate_missing_start(tmp_path: Path) -> None:
    """工具卡配对：按 call_id 精确归位（乱序完成也不串位），end 无 start 时兜底新建卡片。"""

    client = FakeClient(
        [
            {"type": "tool_start", "name": "read_file", "call_id": "call-a", "input": {"path": "a.md"}},
            {"type": "tool_start", "name": "read_file", "call_id": "call-b", "input": {"path": "b.md"}},
            {"type": "tool_end", "name": "read_file", "call_id": "call-b", "output": "B 的内容"},
            {"type": "tool_end", "name": "read_file", "call_id": "call-a", "output": "A 的内容"},
            {"type": "tool_end", "name": "shell_exec", "output": "没有 start 的输出"},
            {"type": "done"},
        ]
    )
    app = _app(tmp_path, client)

    def body_texts() -> list[str]:
        return [_widget_text(widget) for widget in app.query(".tool-body")]

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "读两个文件"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: len(body_texts()) >= 3)
            assert await _wait(pilot, lambda: body_texts()[-1] == "没有 start 的输出")
            # 完成顺序是 b → a（乱序），但每个 end 按 call_id 落到自己那张卡上，不串位。
            assert body_texts() == ["A 的内容", "B 的内容", "没有 start 的输出"]
            assert len(app.query(ToolCard)) == 3

    asyncio.run(body())


def test_tool_cards_without_call_id_pair_in_mount_order(tmp_path: Path) -> None:
    """旧事件没有 call_id 时退回同名先进先出：后端并发批按调用顺序广播 tool_end。"""

    client = FakeClient(
        [
            {"type": "tool_start", "name": "read_file", "input": {"path": "a.md"}},
            {"type": "tool_start", "name": "read_file", "input": {"path": "b.md"}},
            {"type": "tool_end", "name": "read_file", "output": "A 的内容"},
            {"type": "tool_end", "name": "read_file", "output": "B 的内容"},
            {"type": "done"},
        ]
    )
    app = _app(tmp_path, client)

    def body_texts() -> list[str]:
        return [_widget_text(widget) for widget in app.query(".tool-body")]

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "读两个文件"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: len(body_texts()) >= 2)
            assert body_texts() == ["A 的内容", "B 的内容"]

    asyncio.run(body())



def test_approval_shows_full_long_command(tmp_path: Path) -> None:
    """审批弹层必须能核对到完整内容：长命令不能被截断成"盲批"。

    同源反例：agent TUI 把被批准内容截到 30 runes / 只说"见上方"（弹层遮住正文），
    用户无法确认命令尾部是否夹带了别的动作。
    """

    tail = "rm -rf /tmp/tlb-should-not-run"
    long_cmd = "echo " + "A" * 3000 + " ; " + tail
    client = FakeClient(
        [
            {"type": "auth_required", "request_id": "req-9", "name": "shell_exec", "detail": long_cmd},
            {"type": "done"},
        ]
    )
    app = _app(tmp_path, client)

    def detail_text() -> str:
        if not isinstance(app.screen, ApprovalScreen):
            return ""
        return "\n".join(
            _widget_text(widget) for widget in app.screen.query(".approval-detail")
        )

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "跑个命令"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: isinstance(app.screen, ApprovalScreen))
            assert await _wait(pilot, lambda: bool(detail_text()))
            # 命令尾部是"被夹带的动作"，必须能读到，否则等于盲批。
            assert tail in detail_text()
            # 长内容要能在弹层内滚动查看，而不是被砍掉。
            assert app.screen.query("#approval-scroll")
            await pilot.press("escape")
            assert await _wait(pilot, lambda: bool(client.decisions))

    asyncio.run(body())
    assert client.decisions == [("req-9", False)]



def test_restart_restores_latest_session_from_disk(tmp_path: Path) -> None:
    """退出重开（``--resume`` 不带 id）：只凭 sessions 目录里最新的文件恢复上一轮历史。"""

    store = SessionStore(tmp_path / "sessions")
    saved = store.create(title="刚才那轮")
    saved.append_user("上次的问题")
    saved.append_assistant("上次的回答")
    saved.run_status = "cancelled"
    store.save(saved)

    # 新进程：目录还是那个目录，内存里什么都没有。
    reopened_store = SessionStore(tmp_path / "sessions")
    restored = reopened_store.latest()
    assert restored is not None and restored.id == saved.id
    assert restored.run_status == "cancelled"

    app = TrilobiteTui(
        _instance(tmp_path),
        client=FakeClient([]),
        store=reopened_store,
        session=restored,
    )

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            # 开屏即回放，不需要用户再敲 /resume。
            assert "上次的回答" in _assistant_text(app)
            assert "上次的问题" in _static_text(app)

    asyncio.run(body())
    assert app.session.id == saved.id


def test_tool_end_after_session_switch_lands_in_live_transcript(tmp_path: Path) -> None:
    """切会话会卸载旧工具卡；之后到达的 tool_end 必须落到新会话的实时组件树上。

    同源反例：另存一份"待回填卡片"列表时，切会话后列表里留下的是已卸载的组件，
    tool_end 把输出写进孤儿卡片 —— 界面上就是"工具输出凭空消失"。
    """

    class GatedClient(FakeClient):
        def __init__(self, events: list[dict]) -> None:
            super().__init__(events)
            self.gate = asyncio.Event()

        async def events(self, run_id: str, *, after_seq: int = 0):
            yield {"type": "running", "seq": 1}
            yield {"type": "tool_start", "name": "read_file", "input": {"path": "a.md"}, "seq": 2}
            await asyncio.wait_for(self.gate.wait(), timeout=10)
            yield {"type": "tool_end", "name": "read_file", "output": "切会话后的输出", "seq": 3}
            yield {"type": "done", "seq": 4}

    client = GatedClient([])
    app = _app(tmp_path, client)

    def card_texts() -> list[str]:
        return [_widget_text(widget) for widget in app.query(".tool-body")]

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "读文件"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: len(app.query(ToolCard)) == 1)

            stale_session = app.session.id
            app.query_one("#prompt", Input).value = "/new"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: app.session.id != stale_session)
            assert await _wait(pilot, lambda: len(app.query(ToolCard)) == 0)

            client.gate.set()
            # 输出落在新会话里新建的卡片上，而不是被写进已卸载的旧卡后消失。
            assert await _wait(pilot, lambda: "切会话后的输出" in card_texts())
            assert len(app.query(ToolCard)) == 1

    asyncio.run(body())



def test_prompt_is_inline_single_line_not_docked(tmp_path: Path) -> None:
    """输入行必须是**流内单行**（Claude Code 式），不是屏幕底部固定的方框。

    同源反例：``#prompt { dock: bottom }`` + ``Footer`` 把输入框钉在屏底，正文再长
    也在它上面滚 —— 用户明确不接受这种"底部固定方框"。这里锁死四件事：
    ① CSS 里没有 dock: bottom；② 输入行高 1 且不是 Screen 的直接子节点；
    ③ 正文超出一屏时确实发生过滚动（输入行是流的一部分，随流上滚）；
    ④ 无论内容多长，输入行都整行可见（不会被挤出滚动视口）。
    """

    app = _app(tmp_path, FakeClient([]))

    async def body() -> None:
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            prompt = app.query_one("#prompt", Input)
            row = app.query_one("#prompt-row", Horizontal)
            transcript = app.query_one("#transcript", VerticalScroll)

            assert "dock: bottom" not in TrilobiteTui.CSS
            assert prompt.region.height == 1
            assert row.region.height == 1
            assert prompt.region.y == row.region.y

            # 祖先链：#prompt → #prompt-row → #composer → #transcript → Screen
            chain = [str(node.id) for node in prompt.ancestors]
            assert chain[:3] == ["prompt-row", "composer", "transcript"]
            assert prompt not in transcript.screen.children
            # 正文流 / 弹性占位 / 输入区 都挂在滚动容器里（占位是短内容贴底用的）。
            assert [str(child.id) for child in transcript.children] == [
                "stream",
                "stream-filler",
                "composer",
            ]
            # 底部只剩一行状态栏。
            assert len(transcript.screen.children) == 2

            for index in range(40):
                await app._system_line(f"第 {index} 行")
            await _settle(pilot, app)
            # 内容超出一屏 → 滚动容器确实滚过（不是把输入行钉在屏底）。
            assert transcript.scroll_offset.y > 0
            # 输入行必须整行可见：不能被内容挤出滚动视口。
            assert prompt.region.height == 1
            assert prompt.region.bottom <= transcript.region.bottom
            assert prompt.region.bottom <= app.query_one("#status", Static).region.y

    asyncio.run(body())


def test_composer_sits_above_status_when_content_is_short(tmp_path: Path) -> None:
    """内容不足一屏时输入行贴状态栏正上方（下方不留大片空白）；超出一屏时随流上滚。

    同源反例：输入行跟着正文末尾走、下面空出七八行才到状态栏 —— 看着像界面没画完。
    """

    app = _app(tmp_path, FakeClient([]))

    async def body() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            prompt = app.query_one("#prompt", Input)
            status = app.query_one("#status", Static)
            transcript = app.query_one("#transcript", VerticalScroll)

            await _settle(pilot, app)
            # 短内容：输入行下沿紧贴状态栏顶端（差 ≤1 行），中间没有大片空白。
            assert abs(prompt.region.bottom - status.region.y) <= 1
            assert prompt.region.bottom <= transcript.region.bottom
            # 正文仍从顶部开始（占位只吸收剩余空间，没有把正文整体推下去）。
            assert app.query_one("#stream", Vertical).region.y < prompt.region.y

            for index in range(60):
                await app._system_line(f"长内容 {index}")
            await _settle(pilot, app)
            # 长内容：滚动过，输入行仍整行可见（贴着正文末尾，不是钉在屏底）。
            assert transcript.scroll_offset.y > 0
            assert prompt.region.height == 1
            assert prompt.region.bottom <= transcript.region.bottom
            assert prompt.region.bottom <= status.region.y

    asyncio.run(body())


def test_ctrl_d_quits_even_when_prompt_has_focus(tmp_path: Path) -> None:
    """Ctrl-D 必须能退出：非优先绑定会被 Input 吞掉（真机上表现为按键无效）。"""

    app = _app(tmp_path, FakeClient([]))

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            assert app.focused is not None and app.focused.id == "prompt"
            await pilot.press("ctrl+d")
            await pilot.pause()
            assert app.is_running is False

    asyncio.run(body())


def test_status_bar_keeps_state_and_drops_model_when_narrow() -> None:
    """窄屏优先保状态：先丢模型名，再丢上下文，状态/run/端口不丢。"""

    segments = status_segments(
        state="运行中",
        run_id="abcdef123456",
        port=52243,
        model="deepseek-v3.1-chat-extremely-long-model-name",
        context="上下文 42%",
    )
    wide = fit_status(segments, 118)
    assert "运行中" in wide and "deepseek" in wide and "上下文 42%" in wide

    # 78 列：先丢模型名，上下文还在。
    narrow = fit_status(segments, 78)
    assert "运行中" in narrow
    assert "端口 52243" in narrow
    assert "deepseek" not in narrow
    assert "上下文 42%" in narrow

    # 更窄才轮到上下文；状态 / run / 端口 三个字段仍完整。
    tighter = fit_status(segments, 40)
    assert "上下文" not in tighter
    assert "运行中" in tighter
    assert "run abcdef12" in tighter
    assert "端口 52243" in tighter

    # 极端窄屏也不许把状态字段裁掉。
    assert fit_status(segments, 10) == "运行中"


def test_status_bar_refits_on_resize(tmp_path: Path) -> None:
    """60 列窄屏：模型名被丢弃，状态 / run / 端口完整，且不许被省略号截断。"""

    app = _app(tmp_path, FakeClient([]))

    def status_text() -> str:
        return _widget_text(app.query_one("#status", Static))

    async def body() -> None:
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause()
            app._model = "deepseek/deepseek-v3.1-chat-extremely-long-model-name"
            app._context_percent = 42.0
            app._refresh_status()
            await pilot.pause()
            wide = status_text()
            assert "空闲" in wide and "端口 9" in wide
            assert "deepseek" in wide

            await pilot.resize_terminal(60, 24)
            assert await _wait(pilot, lambda: "deepseek" not in status_text())
            narrow = status_text()
            # 窄屏：模型名丢了，状态 / run / 端口 三个字段还在，且没被裁成省略号。
            assert "deepseek" not in narrow
            assert narrow.startswith("空闲")
            assert "无 run" in narrow
            assert "端口 9" in narrow
            assert "…" not in narrow
            assert app.size.width == 60

    asyncio.run(body())


def test_tool_card_title_is_single_line_with_duration_and_diff() -> None:
    """工具卡标题收成一行：``⏺ 名字 · 耗时 · +N/-M``，参数与正文都在展开体里。"""

    assert diff_counts('{"added": 3, "removed": 1}') == (3, 1)
    assert diff_counts("文件内容") is None

    class CardApp(App[None]):
        CSS = TrilobiteTui.CSS

        def compose(self):
            yield ToolCard("write_file", {"path": "a.py"})

    async def body() -> None:
        async with CardApp().run_test() as pilot:
            await pilot.pause()
            card = pilot.app.query_one(ToolCard)
            card.finish('{"added": 3, "removed": 1, "ok": true}')
            await pilot.pause()
            title = str(card.title)
            assert title.startswith("⏺ write_file · ")
            assert "+3/-1" in title
            assert "\n" not in title
            # 只保留左侧竖线：不再是 round 四边框。
            assert card.styles.border_left[0] not in ("", "none")
            assert card.styles.border_top[0] in ("", "none")
            # 参数与输出都在展开体里，不挤在标题上。
            assert "path=a.py" in _static_text(pilot.app)

    asyncio.run(body())


def test_running_turn_blocks_new_submit_without_clearing_input(tmp_path: Path) -> None:
    """运行中禁止提交新回合（不排队），但输入行可见、已输入文本不得被清空。"""

    class HangingClient(FakeClient):
        async def events(self, run_id: str, *, after_seq: int = 0):
            yield {"type": "running", "seq": 1}
            for _ in range(300):
                if self.cancelled:
                    yield {"type": "cancelled", "seq": 2}
                    return
                await asyncio.sleep(0.02)

    client = HangingClient([])
    app = _app(tmp_path, client)

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            prompt = app.query_one("#prompt", Input)
            prompt.value = "第一轮"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: app._run_id == "run-1")
            assert await _wait(pilot, lambda: app._busy)

            hint = app.query_one("#run-hint", Static)
            assert hint.styles.display == "block"
            assert "正在运行" in _widget_text(hint)
            # 输入行仍然只有 1 行高（提示行是它上面单独一行）。
            assert prompt.region.height == 1

            prompt.value = "第二轮"
            await pilot.press("enter")
            await pilot.pause()
            assert prompt.value == "第二轮"
            assert len(client.sent) == 1

            await pilot.press("ctrl+c")
            assert await _wait(pilot, lambda: not app._busy)
            assert hint.styles.display == "none"

    asyncio.run(body())
    assert len(client.sent) == 1


# ── 多行输入与粘贴（节点 d62221ca） ──────────────────────────────────────────
# 全部用 run_test + pilot 真按键注入（不是纯函数测试）：Shift+Enter / 反斜杠续行 /
# bracketed paste 都必须走组件自己的事件处理路径。


def test_shift_enter_inserts_newline_without_submit(tmp_path: Path) -> None:
    """Shift+Enter 只插换行、不提交；输入行仍是 1 行高（换行显示为 ↵）。

    同源反例：Shift+Enter 被当成 Enter 提交，第一行被当消息发出去、后半截留在输入行。
    """

    client = FakeClient([])
    app = _app(tmp_path, client)

    async def body() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            prompt = app.query_one("#prompt", Input)
            assert isinstance(prompt, MultilineInput)
            prompt.focus()

            await pilot.press("第", "一", "行")
            await pilot.press("shift+enter")
            await pilot.press("第", "二", "行")
            await pilot.pause()

            # 值里是行分隔符（提交时才还原成真换行），且没有任何提交发生。
            assert prompt.value == "第一行" + LINE_BREAK + "第二行"
            assert expand_line_breaks(prompt.value) == "第一行\n第二行"
            assert client.sent == []
            assert not app._busy
            # 单行内联外观不变：输入行 1 行高，换行用 ↵ 标记，不撑破布局。
            assert prompt.region.height == 1
            assert prompt.render_line(0).text.rstrip() == "第一行↵第二行"

            # 之后的 Enter 才提交，且正文两行完整。
            await pilot.press("enter")
            assert await _wait(pilot, lambda: len(client.sent) == 1)
            assert client.sent[0]["messages"][-1]["content"] == "第一行\n第二行"

    asyncio.run(body())
    assert len(client.sent) == 1


def test_backslash_enter_inserts_newline_and_drops_backslash(tmp_path: Path) -> None:
    """行尾反斜杠 + Enter：反斜杠换成换行、不提交，反斜杠本身不进正文。"""

    client = FakeClient([])
    app = _app(tmp_path, client)

    async def body() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            prompt = app.query_one("#prompt", Input)
            prompt.focus()

            await pilot.press("a")
            await pilot.press("backslash")
            assert prompt.value == "a\\"
            await pilot.press("enter")
            await pilot.press("b")
            await pilot.pause()

            assert prompt.value == "a" + LINE_BREAK + "b"
            assert "\\" not in prompt.value
            assert client.sent == []
            assert prompt.region.height == 1

            await pilot.press("enter")
            assert await _wait(pilot, lambda: len(client.sent) == 1)
            assert client.sent[0]["messages"][-1]["content"] == "a\nb"
            assert "\\" not in client.sent[0]["messages"][-1]["content"]

    asyncio.run(body())
    assert len(client.sent) == 1


def test_bracketed_paste_three_lines_submits_once_with_full_body(tmp_path: Path) -> None:
    """整段粘贴（Paste 事件）三行 → 一次 Enter 只产生 1 个 run / 1 条 user 消息。

    同源反例：textual 原生 ``Input._on_paste`` 只取 ``splitlines()[0]``，三行粘贴只剩
    第一行；或者按行拆成三次提交，一个粘贴变成三条消息、三个 run。
    """

    client = FakeClient([])
    app = _app(tmp_path, client)
    pasted = "第一行\n第二行\n第三行"

    async def body() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            prompt = app.query_one("#prompt", Input)
            prompt.focus()

            # 驱动层就是这么送的：把 Paste 事件投给聚焦的控件。
            prompt.post_message(events.Paste(pasted))
            await pilot.pause()

            # 三行全在同一个值里，且粘贴本身不提交。
            assert expand_line_breaks(prompt.value) == pasted
            assert client.sent == []
            assert prompt.region.height == 1

            await pilot.press("enter")
            assert await _wait(pilot, lambda: len(client.sent) == 1)
            await pilot.pause()

            # 1 个 run、1 条 user 消息，正文三行完整。
            assert len(client.sent) == 1
            assert client.sent[0]["messages"][-1]["content"] == pasted
            assert len(app.query(".user-msg")) == 1
            user_text = _widget_text(app.query(".user-msg").first())
            assert "第一行" in user_text and "第二行" in user_text and "第三行" in user_text
            # 会话落盘也是同一条三行正文（重开能读回）。
            assert app.session.last_user_text() == pasted
            # 输入行已清空、仍是 1 行高。
            assert prompt.value == ""
            assert prompt.region.height == 1

    asyncio.run(body())
    assert len(client.sent) == 1


def test_multiline_message_wraps_without_breaking_layout(tmp_path: Path) -> None:
    """多行正文发出后不撑破布局：输入行仍 1 行高，正文按行数占高、不横向溢出。"""

    client = FakeClient([])
    app = _app(tmp_path, client)

    async def body() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            prompt = app.query_one("#prompt", Input)
            prompt.focus()
            prompt.post_message(events.Paste("一\n二\n三\n四"))
            await pilot.pause()
            await pilot.press("enter")
            assert await _wait(pilot, lambda: len(client.sent) == 1)
            await _settle(pilot, app)

            assert prompt.region.height == 1
            assert prompt.region.bottom <= app.query_one("#status", Static).region.y
            message = app.query(".user-msg").first()
            # 4 行正文 + 用户消息上下留白：高度按行数增长，不横向溢出。
            assert message.region.height >= 4
            assert message.region.width <= app.size.width

    asyncio.run(body())



# ── 工作区（启动目录即项目） ────────────────────────────────────────────────


def _make_registry(data_root: Path, rows: list[tuple[str, str, str]]) -> None:
    """造一个只有 ``projects`` 表的登记库（与 Host 的 ``trilobite.db`` 同构）。"""
    import sqlite3

    data_root.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(data_root / "trilobite.db")
    try:
        connection.execute(
            "CREATE TABLE projects (id TEXT PRIMARY KEY, title TEXT, path TEXT, status TEXT)"
        )
        connection.executemany(
            "INSERT INTO projects (id, title, path, status) VALUES (?,?,?,'active')", rows
        )
        connection.commit()
    finally:
        connection.close()


def test_status_shows_registered_workspace(tmp_path: Path) -> None:
    """在已登记项目目录启动：``/status`` 显示工作区根与项目，启动横幅同样报出工作区。"""
    from tlb_agent.tui.workspace import workspace_binding

    project_root = tmp_path / "proj"
    project_root.mkdir()
    _make_registry(tmp_path, [("p-1", "示例项目", str(project_root))])
    binding = workspace_binding(project_root, tmp_path)

    client = FakeClient([])
    app = TrilobiteTui(
        _instance(tmp_path),
        client=client,
        store=SessionStore(tmp_path / "sessions"),
        workspace=binding,
    )

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            assert "工作区" in _static_text(app)
            app._run_command("/status")
            assert await _wait(
                pilot, lambda: "示例项目" in _static_text(app) and "p-1" in _static_text(app)
            )
            text = _static_text(app)
            assert str(project_root) in text
            # 已登记项目不该再出现「未在 Trilobite 登记」的提示
            assert "未在 Trilobite 登记" not in text

    asyncio.run(body())
    assert client.sent == []


def test_unregistered_workspace_prints_actionable_hint(tmp_path: Path) -> None:
    """未登记目录启动：一行可操作提示（带目录 + 怎么登记），不是「请先绑定项目」。"""
    from tlb_agent.tui.workspace import workspace_binding

    loose = tmp_path / "loose"
    loose.mkdir()
    _make_registry(tmp_path, [("p-1", "别的项目", str(tmp_path / "other"))])
    binding = workspace_binding(loose, tmp_path)
    assert binding.registered is False

    app = TrilobiteTui(
        _instance(tmp_path),
        client=FakeClient([]),
        store=SessionStore(tmp_path / "sessions"),
        workspace=binding,
    )

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            text = _static_text(app)
            assert str(loose) in text
            assert "未在 Trilobite 登记" in text
            assert "请先绑定项目" not in text
            app._run_command("/status")
            assert await _wait(pilot, lambda: "未登记" in _static_text(app))

    asyncio.run(body())


def test_project_picker_tells_how_to_use_terminal_workspace(tmp_path: Path) -> None:
    """服务端要求选项目时，终端给出 cd 后重开的可执行做法，而不是「只能回 GUI」。"""
    from tlb_agent.tui.workspace import workspace_binding

    loose = tmp_path / "loose"
    loose.mkdir()
    binding = workspace_binding(loose, tmp_path)
    app = TrilobiteTui(
        _instance(tmp_path),
        client=FakeClient(
            [
                {
                    "type": "project_selection_required",
                    "reason": "需要选择一个项目",
                    "projects": [{"id": "p-2", "title": "候选项目"}],
                },
                {"type": "done"},
            ]
        ),
        store=SessionStore(tmp_path / "sessions"),
        workspace=binding,
    )

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            prompt = app.query_one("#prompt", Input)
            prompt.value = "改一下项目里的文件"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: "候选项目" in _static_text(app))
            text = _static_text(app)
            assert str(loose) in text
            assert "scripts/tlb-tui" in text

    asyncio.run(body())
