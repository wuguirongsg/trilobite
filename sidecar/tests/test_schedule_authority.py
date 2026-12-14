"""日程授权范围的审批接线：auto 档下「可撤回写入」不必再逐项问，其余照旧。

这组断言就是「日程能不能自己动手」的契约。它放宽的只有一件事——用户显式授权
的日程，在目标可撤回（存草稿这类）时不必等审查器；发布、群发、下单、付款、删除
一条都没放宽，非日程会话也一个字没变。
"""

from __future__ import annotations

import asyncio

import pytest

from tlb_agent.core import approval, approval_rules, browser_element_memo
from tlb_agent.core.agent_schedule import authority


@pytest.fixture(autouse=True)
def _clean_state():
    browser_element_memo.reset()
    authority.reset_cache()
    yield
    browser_element_memo.reset()
    authority.reset_cache()


def _inventory(name: str, ref: int = 3, url: str = "https://mp.weixin.qq.com/edit") -> dict:
    return {"url": url, "elements": [{"ref": ref, "role": "button", "name": name}]}


def _patch_schedule(monkeypatch, *, autonomy: str = "auto", actions: list[str] | None = None) -> None:
    """把 store 换成一个只有 s1 的假实现，其余 id 一律查不到。"""
    row = {"autonomy": autonomy, "allowed_actions": actions if actions is not None else []}

    class _Store:
        def get(self, schedule_id: str):
            return row if schedule_id == "s1" else None

    monkeypatch.setattr(
        "tlb_agent.core.agent_schedule.store.get_schedule_store", lambda: _Store()
    )


# ---------- 元素名记忆 ----------


def test_memo_remembers_element_name():
    browser_element_memo.remember(_inventory("保存草稿"))
    assert browser_element_memo.lookup(3) == "保存草稿"


def test_memo_forgets_other_refs():
    browser_element_memo.remember(_inventory("保存草稿", ref=3))
    assert browser_element_memo.lookup(4) == ""


def test_memo_expires(monkeypatch):
    clock = {"now": 1000.0}
    monkeypatch.setattr(browser_element_memo.time, "monotonic", lambda: clock["now"])
    browser_element_memo.remember(_inventory("保存草稿"))
    clock["now"] += browser_element_memo.MEMO_TTL_SECONDS + 1
    assert browser_element_memo.lookup(3) == ""


def test_memo_drops_stale_refs_when_page_changes():
    browser_element_memo.remember(_inventory("保存草稿", ref=3, url="https://a.example"))
    browser_element_memo.remember({"url": "https://b.example", "elements": [{"ref": 9, "name": "发布"}]})
    assert browser_element_memo.lookup(3) == ""
    assert browser_element_memo.lookup(9) == "发布"


def test_memo_ignores_malformed_payload():
    browser_element_memo.remember(_inventory("保存草稿"))
    browser_element_memo.remember({"elements": "not-a-list"})
    browser_element_memo.remember(None)
    # 结构不认识时保持上一次的记忆，不把已知信息也抹掉
    assert browser_element_memo.lookup(3) == "保存草稿"


# ---------- 可撤回 / 不可逆的确定性分类 ----------


@pytest.mark.parametrize("name", ["保存草稿", "存草稿", "加入草稿箱", "暂存", "Save draft"])
def test_draft_targets_are_recoverable(name):
    browser_element_memo.remember(_inventory(name))
    assert approval_rules.recoverable_intent("browser_act", {"action": "click", "ref": 3})


@pytest.mark.parametrize("name", ["发布", "群发", "提交订单", "确认支付", "删除"])
def test_irreversible_targets_are_not_recoverable(name):
    browser_element_memo.remember(_inventory(name))
    assert approval_rules.recoverable_intent("browser_act", {"action": "click", "ref": 3}) is None


def test_publish_wording_wins_over_draft_wording():
    browser_element_memo.remember(_inventory("保存并发布"))
    assert approval_rules.recoverable_intent("browser_act", {"action": "click", "ref": 3}) is None


def test_unknown_target_stays_unknown():
    """查不到元素名时必须是「不知道」，不能默认成可撤回。"""
    assert approval_rules.recoverable_intent("browser_act", {"action": "click", "ref": 3}) is None


@pytest.mark.parametrize("action", ["eval", "upload", "navigate", "read"])
def test_only_click_and_type_can_be_recoverable(action):
    browser_element_memo.remember(_inventory("保存草稿"))
    assert approval_rules.recoverable_intent("browser_act", {"action": action, "ref": 3}) is None


def test_other_tools_are_never_recoverable():
    browser_element_memo.remember(_inventory("保存草稿"))
    assert approval_rules.recoverable_intent(
        "curl_fetch", {"url": "https://x", "extra_args": "-X POST -d a=1"}
    ) is None


