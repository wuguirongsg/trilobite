"""render_ui 的技能正文渐进披露：工具常驻，完整排版规范按意图注入。

背景（2026-11-17 用户决策「按 C 修」）：`render_ui` 必须常驻——它是默认动作，藏进按需包
会让结构化回答退回纯文字（`test_a2ui_contract.test_render_ui_guidance_is_default_action`
记录过这个失败态）。但它附带的技能正文每轮都进 system prompt，纯问答轮也在付这份钱。

取舍：工具不动，载荷按需——常驻 `QUICKSTART.md` 速查，完整规范在
① 措辞命中界面意图 ② 显式 load_skill ③ 上一轮刚成功渲染过界面 时注入。
"""

from __future__ import annotations

import asyncio
import json

import pytest

from tlb_agent.a2ui import tools as a2ui_tools
from tlb_agent.a2ui.catalog import CATALOG_ID
from tlb_agent.a2ui.store import SurfaceStore
from tlb_agent.agents import research_agent as ra
from tlb_agent.skills_loader import load_skill_prompt, load_skill_quickstart

CONV = "conv-ui-progressive"
QUICK_MAX = 3000


@pytest.fixture(autouse=True)
def _clean():
    SurfaceStore.reset()
    ra._reset_explicit_skill_sessions()
    a2ui_tools._reset_ui_rendered_sessions()
    yield
    SurfaceStore.reset()
    ra._reset_explicit_skill_sessions()
    a2ui_tools._reset_ui_rendered_sessions()


def _body(user_text: str = "", session: str = CONV) -> str:
    candidates = asyncio.run(
        ra._forced_skill_candidates(["agent-generated-ui"], session, "", user_text)
    )
    assert candidates and candidates[0][0] == "agent-generated-ui"
    return candidates[0][1] or ""


# ── 速查本身 ──────────────────────────────────────────────────────────────


def test_quickstart_exists_and_is_much_smaller_than_full_body():
    quick = load_skill_quickstart("agent-generated-ui", "")
    full = load_skill_prompt("agent-generated-ui", "")

    assert quick and full
    assert len(quick) < QUICK_MAX, "常驻速查必须足够小，否则省不下上下文"
    assert len(quick) < len(full) * 0.4, "速查与全文的体积必须明显区分开"


def test_quickstart_keeps_the_default_action_rule():
    """速查必须自带触发规则：模型看不到全文时也不能退化成「只出文字」。"""
    quick = load_skill_quickstart("agent-generated-ui", "") or ""

    assert "默认动作" in quick
    assert "不要把界面里的条目再复述一遍" in quick
    assert "surface_id" in quick, "缺少原地更新规则会产生重复界面"
    assert "load_skill" in quick, "必须给出升级到完整规范的出口"


# ── 注入策略 ──────────────────────────────────────────────────────────────


def test_plain_question_gets_quickstart_only():
    body = _body("什么是幂等键")

    assert len(body) < QUICK_MAX, "无界面意图的轮次不该付完整规范的成本"
    assert body == load_skill_quickstart("agent-generated-ui", "")


def test_ui_intent_gets_full_body():
    body = _body("帮我把这三个方案做成对比表格")

    assert len(body) > QUICK_MAX, "命中界面意图时应给完整规范"


def test_explicit_load_skill_gets_full_body():
    ra._remember_explicit_skill(CONV, "agent-generated-ui")

    body = _body("接着改一下排版")

    assert body == load_skill_prompt("agent-generated-ui", "")


def test_render_ui_notes_session_and_next_turn_gets_full_body():
    """渲染过界面后的一轮要拿到全文（用户接着改排版时模型得有完整规范）。"""
    a2ui_tools.note_ui_rendered(CONV)

    assert len(_body("把标题改短一点")) > QUICK_MAX


def test_render_marker_is_consumed_once():
    """只消费一次：否则渲染过一次就每轮常驻全文，省下的上下文又还回去了。"""
    a2ui_tools.note_ui_rendered(CONV)

    assert a2ui_tools.consume_ui_rendered(CONV) is True
    assert a2ui_tools.consume_ui_rendered(CONV) is False
    assert len(_body("好的")) < QUICK_MAX


def test_missing_quickstart_falls_back_to_full_body(monkeypatch):
    """速查缺失时回退全文：「工具在手、用法缺席」是更坏的结果。"""
    monkeypatch.setattr(ra, "load_skill_quickstart", lambda *a, **k: None)

    body = _body("什么是幂等键")

    assert body == load_skill_prompt("agent-generated-ui", "")


def test_render_ui_success_actually_marks_the_session():
    tool = a2ui_tools.build_a2ui_tools(CONV)[0]
    result = json.loads(
        tool.invoke(
            {
                "surface_id": "mark-1",
                "summary": "标记测试",
                "messages": [
                    {"createSurface": {"surfaceId": "mark-1", "catalogId": CATALOG_ID}},
                    {
                        "updateComponents": {
                            "surfaceId": "mark-1",
                            "components": [
                                {
                                    "id": "root",
                                    "component": "Column",
                                    "props": {"children": ["t"], "gap": "m"},
                                },
                                {"id": "t", "component": "Text", "props": {"text": "你好"}},
                            ],
                        }
                    },
                ],
            }
        )
    )

    assert result.get("ok") is True, result
    assert a2ui_tools.consume_ui_rendered(CONV) is True


def test_failed_render_does_not_mark_the_session():
    tool = a2ui_tools.build_a2ui_tools(CONV)[0]
    result = json.loads(
        tool.invoke({"surface_id": "bad id!", "summary": "x", "messages": []})
    )

    assert result.get("ok") is False
    assert a2ui_tools.consume_ui_rendered(CONV) is False
