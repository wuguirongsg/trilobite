"""命令清单、``/`` 补全、``/model``、``/setting`` 与工具卡间距。

这些用例守的是本批改动的几条硬约束：

- 命令名只有 ``commands.COMMANDS`` 一处定义（分派与 ``/help`` 都从它生成）；
- ``/`` 弹候选、删斜杠或打空格即关，且不改变「单行内联输入」的形态；
- ``/model`` 选中后随每轮 ``/chat/runs`` 下发 ``llm_override``，且清单里不出现密钥；
- ``/setting`` 落 ``<数据根>/tui/settings.json``，重启读回；
- 工具卡 ``margin`` 为 0（相邻卡之间不留空行），且没有 ``dock: bottom`` 回归。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from textual.containers import VerticalScroll
from textual.widgets import Input, Static

from tlb_agent.tui.app import CSS, ToolCard, TrilobiteTui
from tlb_agent.tui.commands import COMMANDS, candidates, help_text, lookup
from tlb_agent.tui.instance import Instance
from tlb_agent.tui.sessions import SessionStore
from tlb_agent.tui.settings import load_settings, settings_path

from .test_app import FakeClient, _static_text, _wait


def _instance(tmp_path: Path) -> Instance:
    return Instance(base_url="http://127.0.0.1:9", port=9, source="test", data_root=tmp_path, instance_id="test")


def _app(tmp_path: Path, client=None) -> TrilobiteTui:
    return TrilobiteTui(_instance(tmp_path), client=client or FakeClient([]), store=SessionStore(tmp_path / "sessions"))


def _menu(app: TrilobiteTui) -> Static:
    return app.query_one("#cmd-menu", Static)


def _menu_visible(app: TrilobiteTui) -> bool:
    return _menu(app).styles.display != "none"


# ── 命令清单单一来源 ────────────────────────────────────────────────────────


def test_commands_single_source() -> None:
    """帮助正文、分派、别名都出自 ``COMMANDS``；app.py 里不再有第二份清单。"""
    text = help_text()
    for command in COMMANDS:
        assert command.label in text, command.name
        assert command.description in text, command.name
        assert lookup(command.name) is command
        for alias in command.aliases:
            assert lookup(alias) is command

    # 「命令名 → 处理函数」的表只应存在于 commands.py：app.py 里不该再有分派字典，
    # 也不该再抄一份帮助正文（旧实现是一串 ``"/help            显示本帮助\n"`` 字面量）。
    source = Path(__file__).resolve().parents[1].joinpath("app.py").read_text(encoding="utf-8")
    assert "handlers = {" not in source
    assert '"/help ' not in source
    assert "lookup(token)" in source


def test_every_command_handler_exists() -> None:
    """清单里的 handler 名字必须真的在 App 上（否则 /help 里有、点了报"未实现"）。"""
    missing = [c.handler for c in COMMANDS if not callable(getattr(TrilobiteTui, c.handler, None))]
    assert missing == []


def test_candidates_trigger_rules() -> None:
    """补全的触发规则：以 / 开头且无空格；删斜杠/打空格立刻关闭。"""
    assert [c.name for c in candidates("/")] == [c.name for c in COMMANDS]
    assert [c.name for c in candidates("/mod")] == ["model"]
    assert candidates("/model x") == []      # 开始写参数 → 关
    assert candidates("") == []              # 删掉斜杠 → 关
    assert candidates("你好") == []
    # 别名也能命中（/q → quit）
    assert [c.name for c in candidates("/q")] == ["quit"]


# ── `/` 候选菜单 ────────────────────────────────────────────────────────────


def test_slash_menu_opens_and_closes_with_input(tmp_path: Path) -> None:
    app = _app(tmp_path)

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            prompt = app.query_one("#prompt", Input)
            assert not _menu_visible(app)

            prompt.value = "/"
            await pilot.pause()
            assert _menu_visible(app)
            assert "/help" in _static_text(app)
            # 输入行形态不变：仍是单行、无边框、没有 dock。
            assert prompt.region.height == 1
            assert str(app.query_one("#composer").styles.dock) == "none"
            assert app.query_one("#prompt-row").styles.border_top[0] in ("", "none", "hidden")

            # 退格删掉斜杠 → 候选消失
            prompt.value = ""
            await pilot.pause()
            assert not _menu_visible(app)

            # 打空格（开始写参数）→ 候选消失
            prompt.value = "/model"
            await pilot.pause()
            assert _menu_visible(app)
            prompt.value = "/model deep"
            await pilot.pause()
            assert not _menu_visible(app)

    asyncio.run(body())


def test_slash_menu_enter_runs_and_escape_closes(tmp_path: Path) -> None:
    app = _app(tmp_path)

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            prompt = app.query_one("#prompt", Input)

            # 只补全不执行：/resume 要参数，Enter 把 "/resume " 填进输入行、菜单关闭。
            prompt.value = "/resu"
            await pilot.pause()
            assert _menu_visible(app)
            await pilot.press("enter")
            await pilot.pause()
            assert prompt.value == "/resume "
            assert not _menu_visible(app)

            # Enter 执行：/mod → /model，输出模型清单
            prompt.value = "/mod"
            await pilot.pause()
            await pilot.press("enter")
            assert await _wait(pilot, lambda: "当前：" in _static_text(app))

            # Esc 关闭候选，输入行里的字留着
            prompt.value = "/se"
            await pilot.pause()
            assert _menu_visible(app)
            await pilot.press("escape")
            await pilot.pause()
            assert not _menu_visible(app)
            assert prompt.value == "/se"

            # ↓ 移动高亮：/ 全清单里第 2 项是 /new
            prompt.value = "/"
            await pilot.pause()
            await pilot.press("down")
            await pilot.pause()
            assert app._cmd_index == 1

    asyncio.run(body())


# ── `/model` ────────────────────────────────────────────────────────────────


def _write_profiles(tmp_path: Path) -> None:
    (tmp_path / "config.json").write_text(
        json.dumps(
            {
                "llm_profiles": {
                    "deepseek": {"deepseek-flash": {"model": "deepseek-flash", "base_url": "https://api.deepseek.com"}},
                    "glm": {"glm-5.3-flash": {"model": "glm-5.3-flash"}},
                },
                # 故意放一个像密钥的字段：/model 清单与落盘都绝不能带出来。
                "llm": {"api_key": "sk-should-never-appear"},
            }
        ),
        encoding="utf-8",
    )


def test_model_selection_sends_llm_override(tmp_path: Path) -> None:
    _write_profiles(tmp_path)
    client = FakeClient([{"type": "token", "content": "好"}, {"type": "done"}])
    app = _app(tmp_path, client)

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            # 清单：deepseek/deepseek-flash(1) · glm/glm-5.3-flash(2)
            app.query_one("#prompt", Input).value = "/model 2"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: "本会话模型 → glm/glm-5.3-flash" in _static_text(app))
            assert app.session.llm_override == {
                "provider": "glm",
                "model": "glm-5.3-flash",
                "baseUrl": None,
            }

            # /status 显示当前模型
            app.query_one("#prompt", Input).value = "/status"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: "模型：glm/glm-5.3-flash（本会话）" in _static_text(app))

            # 下一轮请求带上 override
            app.query_one("#prompt", Input).value = "继续"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: bool(client.sent))
            assert client.sent[0]["llm_override"] == app.session.llm_override

            # 落盘（会话文件里记得住）
            saved = SessionStore(tmp_path / "sessions").load(app.session.id)
            assert saved.llm_override == app.session.llm_override

            # 任何界面文本都不该出现密钥
            assert "sk-should-never-appear" not in _static_text(app)

    asyncio.run(body())
    assert "sk-should-never-appear" not in settings_path(tmp_path).read_text(encoding="utf-8")


def test_model_default_resets_override(tmp_path: Path) -> None:
    _write_profiles(tmp_path)
    client = FakeClient([{"type": "done"}])
    app = _app(tmp_path, client)

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "/model deepseek/deepseek-flash"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: app.session.llm_override is not None)
            app.query_one("#prompt", Input).value = "/model default"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: app.session.llm_override is None)
            # 恢复全局后不再显示上一轮的模型名（否则 /status 会出现「glm（全局）」这种自相矛盾）
            app.query_one("#prompt", Input).value = "/status"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: "模型：全局配置" in _static_text(app))

            app.query_one("#prompt", Input).value = "继续"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: bool(client.sent))
            # 未选模型时不下发 override（服务端用全局配置）
            assert client.sent[0]["llm_override"] is None

    asyncio.run(body())


def test_model_catalog_falls_back_to_env(tmp_path: Path, monkeypatch) -> None:
    """config.json 缺失时退化为 TLB_LLM_*，并允许手输 provider/model。"""
    monkeypatch.setenv("TLB_LLM_PROVIDER", "openai")
    monkeypatch.setenv("TLB_LLM_MODEL", "gpt-5.5")
    monkeypatch.setenv("TLB_LLM_BASE_URL", "https://api.openai.com/v1")
    app = _app(tmp_path)

    catalog = app._model_catalog()
    assert catalog == [{"provider": "openai", "model": "gpt-5.5", "base_url": "https://api.openai.com/v1"}]
    assert app._pick_model(catalog, "gpt-5.5")["provider"] == "openai"
    # 手输兜底
    assert app._pick_model(catalog, "kimi/kimi-k2.6") == {"provider": "kimi", "model": "kimi-k2.6", "base_url": ""}


# ── `/setting` ──────────────────────────────────────────────────────────────


def test_setting_theme_persists_and_is_read_back(tmp_path: Path) -> None:
    app = _app(tmp_path)

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            assert app.settings.theme == ""
            app.query_one("#prompt", Input).value = "/setting theme 3"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: bool(app.settings.theme))
            chosen = app.settings.theme
            assert app.theme == chosen

            payload = json.loads(settings_path(tmp_path).read_text(encoding="utf-8"))
            assert payload["theme"] == chosen
            # 设置文件里只有界面偏好，没有任何密钥字段
            assert set(payload) == {"theme", "show_thoughts", "model"}

    asyncio.run(body())

    # 重开：从 settings.json 读回并应用
    reopened = _app(tmp_path)
    assert reopened.settings.theme == load_settings(tmp_path).theme

    async def reopen_body() -> None:
        async with reopened.run_test() as pilot:
            await pilot.pause()
            assert reopened.theme == reopened.settings.theme

    asyncio.run(reopen_body())


def test_setting_thoughts_toggles_and_persists(tmp_path: Path) -> None:
    app = _app(tmp_path)

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            assert app.settings.show_thoughts is True
            app.query_one("#prompt", Input).value = "/setting thoughts off"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: app.settings.show_thoughts is False)
            assert json.loads(settings_path(tmp_path).read_text(encoding="utf-8"))["show_thoughts"] is False

    asyncio.run(body())


def test_setting_lists_items(tmp_path: Path) -> None:
    app = _app(tmp_path)

    async def body() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "/setting"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: "thoughts" in _static_text(app))
            text = _static_text(app)
            assert "model" in text and "theme" in text

    asyncio.run(body())


# ── 工具卡间距 ──────────────────────────────────────────────────────────────


def test_tool_card_margin_is_zero(tmp_path: Path) -> None:
    """两张相邻工具卡之间不能有空行：margin 四边全 0，且不动左边细线。"""
    client = FakeClient(
        [
            {"type": "tool_start", "name": "read_file", "input": {"path": "a.md"}},
            {"type": "tool_end", "name": "read_file", "output": "内容 A"},
            {"type": "tool_start", "name": "list_dir", "input": {"path": "."}},
            {"type": "tool_end", "name": "list_dir", "output": "内容 B"},
            {"type": "done"},
        ]
    )
    app = _app(tmp_path, client)

    async def body() -> None:
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "看两个文件"
            await pilot.press("enter")
            assert await _wait(pilot, lambda: len(app.query(ToolCard)) == 2)
            cards = list(app.query(ToolCard))
            for card in cards:
                margin = card.styles.margin
                assert (margin.top, margin.right, margin.bottom, margin.left) == (0, 0, 0, 0)
                # 左边细线保留（不是四边框）
                assert card.styles.border_left[0] == "solid"
                assert card.styles.border_top[0] in ("", "none", "hidden")
            # 两张卡在版面上紧邻：后一张的上沿 == 前一张的下沿
            first, second = cards[0].region, cards[1].region
            assert second.y == first.y + first.height

    asyncio.run(body())


def test_css_has_no_docked_composer(tmp_path: Path) -> None:
    """红线：输入区不得重新 dock: bottom，也不得加边框。"""
    assert "dock: bottom" not in CSS
    app = _app(tmp_path)

    async def body() -> None:
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            composer = app.query_one("#composer")
            assert str(composer.styles.dock) == "none"
            prompt = app.query_one("#prompt", Input)
            assert prompt.styles.border_top[0] in ("", "none", "hidden")
            assert prompt.region.height == 1
            # 输入区随流滚动（在 #transcript 里），不是固定底栏
            assert app.query_one("#transcript", VerticalScroll) is not None
            assert composer.parent is not None

    asyncio.run(body())