def test_click_still_needs_approval_on_its_own():
    """分类只是信号：assess 的结论不变，默认仍然要审。"""
    browser_element_memo.remember(_inventory("保存草稿"))
    assert approval_rules.assess("browser_act", {"action": "click", "ref": 3})[0] is True


# ---------- 授权范围解析 ----------


def test_non_schedule_session_has_no_scope():
    assert authority.scope_for_session("conv-123") is None


def test_auto_grants_default_recoverable_actions(monkeypatch):
    _patch_schedule(monkeypatch)
    scope = authority.scope_for_session("companion:schedule:s1")
    assert scope is not None
    assert scope.allows("browser.click")
    assert scope.allows("browser.type")


def test_ask_autonomy_grants_nothing(monkeypatch):
    _patch_schedule(monkeypatch, autonomy="ask")
    assert authority.scope_for_session("companion:schedule:s1") is None


def test_notify_only_grants_nothing(monkeypatch):
    _patch_schedule(monkeypatch, autonomy="notify_only")
    assert authority.scope_for_session("companion:schedule:s1") is None


def test_declared_allowlist_is_honoured(monkeypatch):
    _patch_schedule(monkeypatch, actions=["browser.click"])
    scope = authority.scope_for_session("companion:schedule:s1")
    assert scope is not None
    assert scope.allows("browser.click")
    assert not scope.allows("browser.type")


def test_unknown_action_names_grant_nothing(monkeypatch):
    """模型自造动作名不该换来任何权限，哪怕写得很像权限。"""
    _patch_schedule(monkeypatch, actions=["publish", "order.submit"])
    scope = authority.scope_for_session("companion:schedule:s1")
    assert scope is not None
    assert scope.actions == ()
    assert not scope.allows("publish")
    assert not scope.allows("browser.click")


def test_scope_cache_is_per_session(monkeypatch):
    _patch_schedule(monkeypatch)
    first = authority.scope_for_session("companion:schedule:s1")
    again = authority.scope_for_session("companion:schedule:s1")
    assert first is again


# ---------- approval.decide 的接线 ----------


def _decide(tool: str, args: dict, session_id: str):
    return asyncio.run(
        approval.decide(tool, args, session_id=session_id, user_intent="把稿子存进公众号草稿箱")
    )


def test_auto_schedule_allows_recoverable_click(monkeypatch):
    _patch_schedule(monkeypatch)
    browser_element_memo.remember(_inventory("保存草稿"))
    token = approval.bind_mode("user")
    try:
        decision = _decide("browser_act", {"action": "click", "ref": 3}, "companion:schedule:s1")
    finally:
        approval.reset_mode(token)
    assert decision.approved is True
    assert decision.source == "schedule_scope"
    assert "保存草稿" in decision.reason


def test_auto_schedule_never_lets_publish_through(monkeypatch):
    _patch_schedule(monkeypatch)
    browser_element_memo.remember(_inventory("发布"))
    calls: list[str] = []

    async def _deny(tool_name, args, *, session_id="", user_intent=""):
        calls.append(tool_name)
        return approval.ApprovalDecision("deny", "对外发布不可自动执行", "reviewer")

    monkeypatch.setattr("tlb_agent.core.approval_reviewer.review_request", _deny)
    token = approval.bind_mode("auto_review")
    try:
        decision = _decide("browser_act", {"action": "click", "ref": 3}, "companion:schedule:s1")
    finally:
        approval.reset_mode(token)
    assert decision.approved is False
    assert calls, "不可逆动作应当仍然交给审查器，而不是被日程授权吞掉"


def test_ask_schedule_keeps_old_behaviour(monkeypatch):
    _patch_schedule(monkeypatch, autonomy="ask")
    browser_element_memo.remember(_inventory("保存草稿"))
    token = approval.bind_mode("user")
    try:
        decision = _decide("browser_act", {"action": "click", "ref": 3}, "companion:schedule:s1")
    finally:
        approval.reset_mode(token)
    assert decision.kind == "ask_user"


def test_ordinary_conversation_is_unaffected(monkeypatch):
    _patch_schedule(monkeypatch)
    browser_element_memo.remember(_inventory("保存草稿"))
    token = approval.bind_mode("user")
    try:
        decision = _decide("browser_act", {"action": "click", "ref": 3}, "conv-ordinary")
    finally:
        approval.reset_mode(token)
    assert decision.kind == "ask_user"


def test_hard_boundary_still_wins(monkeypatch):
    """日程授权排在硬边界之后：凭据读取这类动作任何档位都不放行。"""
    _patch_schedule(monkeypatch)
    token = approval.bind_mode("full")
    try:
        decision = _decide(
            "shell_exec", {"command": "security find-generic-password -w"}, "companion:schedule:s1"
        )
    finally:
        approval.reset_mode(token)
    assert decision.approved is False
    assert decision.source == "hard_boundary"
