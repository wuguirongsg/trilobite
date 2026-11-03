# B 认知轮提交后不阻塞自主调度（REQ-170 / P0-a）

2026-11-02，BUILD。状态：implemented；真实长跑待验证。

## 问题

`CompanionGoalRuntime.tick` 末尾 `for goal in ranked[:1]: await self.cycle(...)`，而 `cycle` 在
`start_companion_lane` 拿到 run 句柄后立刻 `await wait_for_run()`。一次 B 认知轮实测约 20 分钟，
期间 `_wake_event` 无法被消费——唤醒是事件驱动的（`_wake_event.wait` + 30 秒兜底），但事件到了没人接。

表现为：其他目标的到期检查、A 回执对账全部推迟到这一轮结束；节点级失败冒到 `_loop` 后还会
把退避升级成全局共享。

## 改动

| 文件 | 改动 |
|---|---|
| `core/companion_goals.py` | schema + migration 增加 `inflight_run_id`；新增 `note_pending_run` / `clear_pending_run` / `goals_with_pending_run` |
| `core/companion_goal_runtime.py` | `cycle` 拆为 `submit_cycle`（提交后返回）+ `cycle`（提交并等待，保留原语义）；tick 改用 `submit_cycle`；新增 `_watch_run` / `_settle_when_done` / `_run_in_flight` / `settle_finished_runs`；tick 开头收尾、candidates 过滤在途目标 |
| 7 个测试文件 | 拦截点从 `cycle` 改为 `submit_cycle`；两处端到端测试改为显式等待 run 完成 |

### 三个关键设计决定（都源自实现中发现的真实问题）

**1. `inflight_run_id` 必须是独立字段，不能复用 `last_run_id`。**

`last_run_id` 用于构造 evidence——`run_ids = [goal['last_run_id']]` 取最近一轮的工具回执
（`companion_goal_runtime.py:454`）。若把它当在途标记并在收尾时清空，目标就看不到自己最近一轮
执行了什么。第一版正是复用 `last_run_id`，被测试
`test_failed_scope_grant_becomes_b_diagnostic_with_bounded_retry` 抓出（该测试直接调
`run_cycle` 后用简化 supervisor stub，`get_run` 不存在）。

**2. 先原子占位，再提交 run。**

第一版顺序是「提交 → `note_pending_run` 拒绝」，被新测试抓出：第二次提交虽然返回 None，
但 `start_companion_lane` 已经启动了 run，留下一个无人管理的 run 在后台执行并产生重复副作用。
现在改为：生成 `run_id` → `note_pending_run`（`BEGIN IMMEDIATE` 原子占位）→ 提交；
`busy` / 无 run / 异常时回滚占位。

**3. 成功收尾不得重新排期。**

run 内部已经通过 `defer` / `finish_node` 决定了下一步。收尾若 `defer(delay=0)`，会覆盖那个等待，
让「5 分钟后再看」变成「马上再跑一轮」。现在成功收尾只清占位；仅当 `stage` 仍是 `running`
且 `next_wake_at` 为空（run 没排下一轮）时才兜底排期。

### 保留的不变量

- 每目标唯一在途 run（`note_pending_run` 原子占位）
- B 并发上限与 `busy` 保护（`start_companion_lane` 未改）
- 用户消息优先（`has_pending_user_turn()` 提前返回，未改）
- 用户暂停优先（`stage in {'awaiting_decision','user_paused'}` 跳过，未改）
- 节点级失败退避（`fail()` 未改）

## 验证

新增 3 项测试（`tests/test_companion_goals.py`）：

- `test_submit_cycle_returns_without_waiting_and_blocks_a_second_run`——提交返回时 run 未完成、
  占位已写入、第二次提交被拒且**只启动过一个 run**
- `test_settling_a_completed_run_keeps_the_wait_the_run_chose`——收尾清占位但不覆盖
  run 设定的 `next_wake_at` 与 `stage`
- `test_settling_a_failed_run_applies_node_backoff_and_releases_the_marker`——中断 run 走节点退避、
  清占位、节点 `waiting` + `attempts=1`

结果：

- `pytest tests/ -k "companion"` → **394 passed, 8 skipped**
- `pytest tests/`（排除 `test_sidecar_process_lifecycle.py`，该文件要求从仓库根导入
  `sidecar.main`，属预先存在的收集错误）→ **2163 passed, 20 skipped, 1 failed**
- 唯一失败 `tests/test_voice_react.py::test_tool_call_budget_...`（`assert 12 == 6`）与本次改动无关：
  该测试文件与 `tlb_agent/voice/` 均不引用 `companion_goal_runtime` / `companion_goals`，
  单独重跑同样失败。**这是一个待单独排查的既有缺陷**（每个工具调用被执行两次）。

## 未验证

- 真实模型、真实目标下的长跑行为：多目标并发时的实际对账延迟、`_settle_when_done` 在
  sidecar 长时间运行中的 task 泄漏情况、真实 B 轮次 20 分钟期间其他目标的推进。
- 重启场景的端到端：`settle_finished_runs` 的兜底路径由单元测试覆盖（模拟 `get_run` 返回
  `interrupted`），但未做「杀 sidecar → 重启 → 观察遗留 run 收尾」的真机验证。
- `_settle_tasks` 只有 done callback 移除，没有在 `stop()` 时统一取消；若 sidecar 停止时仍有
  在途 watcher，依赖 asyncio 的 loop 关闭行为。需要真机确认无告警。
- 未在真实 UI/Host 上观察「一个目标思考期间另一个目标的对账仍按 30 秒推进」。
