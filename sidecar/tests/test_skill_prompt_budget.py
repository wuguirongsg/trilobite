"""REQ-130：技能正文的确定性加载、会话级 LRU 与字符预算。

背景（实测缺陷）：
- `render_ui` 是无条件绑定的工具，但 `agent-generated-ui` 技能正文依赖
  `smart_load_skills` 的关键词评分 top-3。「新闻 / 任务总览 / 商品」这类最需要
  界面编排规则的说法评分为 0，于是「工具在手上、用法不在」，模型用半套知识生成、
  再撞 lint 门禁重试一轮。
- 技能正文拼进 system prompt，而上下文压缩只作用于消息历史
  （`_maybe_compress(messages, ...)`）。所以这层一旦跨轮累积就必须自带预算，
  否则历史可压缩、技能正文只增不减。
"""

from __future__ import annotations

import asyncio
import inspect

import pytest

from tlb_agent.agents import research_agent as ra


@pytest.fixture(autouse=True)
def _clean_sessions():
    ra._reset_explicit_skill_sessions()
    yield
    ra._reset_explicit_skill_sessions()


# ── 会话级 LRU ────────────────────────────────────────────────────────────


def test_explicit_skills_are_ordered_most_recent_first():
    ra._remember_explicit_skill("s1", "logic-reasoning")
    ra._remember_explicit_skill("s1", "deep-research")

    assert ra._explicit_skill_ids("s1") == ["deep-research", "logic-reasoning"]


def test_explicit_skills_lru_caps_three_per_session():
    for skill_id in ["a", "b", "c", "d"]:
        ra._remember_explicit_skill("s1", skill_id)

    # 最旧的 a 被淘汰，剩最近三个。
    assert ra._explicit_skill_ids("s1") == ["d", "c", "b"]


def test_explicit_skills_refresh_position_on_reuse():
    ra._remember_explicit_skill("s1", "a")
    ra._remember_explicit_skill("s1", "b")
    ra._remember_explicit_skill("s1", "a")  # 再用一次，应提到最新
    ra._remember_explicit_skill("s1", "c")
    ra._remember_explicit_skill("s1", "d")  # 触发淘汰，被淘汰的应是 b 而不是 a

    assert ra._explicit_skill_ids("s1") == ["d", "c", "a"]


def test_explicit_skill_sessions_are_isolated():
    ra._remember_explicit_skill("s1", "a")

    assert ra._explicit_skill_ids("s2") == []


def test_explicit_session_table_is_bounded():
    limit = ra._MAX_TRACKED_SKILL_SESSIONS
    for i in range(limit + 20):
        ra._remember_explicit_skill(f"s{i}", "a")

    assert len(ra._EXPLICIT_SKILL_SESSIONS) == limit


def test_empty_session_key_is_ignored():
    ra._remember_explicit_skill("", "a")

    assert ra._explicit_skill_ids("") == []
    assert not ra._EXPLICIT_SKILL_SESSIONS


def test_load_skill_tool_writes_session_memory():
    """load_skill 除了记本轮 ContextVar，还要写会话级 LRU。"""
    ra._set_request_tool_state(
        vault_path="", tier="full", session_key="conv-1"
    )

    ra.load_skill.func("logic-reasoning")

    assert ra._explicit_skill_ids("conv-1") == ["logic-reasoning"]


# ── 字符预算 ──────────────────────────────────────────────────────────────


def test_budget_skips_oversized_skill_instead_of_truncating():
    prompts = ["x" * 100]
    loaded = {"base"}
    oversized = "y" * (ra.SKILL_PROMPT_CHAR_BUDGET - 50)  # 放不进去

    used = ra._append_skill_prompts_within_budget(
        prompts, loaded, [("big", oversized)]
    )

    assert used == 100
    assert prompts == ["x" * 100], "超预算应整条跳过，不能截断正文"
    assert "big" not in loaded


def test_budget_keeps_later_skill_after_skip():
    prompts: list[str] = []
    loaded: set[str] = set()
    oversized = "y" * (ra.SKILL_PROMPT_CHAR_BUDGET + 1)

    used = ra._append_skill_prompts_within_budget(
        prompts, loaded, [("big", oversized), ("small", "z" * 10)]
    )

    assert used == 10
    assert loaded == {"small"}


def test_budget_does_not_duplicate_already_loaded_skill():
    prompts = ["x" * 10]
    loaded = {"agent-generated-ui"}

    used = ra._append_skill_prompts_within_budget(
        prompts, loaded, [("agent-generated-ui", "y" * 10)]
    )

    assert used == 10
    assert prompts == ["x" * 10]


def test_budget_ignores_missing_body():
    prompts: list[str] = []
    loaded: set[str] = set()

    used = ra._append_skill_prompts_within_budget(
        prompts, loaded, [("ghost", None)]
    )

    assert used == 0
    assert loaded == set()


# ── 强制候选：不受关键词评分影响 ──────────────────────────────────────────


def test_forced_candidates_always_include_agent_generated_ui():
    candidates = asyncio.run(
        ra._forced_skill_candidates(["agent-generated-ui", "deep-research"], "", "")
    )

    assert candidates, "render_ui 绑定后必须给出技能正文候选"
    assert candidates[0][0] == "agent-generated-ui"
    assert candidates[0][1], "内置技能正文应能读到"


def test_forced_candidates_respect_enabled_skills():
    candidates = asyncio.run(ra._forced_skill_candidates(["deep-research"], "", ""))

    assert all(skill_id != "agent-generated-ui" for skill_id, _ in candidates)


def test_forced_candidates_put_a2ui_before_explicit():
    ra._remember_explicit_skill("s1", "logic-reasoning")

    candidates = asyncio.run(
        ra._forced_skill_candidates(
            ["agent-generated-ui", "logic-reasoning"], "s1", ""
        )
    )

    assert [skill_id for skill_id, _ in candidates] == [
        "agent-generated-ui",
        "logic-reasoning",
    ]


# ── tiny 档豁免 ───────────────────────────────────────────────────────────


def test_tiny_tier_does_not_read_explicit_skill_memory():
    """tiny 档不注入任何技能（连目录都不给），也不该被会话记忆污染。

    断言的是代码结构：候选组装只发生在技能加载的 `else` 分支里。若有人把它挪到
    tiny 分支之前，这条先红——行为层面「tiny 不注入技能」由该分支保证。
    """
    source = inspect.getsource(ra._run_chat_stream_body)
    tiny_marker = 'auto_skill_prompts, skill_catalog, auto_loaded_ids = [], "", set()'

    tiny_at = source.index(tiny_marker)
    else_at = source.index("else:", tiny_at)
    candidate_at = source.index("_forced_skill_candidates(", else_at)

    assert else_at < candidate_at
