"""宏观判官的边界：只装外部痕迹、越界动作降级、过程型目标不判完成。

These tests exist because every one of the three boundaries is easy to break
later by accident and impossible to notice by reading code:

- 把 ``reason`` / ``public_update`` 塞回输入 → 判官变复述器（F3 换皮）
- 放宽动作白名单 → 判官能动 ``success_signal``，等于移动终点线
- 用 ``success_signal`` 判完成 → 过程型目标永远输出无信息结论
"""
from __future__ import annotations

import pytest

from tlb_agent.core.companion_goals import DEFAULT_GOAL_ID, CompanionGoalStore
from tlb_agent.core.companion_judge import (
    ACTION_WHITELIST,
    HUMAN_ONLY,
    JudgeReport,
    JudgeStore,
    JudgeVerdict,
    collect_facts,
    render_payload,
    sanitize,
    should_judge,
)


def _store(tmp_path) -> CompanionGoalStore:
    return CompanionGoalStore(tmp_path / "runs.db")


def _facts(store) -> dict:
    return collect_facts(store)


# ------------------------------------------------------------ 输入只装外部痕迹

def test_facts_never_include_self_narration(tmp_path):
    """B 自己写的 reason / public_update 不得出现在判官输入里。"""
    store = _store(tmp_path)
    store.save_user(statement="做 TUI 界面", success_signal="终端可运行主智能体",
                    priority=1, start_enabled=True)
    goal = next(g for g in store.snapshot()["goals"] if g["statement"] == "做 TUI 界面")
    with store.connect() as conn:
        conn.execute("UPDATE companion_goals SET reason=? WHERE goal_id=?",
                     ("我已经完成了大部分工作，正在收尾", goal["goal_id"]))

    payload = render_payload(_facts(store))

    assert "我已经完成了大部分工作" not in payload, "自述混进了判官输入"
    # 声明与 success_signal 是用户写的目标定义，可以进；自我评价不可以
    assert "做 TUI 界面" in payload


def test_facts_carry_structural_signals_for_detail_judgement(tmp_path):
    """「是否陷在细节」要有硬信号：深度分布、改写次数、完成/取消比。"""
    store = _store(tmp_path)
    store.save_user(statement="目标", success_signal="标准", priority=1, start_enabled=True)
    goal = next(g for g in store.snapshot()["goals"] if g["statement"] == "目标")

    facts = _facts(store)
    item = next(g for g in facts["goals"] if g["goal_id"] == goal["goal_id"])

    assert "max_depth" in item["nodes"]
    assert "completed_recent" in item["nodes"]
    assert "cancelled" in item["nodes"]
    assert "plan_rewrites" in item["activity"]
    assert "cost" in item


def test_unsettled_cost_is_not_rendered_as_free(tmp_path):
    """未结算要显式标注，否则模型会把「没记账」读成「没花钱」。

    直接构造 facts：空库不会自然产生「有 runs 但 measured_runs=0」这种形状，
    而这正是真实的缺口（record_cost 上线前的历史 run）。
    """
    facts = {"goals": [{
        "goal_id": "g1", "statement": "目标", "priority": 1, "status": "active",
        "state": "stalled", "waiting_for": "working", "since_progress_seconds": 9999,
        "is_current": True,
        "cost": {"runs": 105, "model_calls": 0, "input_tokens": 0, "measured_runs": 0},
        "nodes": {"total": 2, "max_depth": 1, "completed_recent": 0, "cancelled": 0,
                  "by_status": {}},
        "activity": {"plan_rewrites": 3, "cycles": 5, "pauses": 0},
    }], "evidence_ids": ["g1#cost"], "collected_at": 0, "window_seconds": 1}

    payload = render_payload(facts)

    assert "未结算" in payload
    # 明确不是「没花钱」：已结算轮为 0 时必须带提示
    assert "已结算轮=0" in payload


# ------------------------------------------------------------ 动作白名单

def test_whitelist_excludes_definition_changes():
    """改声明 / 改验收 / 宣告完成永远不在白名单，只能提修订给用户。"""
    assert ACTION_WHITELIST.isdisjoint(HUMAN_ONLY)
    for forbidden in HUMAN_ONLY:
        assert forbidden not in ACTION_WHITELIST


