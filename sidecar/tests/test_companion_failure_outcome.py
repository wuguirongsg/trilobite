"""失败分类：环境中断与用户取消都不该消耗目标的重试预算。

背景：fail() 原本对任何非 completed 的 run 终态一视同仁，都让 attempts +1，
并且 attempts 到 3 就把 delay 置空、停止自动重试。而 sidecar 启动时会把所有
在途 run 标成 interrupted，于是重启三次就能把一个目标永久停摆——那既不是目标
的错，也不该由它承担。
"""
from types import SimpleNamespace

from tlb_agent.core.companion_goal_runtime import CompanionGoalRuntime
from tlb_agent.core.companion_goals import CompanionGoalStore
from tlb_agent.core.companion_messages import CompanionMessageStore


def setup(tmp_path):
    path = tmp_path / "fail.db"
    messages = CompanionMessageStore(path)
    store = CompanionGoalStore(path)
    goal = store.save_user(statement="交付报告", success_signal="证据可回查", start_enabled=True)
    nodes = store.add_plan(goal["goal_id"], goal["version"], [
        {"key": "read", "title": "调查", "success_signal": "来源明确"},
    ], [], "先调查再报告", set())
    runtime = CompanionGoalRuntime(SimpleNamespace(messages=messages))
    return store, runtime, goal, nodes[0]


def reload(store, goal, node_id):
    current = store.goal(goal["goal_id"])
    node = next(n for n in store.nodes(current["goal_id"]) if n["node_id"] == node_id)
    return current, node


def test_process_interruption_does_not_consume_retry_budget(tmp_path):
    store, runtime, goal, node = setup(tmp_path)
    # 模拟连续四次重启留下 interrupted 的 run
    for _ in range(4):
        current, item = reload(store, goal, node["node_id"])
        runtime.fail(current, item, "B 轮次失败或中断", outcome="interrupted")
    _, item = reload(store, goal, node["node_id"])
    assert item["attempts"] == 0, "重启不应消耗重试预算"
    assert item["next_wake_at"] is not None, "中断后仍应安排重新诊断"
    assert "非目标失败" in item["reason"]


def test_user_cancel_does_not_consume_retry_budget(tmp_path):
    store, runtime, goal, node = setup(tmp_path)
    current, item = reload(store, goal, node["node_id"])
    runtime.fail(current, item, "用户取消", outcome="cancelled")
    _, item = reload(store, goal, node["node_id"])
    assert item["attempts"] == 0
    assert "用户取消" in item["reason"]


def test_real_failure_still_consumes_retry_budget(tmp_path):
    store, runtime, goal, node = setup(tmp_path)
    current, item = reload(store, goal, node["node_id"])
    runtime.fail(current, item, "B 轮次失败", outcome="failed")
    _, item = reload(store, goal, node["node_id"])
    assert item["attempts"] == 1
    assert "120 秒后重新诊断" in item["reason"]


def test_third_real_failure_stops_automatic_retry(tmp_path):
    store, runtime, goal, node = setup(tmp_path)
    for _ in range(3):
        current, item = reload(store, goal, node["node_id"])
        runtime.fail(current, item, "B 轮次失败", outcome="failed")
    _, item = reload(store, goal, node["node_id"])
    assert item["attempts"] == 3
    assert "已达自动重试预算" in item["reason"]


def test_interruptions_do_not_advance_the_real_failure_count(tmp_path):
    """中断夹在真实失败之间时，只按真实失败计数。"""
    store, runtime, goal, node = setup(tmp_path)
    current, item = reload(store, goal, node["node_id"])
    runtime.fail(current, item, "真实失败", outcome="failed")
    current, item = reload(store, goal, node["node_id"])
    runtime.fail(current, item, "进程中断", outcome="interrupted")
    _, item = reload(store, goal, node["node_id"])
    assert item["attempts"] == 1, "中断不应把已有的 1 次失败推向 2 次"
