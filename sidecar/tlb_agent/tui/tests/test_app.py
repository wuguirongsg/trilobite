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

from textual.widgets import Input, Markdown, Static

from tlb_agent.tui.app import ApprovalScreen, ToolCard, TrilobiteTui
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

    async def start_run(self, messages, *, conversation_id: str, turn_id: str = "") -> dict:
        self.sent.append({"messages": messages, "conversation_id": conversation_id, "turn_id": turn_id})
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

    async def user_memory(self) -> dict:
        return {"items": [], "count": 0}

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
            assert "read_file" in title and "path=a.md" in title
            assert "✓" in title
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
        async def start_run(self, messages, *, conversation_id: str, turn_id: str = "") -> dict:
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



def test_tool_cards_pair_by_name_and_tolerate_missing_start(tmp_path: Path) -> None:
    """工具卡配对：同名并行按后进先出配对，end 无 start 时兜底新建卡片。"""

    client = FakeClient(
        [
            {"type": "tool_start", "name": "read_file", "input": {"path": "a.md"}},
            {"type": "tool_start", "name": "read_file", "input": {"path": "b.md"}},
            {"type": "tool_end", "name": "read_file", "output": "B 的内容"},
            {"type": "tool_end", "name": "read_file", "output": "A 的内容"},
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
            # 挂载顺序 a → b → 兜底新卡；每个 end 落到自己那张卡上，不串位。
            assert body_texts() == ["A 的内容", "B 的内容", "没有 start 的输出"]
            assert len(app.query(ToolCard)) == 3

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