def test_out_of_whitelist_action_is_downgraded(tmp_path):
    """模型若输出人类专属动作，必须降级为「只报告不动手」。"""
    store = _store(tmp_path)
    store.save_user(statement="目标", success_signal="标准", priority=1, start_enabled=True)
    facts = _facts(store)
    gid = facts["goals"][0]["goal_id"]
    report = JudgeReport(overall="测试", verdicts=[
        JudgeVerdict(goal_id=gid, verdict="drifting", reason="偏了",
                     evidence_refs=[f"{gid}#cost"], action="edit_success_signal"),
    ])

    cleaned = sanitize(report, facts)

    assert cleaned.verdicts[0].action == "none"
    assert cleaned.verdicts[0].action_arg is None


def test_reprioritize_is_clamped(tmp_path):
    """一次判决不能把排序掀翻。"""
    store = _store(tmp_path)
    store.save_user(statement="目标", success_signal="标准", priority=1, start_enabled=True)
    facts = _facts(store)
    gid = facts["goals"][0]["goal_id"]
    report = JudgeReport(overall="测试", verdicts=[
        JudgeVerdict(goal_id=gid, verdict="misranked", reason="该提优先级",
                     evidence_refs=[f"{gid}#priority"], action="reprioritize", action_arg=999),
    ])

    cleaned = sanitize(report, facts)

    assert cleaned.verdicts[0].action == "reprioritize"
    assert cleaned.verdicts[0].action_arg == 3


def test_verdict_without_verifiable_evidence_is_dropped(tmp_path):
    """依据不可核实的判决不收——否则判决书无法复核。"""
    store = _store(tmp_path)
    store.save_user(statement="目标", success_signal="标准", priority=1, start_enabled=True)
    facts = _facts(store)
    gid = facts["goals"][0]["goal_id"]
    report = JudgeReport(overall="测试", verdicts=[
        JudgeVerdict(goal_id=gid, verdict="drifting", reason="我觉得偏了",
                     evidence_refs=["不存在的依据"], action="flag_drift"),
        JudgeVerdict(goal_id=gid, verdict="over_cost", reason="成本高",
                     evidence_refs=[f"{gid}#cost"], action="request_evidence"),
    ])

    cleaned = sanitize(report, facts)

    assert len(cleaned.verdicts) == 1
    assert cleaned.verdicts[0].verdict == "over_cost"


def test_unknown_goal_verdict_is_dropped(tmp_path):
    """判官不能对不存在的目标下判决。"""
    store = _store(tmp_path)
    store.save_user(statement="目标", success_signal="标准", priority=1, start_enabled=True)
    facts = _facts(store)
    report = JudgeReport(overall="测试", verdicts=[
        JudgeVerdict(goal_id="ghost-goal", verdict="drifting", reason="凭空",
                     evidence_refs=["ghost-goal#cost"], action="none"),
    ])

    assert sanitize(report, facts).verdicts == []


# ------------------------------------------------------------ 触发闸门

def test_legal_wait_never_triggers_judge(tmp_path):
    """正常运行不打扰判官：全部合法等待时不出庭。"""
    facts = {"goals": [{"state": "legal_wait", "status": "active"}]}
    assert should_judge(facts, last_report_at=None) == (False, "all_legal_wait")


def test_stalled_triggers_judge(tmp_path):
    facts = {"goals": [{"state": "stalled", "status": "active", "cost": {}, "nodes": {}}]}
    assert should_judge(facts, last_report_at=None) == (True, "stalled")


def test_cost_without_progress_triggers_judge(tmp_path):
    """烧钱不办事要出庭，即使还没判到 stalled。"""
    facts = {"goals": [{
        "state": "progressing",
        "status": "active",
        "cost": {"model_calls": 500},
        "nodes": {"completed_recent": 0},
    }]}
    assert should_judge(facts, last_report_at=None) == (True, "cost_without_progress")


def test_cooldown_blocks_repeat_judging(tmp_path):
    """判官不能每轮出庭：用浪费诊断浪费。"""
    import time
    facts = {"goals": [{"state": "stalled", "status": "active", "cost": {}, "nodes": {}}]}
    now = time.time()
    assert should_judge(facts, last_report_at=now - 60, now=now) == (False, "cooldown")


def test_repeat_flagged_goal_must_reappear(tmp_path):
    """判官动过手的目标必须再出庭，哪怕它已被自己的动作改成合法等待。

    这是「判官掩盖自己」的直接对策：throttle / pause_goal 都会把目标从
    stalled 变成 legal_wait，只看 state 的话判官永远看不到自己没解决的问题。
    """
    facts = {"goals": [{"state": "legal_wait", "status": "active", "cost": {}, "nodes": {}, "recent_flags": 1}]}

    assert should_judge(facts, last_report_at=None) == (True, "repeat_flagged")


