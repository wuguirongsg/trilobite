# Agent 日程（定时任务）设计

日期：2026-11-23
状态：草案（待用户确认后进入 BUILD）
范围：仅定时任务；邮箱与开源发布不在本文。

## 1. 目标与非目标

### 目标

1. 用户用自然语言说出"每天/每周/某天做某事"，系统把它变成一条**可查看、可修改、可暂停**的日程，而不是记在模型的隐式记忆里。
2. 到点由系统唤醒 Agent，用一段提示词让它去完成当时那件事。
3. 用户能在设置页看到全部日程、下次触发时间、上次结果，并能立即执行或改期。
4. 错过（应用进程被杀）时不静默丢弃，也不无限补跑。

### 非目标（本期不做）

- 不做 cron 表达式的完整实现，只支持"每天 / 每周某几 / 每月某日 / 每年 + 次数或截止"。
- 不做日历式拖拽排期、不做多设备同步、不做团队共享日程。
- 不做"整数秒级精确"的触发承诺：最小粒度为分钟，允许 ±1 分钟的调度抖动。
- 不让 Agent 在无人值守时自行提升自己的授权。

## 2. 现状与接入点（已核实）

| 能力 | 现状 | 依据 |
| --- | --- | --- |
| 关窗后仍运行 | 是：`api.prevent_close()` + `window.hide()` + 托盘 | `src-tauri/src/lib.rs:796/1204/1232` |
| 后台循环挂载点 | `server.py` 的 `_lifespan` 已并列多个 `asyncio.create_task` | `sidecar/tlb_agent/server.py:185-245` |
| 持久化 | sqlite3，按模块自建 store，库文件 `data_root()/trilobite-chat/runs.db` | `companion_desires.py`、`chat_run_supervisor.py:1133` |
| 工具注册 | `tools/registry.py` 显式 import 并加入 allowlist | `tools/registry.py` |
| 设置页 | `SettingsPage.tsx` 按 `active === "xxx"` 挂载 `Settings*Tab.tsx`，骨架用 `SettingsTabShell/Header` | `SettingsPage.tsx:127`、`settings/SettingsTabLayout.tsx` |
| 调度准入 | `companion_scheduling.py` 的 3:1 用户优先通道（lane/bucket） | `companion_scheduling.py` |
| 旧 autonomy 调度器 | 已于 2026-10-08 整体退役，**不可复用** | `.harness/registry/decisions/2026-10-08-retire-autonomy-and-organism.md` |
| 主动消息 Outbox | 无现成实现 | 全局检索只命中一处注释 |

结论：**新写一个旁路模块**（`core/agent_schedule/`），只负责"时间 + 持久化 + 投递"，执行复用既有 Agent 通道。

## 3. 时间语义：统一成区间，模糊只在创建时消失

### 3.1 统一模型

用户口述有四种形态，但存储层统一表达为一个**半开区间 + 触发策略**：

```
[not_before, not_after]  +  trigger_policy
```

| 用户说法 | not_before | not_after | policy |
| --- | --- | --- | --- |
| 明天下午 3 点提醒我开会 | 次日 15:00 | 次日 15:59 | `asap` |
| 两天后提醒我 | 次日之后那天的 09:00 | 当天 23:59 | `asap` |
| 明天下午处理掉 | 次日 13:00 | 次日 18:00 | `asap` |
| 下周三到下周五订机票 | 周三 00:00 | 周五 23:59 | `asap` + 到期前催办 |
| 周五前必须完成 | 今天 09:00 | 周五 23:59 | `on_deadline` |
| 每天检查待发货订单 | 每天 09:00 | 每天 09:59 | `asap` + recurrence |

好处：运行时只做一次时间比较，逻辑可测、可重放；"模糊"不会渗漏到调度循环里。

### 3.2 模糊怎么变成确定

- 由 LLM 在**创建时**做一次结构化解析，输出 `{not_before, not_after, policy, interpretation, confidence}`。
- 代码侧只做校验：`not_before <= not_after`、`not_after >= now`、跨度不超过 400 天、时区合法。校验失败退回让模型重解析一次，仍失败则转人工确认。
- **必须回显确认**：用一张确认卡写"我理解成：11 月 26 日 00:00 到 11 月 28 日 23:59，周三开始做，周五还没完成就催你。对吗？"，用户点头才落库。
- 原始话术 `intent_text` 与解析结果 `resolved_json` 都存，便于日后改期为"按原话重新理解"。

