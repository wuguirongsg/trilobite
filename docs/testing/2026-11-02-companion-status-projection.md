# 伙伴运行状态可观察：等待原因与进展水位（REQ-171 / P0-b）

2026-11-02，BUILD。状态：implemented；未接入 Host 与 UI。

## 问题

Host 只在启动时问一句「活着吗」（`/health` 返回 `{"status":"ok"}`），运行期没有监督；
sidecar 内部也没有「我在等什么」和「上次有进展是什么时候」的投影。结果是「正在思考」
和「已经卡死」在执行器外部完全同形，Watchdog 与 UI 的阻塞原因展示都缺判据。

## 改动

| 文件 | 改动 |
|---|---|
| `core/companion_goal_status.py`（新增） | 纯函数投影：`describe` / `last_progress_at` / `project` |
| `core/companion_goals.py` | 新增只读 `active_goals()` |
| `core/companion_goal_runtime.py` | 新增只读 `status_projection()` |
| `server.py` | 新增 `GET /companion/goals/status` |
| `tests/test_companion_goal_status.py`（新增） | 7 项 |

## 两个关键定义

**1. `last_progress_at` 不是心跳。**

只取 `last_scheduled_at`（真正开始一轮）与节点 `updated_at`（状态真正变化）的最大值。
**刻意不使用 goal 行的 `updated_at`**——`defer()` 每次等待都会更新它，用它会让每一种等待
都看起来像进展，停滞信号直接失效。有专门测试守住这条（`test_progress_ignores_goal_updated_at`）。

**2. 合法等待永不算停滞。**

`awaiting_decision` / `user_paused` / `policy_blocked` / `resource_wait` / `wait` /
`scheduled_wait` / `observe` 归为 `legal_wait`。等人的决定、等长构建、等预算恢复都是正常状态，
报成 stalled 会让信号失去意义。只有 `working` 类（`plan`/`execute`/`evaluate`/`reconcile`/`running`）
且超过 900 秒无进展才判 `stalled`。

## 四类状态

| state | 含义 |
|---|---|
| `alive` | 进程在，但还没有任何进展记录 |
| `progressing` | 有近期进展，或有活跃 run 在跑 |
| `legal_wait` | 在合法等待（人、审批、作业、策略、排期） |
| `stalled` | 声称在工作，但超期无进展 |

## 已知局限（写进设计，不是遗漏）

**有活跃 run 时永远报 `progressing`。** 一次 20 分钟的认知轮期间若内部真的卡死，这个投影看不出来——
检测 run 内部停滞需要 run 事件的时间戳，那是 P1 的 Watchdog 工作。这里刻意不做，避免用
「活了多久」冒充「有没有进展」。

`unknown` 状态不抛错，降级为 `unknown` 并带上原始 stage 名，便于新增阶段时不炸。

## 验证

- `pytest tests/test_companion_goal_status.py` → 7 passed
- `pytest tests/ -k companion` → **401 passed, 8 skipped**
- 端点注册冒烟：`/companion/goals/status` 出现在 `app.routes`

## 未验证

- 未接入 Host 探针与 UI；没有真实目标在真实库上跑过这个端点。
- 没有做「真实卡死场景下 stalled 是否及时」的观测。
- `active_goals()` 未分页，目标数量大时需要加界。