def test_repeat_flags_are_capped(tmp_path):
    """但重复出庭不是进展：超过上限就交回确定性路径，不再以「还有问题」为由出庭。"""
    from tlb_agent.core.companion_judge import _MAX_REPEAT_FLAGS

    facts = {"goals": [{"state": "legal_wait", "status": "active", "cost": {}, "nodes": {},
                        "recent_flags": _MAX_REPEAT_FLAGS + 1}]}

    assert should_judge(facts, last_report_at=None) == (False, "all_legal_wait")


def test_paused_goal_never_triggers_judge(tmp_path):
    """不参与调度的目标不该成为出庭理由。

    真实事故：TUI 目标被用户暂停后仍累计 7 次 repeat_flagged，每次判决书都说
    「原地打转」。但 ``due_goals()`` 只查 status='active'，它连一次调度机会都
    没有；判官的动作对它也全是空操作。判它不是监督，是噪音。
    """
    facts = {"goals": [{"state": "stalled", "status": "paused", "cost": {},
                        "nodes": {}, "recent_flags": 7}]}

    assert should_judge(facts, last_report_at=None) == (False, "no_active_goals")


def test_active_goal_still_triggers_when_another_is_paused(tmp_path):
    """暂停目标被排除，不能顺带把还在跑的目标也一起挡在门外。"""
    facts = {"goals": [
        {"state": "legal_wait", "status": "paused", "cost": {}, "nodes": {}, "recent_flags": 3},
        {"state": "stalled", "status": "active", "cost": {}, "nodes": {}, "recent_flags": 0},
    ]}

    assert should_judge(facts, last_report_at=None) == (True, "stalled")


def test_flag_history_counts_only_flagged_verdicts(tmp_path):
    """账本只数「被判过问题」的次数，on_track 不算，也不读判决文本。"""
    from tlb_agent.core.companion_judge import JudgeStore, _flag_history

    store = _store(tmp_path)
    store.save_user(statement="做 TUI 界面", success_signal="终端可运行主智能体",
                    priority=1, start_enabled=True)
    goal = next(g for g in store.snapshot()["goals"] if g["statement"] == "做 TUI 界面")
    JudgeStore(store).save(
        trigger="test",
        facts={},
        report=JudgeReport(overall="偏了", verdicts=[
            JudgeVerdict(goal_id=goal["goal_id"], verdict="drifting", reason="成本高",
                         evidence_refs=[f"{goal['goal_id']}#cost"], action="flag_drift"),
            JudgeVerdict(goal_id=goal["goal_id"], verdict="on_track", reason="这条正常",
                         evidence_refs=[f"{goal['goal_id']}#nodes"], action="none"),
        ]),
        status="ok",
    )

    counts = _flag_history(store, [goal["goal_id"]], since=0)

    assert counts[goal["goal_id"]] == 1, "on_track 不该计入"


# ------------------------------------------------------------ 落库

def test_reports_persist_and_do_not_execute(tmp_path):
    """落库只记录，不产生任何写入路径副作用。"""
    store = _store(tmp_path)
    store.save_user(statement="目标", success_signal="标准", priority=1, start_enabled=True)
    facts = _facts(store)
    gid = facts["goals"][0]["goal_id"]
    before = store.goal(gid)

    jstore = JudgeStore(store)
    jstore.save(trigger="stalled", facts=facts, status="ok", model="test",
                report=JudgeReport(overall="总体", verdicts=[
                    JudgeVerdict(goal_id=gid, verdict="over_cost", reason="成本高",
                                 evidence_refs=[f"{gid}#cost"], action="pause_goal")]))

    after = store.goal(gid)
    assert after["stage"] == before["stage"], "判官不该改动目标状态"
    assert after["priority"] == before["priority"]
    assert jstore.recent()[0]["report"]["overall"] == "总体"


def test_process_goal_uses_same_criteria_as_terminal_goal(tmp_path):
    """过程型目标（无终态）与终态型走同一套判据，不需要可判定的 success_signal。

    这是能绕开「目标分类」待设计问题的关键：判据是方向/代价/细节/排序，
    与 success_signal 无关，因此「持续改进」这类永不完成的目标同样可判。
    """
    store = _store(tmp_path)
    facts = _facts(store)
    default = next(g for g in facts["goals"] if g["goal_id"] == DEFAULT_GOAL_ID)

    payload = render_payload(facts)

    # 输入里有结构信号供判断，而不是要求先判定「完成度」
    assert "节点:" in payload and "活动:" in payload
    assert default["statement"] in payload



# ------------------------------------------------------------ 仓库取证（只读）