未给具体时刻的默认值必须可解释并写进确认卡：上午=09:00，下午=14:00，晚上=19:00，整天=09:00–23:59。

### 3.3 循环（recurrence）

只支持：`daily` / `weekly(byweekday)` / `monthly(bymonthday)` / `yearly`，叠加 `interval`、`count`、`until`。

每次触发按区间模型展开：`not_before = 当日基准时刻`，`not_after = not_before + 59 分钟`（可配）。月度遇到 31 号不存在的月份，落到当月最后一天。

## 4. 触发循环

### 4.1 节拍

在 `_lifespan` 里起一个 task：

```
delay = clamp(下一个 not_before - now, 1s, 60s)
await asyncio.sleep(delay)
```

即"睡眠到最近一条，最长 60 秒醒一次"。既满足"每隔一分钟检查"的预期，又不做无意义的空转。

### 4.2 单次 tick 的判断顺序

1. 总开关关闭 → 直接返回。
2. 取候选：`status='active' AND not_before <= now AND (not_after IS NULL OR not_after >= now) AND id NOT IN (正在跑)`。
3. 逐个尝试**认领**：`INSERT INTO runs(schedule_id, occurrence_key) ...`，靠唯一约束保证同一 occurrence 只执行一次。插入失败即已被别人认领，跳过。
4. 认领成功且并发未满 → 投递执行；并发已满 → 保持 `queued`，下一 tick 再试。
5. 执行结束回写 run 状态，并计算下一次 `next_fire_at`（循环任务）。
6. 到达 `count`/`until`/一次性任务完成 → `status='done'`。

`occurrence_key`：一次性任务用 `once`；循环任务用该次理论触发时刻的分钟级时间戳，保证重启不重放。

### 4.3 并发与让路

- 全局同时执行上限默认 2，可在设置里调；超过则排队。
- 用户正在对话时，日程 run 让路（走 3:1 通道的 `source=user` 也是"系统代用户"，但用户实时输入优先），避免抢模型额度。
- 同一日程永不并行：上一轮 `running` 则本 tick 跳过并记 `skipped_busy`。

## 5. 执行：唤醒提示词里放什么

执行 = 投递一次 Agent run，走既有 ReAct 通道（复用工具、审批、审计），**不新造执行器**。

提示词固定四段，避免模型把日程当成自由发挥的起点：

1. **这是定时触发，不是用户新消息**。当前时间、日程标题、用户原话。
2. **上次结果**（最近 3 次 run 的摘要 + 未完成项），防重复劳动。
3. **本次窗口**：最晚什么时候之前要结束，超时如何收尾。
4. **授权边界**：允许自动做什么、什么必须停下来问。

输出要求结构化：`done | blocked | nothing_to_do | failed` + 一句话结论 + 证据引用。

### 会话归属（关键）

每个日程**绑定一个独立 conversation**（首次执行时创建，标题取自日程名）。理由：循环任务靠对话历史记住"这批订单已经处理过"，否则每轮都会重复下单。这也是与"提醒"类日程的区别——提醒不需要记忆，任务需要。

## 6. 授权

### 6.1 三层档位（创建时确定，落库）

| 档位 | 只读 | 写操作 |
| --- | --- | --- |
| `notify_only` | 做 | 只报告，不做 |
| `ask`（默认） | 做 | 准备到"待确认"，挂起等人 |
| `auto` | 做 | 白名单内自动做，白名单外挂起 |

`allowed_actions` 是动作类型白名单（如 `browser.read`、`order.draft`、`order.submit`），第一版只到动作类型级，不做资源级（"仅 1688"）。

### 6.2 无人值守时不能弹卡

定时 run 遇到需要授权的动作，**不允许等待 30 分钟对话框**：
- 立即标 `blocked`，记下"卡在哪一步、需要批准什么"。
- 结果写进 run，日程面板出现"待确认"条目。
- 用户下次在场时集中处理，批准后可"从此处继续"或"重跑本次"。

### 6.3 授权来源

创建日程的对话里确认，写进记录。Agent **不得**在执行中自行放宽自己的档位；改档位只能通过用户显式指令。

