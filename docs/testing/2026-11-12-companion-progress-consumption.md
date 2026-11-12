# 进展水位接入目标面板（REQ-171 补完）

2026-11-12，BUILD。状态：implemented；未在真实长跑里观测过。

## 背景

11-02 做的 `status_projection` 只暴露在 `GET /companion/goals/status` 上，Host 和 UI 都没有消费方——
数据一直在产，但没人看。这次把它接到桌面端真正消费的读模型里。

## 关键判断：不重复已有的东西

`goal_state()` 已经为**焦点目标**推导了完整的 `execution_state`，涵盖
`stopping_a` / `paused_a` / `waiting_a` / `waiting_decision` / `policy_blocked` /
`waiting_resource` / `waiting_evidence` / `waiting_condition` / `scheduled` 等，
`companionStatusText.ts` 也已经把这些翻成中文文案。

所以新增的 `progress` **刻意不重复「在等什么」**，只补两件现有推导做不到的事：

1. **每个目标**的记忆，而不只是焦点目标
2. **多久没动了** —— 现有 `execution_state` 没有任何时间维度，所以「正在思考」和
   「已经卡了四十分钟」在面板上完全同形

## 改动

| 文件 | 改动 |
|---|---|
| `core/companion_routes.py` | `goal_state()` 给每个 goal 注入 `progress`；revision 纳入 `progress.state` |
| `core/companion_goal_status.py` | 有 `inflight_run_id` 时保守视为 `progressing` |
| `ui/.../companionMessagesClient.ts` | `CompanionGoal.progress` 类型 |
| `ui/.../CompanionGoalPanel.tsx` | 停滞徽标 + `stalledFor` 时长格式 |
| `ui/.../companionGoals.css` | `[data-status="stalled"]` 用 `--ink-error` |
| `sidecar/tests/test_companion_goal_status.py` | +2（端到端、指纹） |
| `ui/.../CompanionGoalPanel.test.tsx` | +2（显示停滞、合法等待不显示） |

## 三个实现中的修正

**1. 指纹只认 state，不认秒数。**
`agenda.revision` 原本只哈希 `policy` 和 `inbox`。把 `progress` 加进去时，如果连
`since_progress_seconds` 一起哈希，时间一直在流逝 → 指纹每毫秒都变，等于没有指纹。
现在只哈希 `progress.state`：状态跳变会改指纹，时间流逝不会。有测试守住。

**2. `inflight_run_id` 非空时保守判 `progressing`。**
`goal_state()` 是同步函数，不想为了判 run 是否活跃去查 supervisor（有循环导入风险）。
但如果 stage 是 `running` 且 `inflight_run_id` 非空、却按「无进展」算，会误报停滞。
所以 `project` 新增一条：有在途 run 就保守当作在跑。

**3. 确认了 `snapshot()` 真的带 `nodes`。**
`companion_goals.py:691` 给每个 goal 注入 `goal["nodes"] = self.nodes(...)`，
所以 `project` 能拿到节点更新时间，`last_progress_at` 不会退化成只取 `last_scheduled_at`。

## 死代码的处理（按用户决定保留）

`companion_review_payload.py` 已确认**无生产引用**：静态导入只剩它自己和两个测试文件，
没有动态导入，Rust 与前端零引用。11-04 的 B 共用 ReAct 重构删掉了它服务的独立复审循环。

但删除源码文件是破坏性操作，用户拒绝了该动作，因此**保留不删**。此处仅记录事实：
不要假设复审输入仍在被这个模块压缩。

## 验证

- `pytest tests/test_companion_goal_status.py` → **9 passed**
- `pytest tests/ -k companion` → **414 passed, 10 skipped**
- `vitest run CompanionGoalPanel.test.tsx` → **18 passed**
- `npx tsc --noEmit` → 无错误

## 未验证

- 没有在真实长跑里看到 `stalled` 真的出现过，也没有校准 900 秒阈值是否合适
- 有活跃 run 时恒报 `progressing` 的局限仍在：run 内部卡死仍看不出来（属 P1 Watchdog）
- `GET /companion/goals/status` 路径仍不在 `/internal/companion/*` 命名空间下，未归一