def _git_evidence(monkeypatch, tmp_path, *, commits=40, files=12, ago=3600.0):
    """伪造 git 取证结果，避免测试依赖真实仓库状态。"""
    from tlb_agent.core import companion_judge as judge_mod

    monkeypatch.setattr(judge_mod, "_project_roots", lambda ids: {"p1": str(tmp_path)})
    monkeypatch.setattr(
        judge_mod, "_git",
        lambda root, since, now: {
            "root": root, "available": True, "commits": commits,
            "files": files, "last_commit_ago_seconds": ago, "truncated": False,
        },
    )


def _store_with_project(tmp_path, monkeypatch):
    from tlb_agent.core import companion_judge as judge_mod

    store = _store(tmp_path)
    store.save_user(statement="做 TUI 界面", success_signal="终端可运行",
                    priority=1, start_enabled=True)
    goal = next(g for g in store.snapshot()["goals"] if g["statement"] == "做 TUI 界面")
    # 判官通过 project_id 定位仓库；测试里直接给目标挂一个，不依赖登记库。
    with store.connect() as conn:
        conn.execute("UPDATE companion_goals SET project_id='p1' WHERE goal_id=?",
                     (goal["goal_id"],))
    return store, goal


def test_repo_evidence_enters_facts_and_payload(tmp_path, monkeypatch):
    """仓库取证必须真的进事实与渲染，否则判官仍然只看节点。"""
    store, goal = _store_with_project(tmp_path, monkeypatch)
    _git_evidence(monkeypatch, tmp_path, commits=41, files=353, ago=3600)

    facts = _facts(store)
    item = next(g for g in facts["goals"] if g["goal_id"] == goal["goal_id"])

    assert item["repo"]["available"] is True
    assert item["repo"]["commits"] == 41
    assert item["repo"]["files"] == 353
    assert f"{goal['goal_id']}#repo" in facts["evidence_ids"]

    payload = render_payload(facts)
    assert "提交=41" in payload
    assert "涉及文件=353" in payload


def test_unavailable_repo_is_not_rendered_as_zero(tmp_path, monkeypatch):
    """取证不可用必须写成「不可用」，不能写成 0。

    「0 提交」是一个断言（这个窗口内真的没提交），「不可用」是承认没看见。
    写成 0 会让判官拿缺失证据去判「没推进」，正是这次误判的同一个坑。
    """
    from tlb_agent.core import companion_judge as judge_mod

    store, goal = _store_with_project(tmp_path, monkeypatch)
    monkeypatch.setattr(judge_mod, "_project_roots", lambda ids: {"p1": str(tmp_path)})
    monkeypatch.setattr(judge_mod, "_git",
                        lambda root, since, now: {"root": root, "available": False,
                                                  "error": "not_a_repository"})

    payload = render_payload(_facts(store))

    assert "不可用" in payload
    assert "不作为「没有推进」的证据" in payload
    assert "提交=0" not in payload


def test_goal_without_project_has_no_repo_evidence(tmp_path):
    """没有 project_id 的目标（如系统默认目标）不编造仓库证据。"""
    store = _store(tmp_path)
    store.save_user(statement="无项目目标", success_signal="标准", priority=1,
                    start_enabled=True)
    facts = _facts(store)
    item = next(g for g in facts["goals"] if g["statement"] == "无项目目标")
    assert item["repo"]["available"] is False
    assert item["repo"]["error"] == "no_project"


def test_git_reader_ignores_commit_messages(tmp_path):
    """取证只数事实，不读提交说明——提交信息属于 B 的自我叙述。"""
    import subprocess

    from tlb_agent.core.companion_judge import _git

    repo = tmp_path / "repo"
    repo.mkdir()
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    import os

    def run(*args):
        subprocess.run(["git", "-C", str(repo), *args], check=True,
                       capture_output=True, env={**os.environ, **env})

    run("init")
    (repo / "a.py").write_text("x=1\n")
    run("add", ".")
    run("commit", "-m", "我已经完成了全部工作，进展非常好")

    out = _git(str(repo), since=0, now=4102444800.0)

    assert out["available"] is True
    assert out["commits"] == 1
    assert out["files"] == 1
    # 提交说明一个字都不该出现在结果里
    assert "我已经完成" not in str(out)


def test_git_reader_degrades_on_non_repository(tmp_path):
    """非仓库目录不抛异常，返回 available=False——判官不能因为取证失败而崩。"""
    from tlb_agent.core.companion_judge import _git

    out = _git(str(tmp_path), since=0, now=1.0)

    assert out["available"] is False
    assert out["error"]