早期日程一旦记录被改写，必须留版本（`updated_at` + 变更事件），避免"悄悄把 ask 改成 auto"。

## 7. 补跑与错过

进程被杀或崩溃后，启动时扫逾期：

| 情形 | 处置 |
| --- | --- |
| 仍在窗口内（`now <= not_after`） | 直接补跑一次 |
| 刚过窗口 ≤ 2 小时（grace） | 补跑一次，run 标 `late` |
| 超过 grace，一次性任务 | 标 `missed`，不自动跑，面板显式列出，可一键"现在执行" |
| 超过 grace，循环任务错过多次 | **只补最近一次**，更早的合并成一条"N 次未执行"记录 |
| 已 `done`/`paused` | 不处理 |

纪律：任何被跳过的 occurrence 都必须有一条 run 记录（`missed`/`skipped`），不允许静默消失。

## 8. 数据模型

```sql
CREATE TABLE agent_schedules (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  intent_text TEXT NOT NULL,              -- 用户原话
  action_kind TEXT NOT NULL,              -- task | remind
  conversation_id TEXT,                   -- 执行上下文，首次执行创建
  project_id TEXT,
  not_before REAL NOT NULL,
  not_after REAL,
  trigger_policy TEXT NOT NULL DEFAULT 'asap',   -- asap | on_deadline
  recurrence_json TEXT,                   -- {freq,interval,byweekday,bymonthday,count,until}
  tz TEXT NOT NULL,
  autonomy TEXT NOT NULL DEFAULT 'ask',   -- notify_only | ask | auto
  allowed_actions_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'active',  -- active | paused | done | missed
  next_fire_at REAL,
  last_run_at REAL,
  run_count INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);

CREATE TABLE agent_schedule_runs (
  run_id TEXT PRIMARY KEY,
  schedule_id TEXT NOT NULL,
  occurrence_key TEXT NOT NULL,           -- once | 分钟级时间戳
  planned_at REAL NOT NULL,
  started_at REAL, finished_at REAL,
  status TEXT NOT NULL,                   -- queued|running|success|blocked|failed|late|missed|skipped_busy
  outcome TEXT,                           -- done|blocked|nothing_to_do|failed
  summary TEXT,
  detail_json TEXT,
  chat_run_id TEXT,
  attempt INTEGER NOT NULL DEFAULT 1,
  UNIQUE(schedule_id, occurrence_key)
);

CREATE TABLE agent_schedule_events (      -- 追加型审计
  event_id INTEGER PRIMARY KEY AUTOINCREMENT,
  schedule_id TEXT NOT NULL,
  kind TEXT NOT NULL,                     -- created|updated|paused|resumed|deleted|run_started|run_finished
  detail_json TEXT NOT NULL DEFAULT '{}',
  at REAL NOT NULL
);
```

## 9. 工具面：一个入口

按"合并同类工具"的既有偏好，只加**一个**常驻工具：

```
manage_schedule(action, ...)
  action = create | list | update | pause | resume | delete | run_now | history
```

- `create` 必填 `title`、`intent_text`、`not_before`、`not_after`、`action_kind`；`recurrence`/`autonomy` 可选。
- 返回体带 `human_readable`（下次触发的人话），让模型能直接复述给用户，不用自己算时间。
- `list` 默认返回未来 7 天 + 待确认/错过条目，避免一次吐全部。
- 不做 `schedule_*` 系列分散工具。

常驻而非按需：用户随时可能说"以后每天帮我…"，要求模型先 `load_tool_pack` 才能理解会断体验。

## 10. 面板（设置 → 日程）

- **顶部**：总开关、统计（今日待执行 / 待确认 / 错过）。
- **待处理区**（置顶，仅在有内容时出现）：待确认（blocked）、错过（missed），每条可"批准继续 / 现在执行 / 跳过"。
- **时间分组列表**：今天 / 明天 / 未来 7 天 / 更远。
- **单条卡片**：标题 · 人话规则（"每天 09:00"）· 下次触发 · 状态徽标 · 上次结果一句话。
- **展开**：运行历史（时间、状态、摘要、跳到会话）、授权档位与白名单、编辑/暂停/立即执行/删除。
- 空态直接给"你可以这样说：每天 9 点检查待发货订单"的示例。

