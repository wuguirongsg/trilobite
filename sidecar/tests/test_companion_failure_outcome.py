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


# ------------------------------------------------- 基础设施瞬时故障（D4 根因分类）

def test_structured_output_timeout_does_not_consume_retry_budget(tmp_path):
    """模型侧超时是基础设施故障，重试就好，不该烧掉业务重试预算。

    实测依据（2026-11-17）：9 次 B 轮失败里 4 次是 structured output timeout。
    原先它和「契约不符 / 证据没找到」共用一份 attempts，两次网络抖动就能把
    节点推进「已达自动重试预算，等待新证据或用户恢复」——目标被抖动永久停摆。
    """
    store, runtime, goal, node = setup(tmp_path)
    for _ in range(4):
        current, item = reload(store, goal, node["node_id"])
        runtime.fail(current, item, "B 轮次未完成：failed: structured output timeout",
                     outcome="failed")
    _, item = reload(store, goal, node["node_id"])
    assert item["attempts"] == 0, "瞬时故障不应消耗业务重试预算"
    assert "基础设施瞬时故障" in item["reason"]
    assert item["next_wake_at"] is not None, "仍应安排重试"


def test_contract_failure_still_consumes_budget(tmp_path):
    """契约/数据类失败仍按业务重试计数：这类错误重试三次也一样。"""
    store, runtime, goal, node = setup(tmp_path)
    current, item = reload(store, goal, node["node_id"])
    runtime.fail(current, item, "B 轮次未完成：failed: review_source_not_found",
                 outcome="failed")
    _, item = reload(store, goal, node["node_id"])
    assert item["attempts"] == 1
    assert "第 1 次失败" in item["reason"]


def test_transient_failure_keeps_waiting_even_with_existing_failures(tmp_path):
    """已有业务失败计数时，瞬时故障不能把它继续推高。"""
    store, runtime, goal, node = setup(tmp_path)
    current, item = reload(store, goal, node["node_id"])
    runtime.fail(current, item, "contract error", outcome="failed")
    for _ in range(3):
        current, item = reload(store, goal, node["node_id"])
        runtime.fail(current, item, "failed: 503 upstream unavailable", outcome="failed")
    _, item = reload(store, goal, node["node_id"])
    assert item["attempts"] == 1, "瞬时故障不应叠加到已有的 1 次业务失败上"
    assert item["next_wake_at"] is not None


def test_run_failure_detail_carries_the_real_error():
    """真实错误必须进 reason：写死一句话会让所有失败长得一样，分档只能靠猜。"""
    from tlb_agent.core.companion_goal_runtime import _run_failure_detail

    class Record:
        status = "failed"
        error = "structured output timeout (answer)"

    assert "structured output timeout" in _run_failure_detail(Record())
    assert "failed" in _run_failure_detail(Record())


def test_run_failure_detail_handles_missing_record():
    from tlb_agent.core.companion_goal_runtime import _run_failure_detail

    assert _run_failure_detail(None) == "run 记录缺失"
