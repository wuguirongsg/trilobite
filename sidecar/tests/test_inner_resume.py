"""续跑父 run 进度摘要（REQ-58）单测。

验证 summarize_run_events 的纯函数行为：
- 从事件流水里聚合出目标/欲望/成功信号/轮次数/停止原因/最近要点；
- 只保留最近 N 轮，更早的折叠为计数提示（避免链式爆炸）；
- 空事件与只有终态事件时不崩，产出可渲染文本。
"""

from __future__ import annotations

from tlb_agent.core.inner_resume import ParentProgress, summarize_run_events


def _evt(seq, **kw):
    e = {"seq": seq}
    e.update(kw)
    return e


def _sample_events():
    """构造一次含 3 轮、正常结束的 A/B 循环事件流水。"""
    events = [
        _evt(1, type="inner_ab_loop_started", goal="研究重复实现"),
        _evt(2, type="inner_b_goal_received", goal="研究重复实现", speaker="B"),
    ]
    for cycle in range(1, 4):
        events.append(_evt(
            10 * cycle,
            type="inner_b_decision",
            cycle_no=cycle,
            reflection=f"第{cycle}轮反思：还需继续",
            next_instruction=f"执行第{cycle}步",
            desire_statement="找出代码库中的重复实现" if cycle == 1 else "",
            success_signal="给出重复清单" if cycle == 1 else "",
        ))
        events.append(_evt(
            10 * cycle + 1,
            type="inner_a_result_narrated",
            cycle_no=cycle,
            narrative=f"第{cycle}轮结果：完成第{cycle}步",
        ))
    events.append(_evt(99, type="inner_ab_loop_stopped", reason="goal_reached"))
    return events


def test_summarize_extracts_core_fields():
    p = summarize_run_events("run-1", _sample_events())
    assert isinstance(p, ParentProgress)
    assert p.run_id == "run-1"
    assert p.goal == "研究重复实现"
    assert p.desire_statement == "找出代码库中的重复实现"
    assert p.success_signal == "给出重复清单"
    assert p.cycles_completed == 3
    assert p.stop_reason == "目标达成"
    assert p.last_instruction == "执行第3步"


def test_summarize_keeps_recent_cycles_only():
    events = _sample_events()
    # 再造 7 轮，构造「超过窗口」的场景
    for cycle in range(4, 11):
        events.append(_evt(100 + cycle, type="inner_b_decision",
                           cycle_no=cycle, next_instruction=f"第{cycle}步"))
    p = summarize_run_events("run-1", events, recent_cycles=5)
    assert p.cycles_completed == 10
    # 最近 5 轮（6..10）保留原文要点
    joined = "\n".join(p.recent_steps)
    assert "第10轮" in joined or "第 10 轮" in joined
    # 更早的轮次被折叠为计数提示
    assert any("折叠" in s for s in p.recent_steps)
    # 不应把全部 10 轮都平铺进摘要
    assert len([s for s in p.recent_steps if "轮" in s]) <= 7


def test_summarize_handles_empty_events():
    p = summarize_run_events("run-x", [])
    assert p.cycles_completed == 0
    assert p.goal == ""
    text = p.render()
    assert "父 run" in text
    assert "0" in text


def test_render_includes_actionable_guidance():
    p = summarize_run_events("run-1", _sample_events())
    text = p.render()
    # 摘要必须明确指示 B 先确认进度再决策，否则续跑会变成失忆重跑
    assert "已经做到哪一步" in text or "做到哪一步" in text
    assert "不要从头重复" in text


def test_parent_progress_render_with_ancestor_note():
    p = ParentProgress(run_id="run-2", goal="目标X", cycles_completed=2)
    text = p.render(ancestor_note="祖父 run：已完成阶段一")
    assert "祖父 run" in text
    assert "目标X" in text