前端新增 `settings/SettingsScheduleTab.tsx`，复用 `SettingsTabShell` + `SettingsTabHeader`；在 `SettingsPage.tsx` 增加 `active === "schedule"` 分支与导航项。

## 11. 后端接口

```
GET    /schedule/list?scope=upcoming|all
POST   /schedule/create            {title,intent_text,not_before,not_after,...}
PATCH  /schedule/{id}
POST   /schedule/{id}/run
POST   /schedule/{id}/pause | /resume
DELETE /schedule/{id}
GET    /schedule/{id}/runs
GET    /schedule/status            {enabled, running, queued, last_tick_at, last_error}
```

`/schedule/status` 的存在理由与 `CompanionAutonomyController.liveness()` 相同：区分"没有到期任务"和"循环已死"。

## 12. 分阶段

| 阶段 | 内容 | 可独立验收 |
| --- | --- | --- |
| M1 | 数据层 + 触发循环 + `manage_schedule` + 后端接口 + liveness | 用 API 建一条 1 分钟后的提醒，能按时触发并落 run |
| M2 | 设置页日程面板（列表 / 展开 / 暂停 / 立即执行） | UI 能看到并操作 M1 建的条目 |
| M3 | 模糊时间解析 + 确认卡 + 循环规则展开 | "下周三到下周五"能解析出正确区间并经用户确认落库 |
| M4 | 授权档位 + blocked 流程 + 待确认区 | ask 档位遇写操作时挂起而非执行 |
| M5 | 补跑、grace、missed 合并、并发上限 | 杀进程后重启，按表格处置且留痕 |

## 13. 验收标准

1. 创建一条每天 09:00 的任务，次日 09:00 ±1 分钟触发，`runs` 有一条 `success`，且重启不会重复执行同一 occurrence。
2. 关闭窗口（托盘常驻）后到点仍触发；杀进程后重启，按第 7 节表格处置且每条都有 run 记录。
3. "下周三到下周五"解析为正确区间，确认卡可改，改后落库的是改后值。
4. `ask` 档位日程遇到写操作时 `blocked` 且不执行，面板出现在待确认区。
5. 同一日程上一轮未结束时不并发启动第二轮（`skipped_busy`）。
6. `/schedule/status` 能区分"无到期任务"和"循环已停"。

## 14. 风险与未决

1. **复用 B 的 ReAct lane 的耦合度**：若 `companion_autonomy` 的 lane 与"内生欲望"状态机绑太紧，需要抽一个只接收提示词的轻量执行入口。M1 开工前先试通一条最小投递。
2. **模型额度**：日程密集时可能挤占用户对话额度。并发上限 + 让路规则是第一道闸，后续需要按天配额。
3. **"提醒"的触达方式**：当前没有 Outbox。M1 先用"面板红点 + 若窗口在前台则推 Agent 消息"，系统级通知留接口不做。
4. **循环任务的重复副作用**：靠对话记忆 + 上次结果摘要降低，但不能根除；写操作受 `ask` 档位兜底。
5. **时区**：先只支持本地时区，字段留好。

## 15. 语音侧接入（experimental，2026-11-25）

小T（语音机器人）通过独立的按需工具包使用同一个 `manage_schedule`，与主对话共用同一张表、同一份参数定义：

- **schema 同源**：`voice/read_tools.py` 的 `ScheduleArgs` 继承本工具的 `ManageScheduleArgs`，只额外收紧未知字段。不做第二份定义。
- **按需加载**：不进语音常驻核心工具（字段多、每轮 prefill 有成本），改为 `schedule` 包，并在 `_PACK_HINTS` 里加“提醒 / 日程 / 每天 / 每周 / schedule / remind”等关键词自动预加载。
- **授权口径一致**：`approval_rules` 未覆盖该工具，语音侧也不加弹窗，与主 Agent 相同。日后若要求“脚本型日程必须点按”，改 `_VOICE_AUTH_REQUIRED` 或审批表即可，`tests/test_voice_schedule.py` 会提示口径变化。
- **自然语言时间**：`parse_ts` 只认 ISO8601 与 Unix 时间戳，语音场景的“明天九点”“下周三”由模型换算；换算没把握时先 `preview` 复述确认，不猜。

证据：`docs/testing/2026-11-25-voice-schedule.md`（自动化通过，真实麦克风与真实模型未验）。
