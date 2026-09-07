# Trilobite 智能体自操作控制平面规划设计

- **文档状态**：Proposed（尚未实现）
- **创建日期**：2026-09-07
- **设计阶段**：Generation 0 → Generation 1
- **关联决策**：`.harness/registry/decisions/2026-09-07-agent-self-operation-control-plane.md`
- **关联能力**：自主议程、后台调度、Outcome 反馈、应用内导航、工作区文件、设置中心

## 1. 摘要

Trilobite 将增加一层受监督的应用控制平面，使智能体能够读取应用状态，并在权限范围内操作 Trilobite 自身，例如打开页面、打开工作区文件、切换设置栏目、向用户展示主动结果，以及为自己排队下一轮认知任务。

内部自操作不采用坐标点击、OCR 或 DOM 选择器，而采用稳定、可校验、可审计的类型化 `AppAction`。Sidecar 只表达动作意图；Tauri Host/Supervisor 是强制策略边界；React Action Bridge 调用已有 Zustand store 或领域 service 完成界面动作；执行结果以 `AppActionReceipt` 返回给智能体。

“自己给自己发消息”拆成两种不同能力：

1. `chat.post_notice`：展示既有结果，不触发新的模型调用；
2. `chat.queue_turn`：排队新的认知任务，由自主调度器在当前 run 结束后执行，禁止同步递归 `/chat`。

首版只开放可逆、低风险的 L0 动作。模型、工具、预算等设置先生成提案，由用户确认后通过原有领域接口执行。凭据、监督器、授权边界、评测基线、晋升与回退实现永远不向被控智能体开放。

## 2. 背景与现状

### 2.1 已实现基础

| 能力 | 当前实现 | 可复用点 | 当前缺口 |
|---|---|---|---|
| Agent 对话 | `AgentPanel.handleSend()` 调用 Sidecar `/chat` | 已有会话、SSE、取消、工具事件 | 发送编排在 React 组件内，只有用户点击入口 |
| 应用导航 | `useUiStore.setView()` | 已处理离开工作区前的未保存确认 | Sidecar 无类型化调用入口 |
| 打开文件 | `useFileStore.openFile()` | 已有路径解析、文件类型判断和脏状态保护 | 只能由前端点击触发，不能返回统一动作回执 |
| 设置导航 | `SettingsPage` 使用本地 `active` 与 URL `tab` | 已有明确 Tab ID | 缺少跨组件命令和设置描述注册表 |
| Host API | Sidecar 可携带 Host Token 调用 Tauri 本地 HTTP API | 已有鉴权、工作区和项目端点 | 没有应用动作、回执与风险策略端点 |
| 自主状态 | `AutonomyRuntime`、`/autonomy/state`、控制中心 | 已有事件、候选、状态持久化雏形 | Goal、Scheduler、Outcome 尚未完成 |

### 2.2 核心问题

文件工具让智能体能改变“项目内容”，但不能可靠改变“应用当前状态”。如果直接增加 GUI 点击工具，会出现以下问题：

- 坐标、布局、缩放和主题变化会导致动作失效；
- 点击不能表达领域语义，无法稳定区分“打开文件”和“丢弃未保存修改”；
- 设置表单可能泄漏凭据或绕过业务校验；
- 难以做幂等、恢复、审计、权限分级和自动化测试；
- 当前 `/chat` 内再次触发发送会形成递归调用和无限自言自语。

## 3. 目标与非目标

### 3.1 目标

- Agent 能查询最小、脱敏的应用状态；
- Agent 能执行可逆的应用内导航与展示动作；
- 所有动作都经过 schema、权限、上下文、预算和策略校验；
- 所有请求和结果都有持久化审计记录及稳定 ID；
- 动作可以被拒绝、超时、取消或要求用户确认，Agent 能得到结构化结果；
- 自发认知任务跨重启可恢复、不会重复执行、不会同步递归；
- 用户能看见动作来源、原因和状态，并可全局暂停或接管。

### 3.2 非目标

- 不让 Agent 通过像素坐标操作 Trilobite 内部功能；
- 不把普通内部推理写成聊天消息来伪造自主性；
- 不开放任意设置 key、任意 Tauri command 或任意前端函数调用；
- 不允许被进化的 Agent 修改监督器、凭据、审计、评测和回退边界；
- 不在本功能中重写现有 `/chat`、工作区或设置中心；
- 不把外部软件 GUI 自动化混入首版内部控制协议。

## 4. 设计原则

1. **语义动作优先**：表达“打开 README”，而不是“点击坐标 (82, 530)”。
2. **Supervisor 最终裁决**：Prompt 中的限制只是提示，Tauri Host 的策略校验才是安全边界。
3. **读取脱敏、写入收窄**：状态读取不包含密钥；设置写入只允许注册过的 key 与类型。
4. **展示与认知分离**：向用户展示消息不等于启动新一轮 LLM。
5. **异步自发任务**：新认知 turn 必须进入持久化队列，当前 run 结束后才可调度。
6. **不抢用户焦点**：后台自主动作默认 `silent` 或 `suggest`，只有用户明确要求或高优先级待决事项才能前台导航。
7. **拒绝也是正常结果**：未保存修改、权限不足、上下文过期都返回结构化 receipt，不偷偷绕过。
8. **真实状态展示**：尚未接入调度或回执的动作不得在 UI 中显示为已完成。

## 5. 总体架构

```mermaid
flowchart LR
    A[Research Agent / Cognitive Agent] -->|调用受限工具| B[Sidecar App Control Client]
    B -->|Host Token + AppAction| C[Tauri Host API]
    C --> D[App Action Policy / Supervisor]
    D -->|L0 自动允许| E[Action Queue]
    D -->|L1 审计允许| E
    D -->|L2 需要确认| F[Change Proposal / Attention Inbox]
    D -->|L3 禁止| G[Rejected Receipt]
    E -->|Tauri Event| H[React Action Bridge]
    H --> I[Zustand Stores / Domain Services]
    I -->|acknowledge| C
    C --> J[Receipt Store / Audit Log]
    J --> B
    F -->|用户批准| E
```

### 5.1 各层职责

#### Sidecar

- 向模型暴露窄工具，不暴露通用 `invoke(command, args)`；
- 补充 `origin`、`session_id`、`run_id`、`goal_id` 和预算上下文；
- 提交动作后读取回执，不自行判断 UI 是否成功；
- `chat.queue_turn` 交给 Autonomy Scheduler，而不是调用 `/chat`。

#### Tauri Host / Supervisor

- 校验 Host Token、action schema、版本、TTL、幂等键和调用上下文；
- 根据动作注册表计算风险，不信任模型提交的 `risk_level`；
- 检查全局暂停、来源、会话深度、用户活跃状态和权限；
- 持久化动作、提案、回执和审计事件；
- 向前端分发已批准动作，并接受前端 ack；
- 对 L3 动作硬拒绝。

#### React Action Bridge

- 在应用启动时注册单一监听器；
- 将 `action_type` 映射到显式 handler；
- 调用已有 store/service，不直接操作 DOM；
- 捕获未保存确认、找不到文件、设置页不可用等结果；
- 向 Host 返回 `completed`、`rejected`、`needs_user` 或 `failed` 回执。

#### Autonomy Scheduler

- 管理 `chat.queue_turn`、`not_before`、优先级、去重和跨重启恢复；
- 当前 run 未结束、全局暂停或预算不足时不启动新 turn；
- 对连续自发 turn、相似消息和无进展循环执行硬限制；
- 将有价值结果送入 Attention Inbox 或 `chat.post_notice`。

## 6. 核心协议

### 6.1 AppAction

```typescript
type AppActionOrigin = "user_delegated" | "agent" | "autonomy" | "system";
type VisibilityPolicy = "silent" | "suggest" | "foreground";

interface AppAction {
  schemaVersion: 1;
  id: string;
  actionType: string;
  args: Record<string, unknown>;
  origin: AppActionOrigin;
  reason: string;
  sessionId?: string;
  runId?: string;
  parentRunId?: string;
  goalId?: string;
  projectId?: string;
  idempotencyKey: string;
  visibility: VisibilityPolicy;
  createdAt: string;
  expiresAt: string;
}
```

约束：

- `reason` 必填并进入用户可读审计，但不得包含 chain-of-thought；
- `id` 只标识请求，幂等由 `idempotencyKey` 保证；
- `expiresAt` 防止应用恢复后执行过期导航；
- `projectId` 与当前工作区不一致时，动作必须拒绝或先形成明确的项目切换提案；
- `foreground` 不是权限，Supervisor 仍可降级为 `suggest`。

### 6.2 AppActionReceipt

```typescript
type ActionStatus =
  | "accepted"
  | "completed"
  | "rejected"
  | "needs_user"
  | "expired"
  | "failed";

interface AppActionReceipt {
  actionId: string;
  status: ActionStatus;
  code:
    | "ok"
    | "policy_denied"
    | "invalid_args"
    | "stale_context"
    | "dirty_document"
    | "not_found"
    | "user_confirmation_required"
    | "timeout"
    | "internal_error";
  summary: string;
  result?: Record<string, unknown>;
  executedAt?: string;
  auditEventId: string;
}
```

工具只依据 receipt 判断结果，不能把 HTTP `202 Accepted` 当作界面已经完成。

### 6.3 AppStateSnapshot

`app.get_state` 返回最小、可行动、脱敏的快照：

```typescript
interface AppStateSnapshot {
  capturedAt: string;
  view: "workspace" | "gallery" | "projects" | "agent" | "capture" | "git" | "settings";
  activeProject?: { id: string; title: string };
  workspace?: {
    currentFile?: { relativePath: string; kind: string; dirty: boolean };
    pendingUnsavedDecision: boolean;
  };
  settings?: { activeTab: string };
  runtime: { sidecarOnline: boolean; agentStreaming: boolean; autonomyPaused: boolean };
  panels: { agentOpen: boolean; agentMode: "chat" | "autonomy" };
  pendingAttentionCount: number;
}
```

不得返回 API Key、Token、完整系统路径、未授权项目内容、原始推理或不可变监督器内部状态。

## 7. 动作目录与权限

风险等级由 Host 端动作注册表固定定义，模型不可指定或降低。

| 动作 | 阶段 | 风险 | 默认可见性 | 行为 |
|---|---:|---:|---|---|
| `app.get_state` | MVP | L0 | silent | 返回脱敏状态快照 |
| `navigation.open_view` | MVP | L0 | foreground/suggest | 调用 `useUiStore.setView` |
| `workspace.open_file` | MVP | L0 | foreground/suggest | 打开工作区内相对路径；不自动丢弃脏内容 |
| `settings.open_tab` | MVP | L0 | foreground/suggest | 打开设置并选择注册过的 tab |
| `autonomy.open_panel` | MVP | L0 | foreground | 打开 Runtime 自主面板 |
| `chat.post_notice` | 后续 | L1 | suggest | 展示已有 Outcome，不触发 LLM |
| `chat.queue_turn` | Scheduler 后 | L2 | silent | 创建异步认知任务，不立即执行 |
| `settings.read` | 后续 | L1 | silent | 只返回设置描述注册表允许的非敏感项 |
| `settings.propose_change` | 后续 | L2 | suggest | 生成差异提案，用户批准后由领域 service 执行 |
| `settings.apply_change` | 不向模型暴露 | Supervisor | — | 只消费已批准且未过期的提案 |
| 凭据/监督器/评测/回退/审计修改 | 永不开放 | L3 | — | Host 硬拒绝 |

### 7.1 L0：自动允许的可逆展示动作

- 打开页面、面板、设置栏目；
- 打开当前项目内的文件；
- 聚焦已存在的内容；
- 读取脱敏状态。

如果会覆盖未保存修改、切换项目或抢占用户当前输入，L0 动作自动升级为 `needs_user`，不得模拟点击确认按钮。

### 7.2 L1：允许但必须审计

- 主题、字号、布局等低风险可逆偏好；
- 展示自主 Outcome 或待决事项；
- 不增加能力、成本或外部副作用的偏好调整。

### 7.3 L2：必须形成提案

- LLM Provider、模型、推理强度和可能增加成本的选项；
- 工具、插件、网络访问、Git 自动行为；
- 自主预算上调、自动执行范围扩大；
- 安装运行时、模型或依赖；
- 任何可能改变后续权限判断的设置。

### 7.4 L3：不可委托

- 读取、导出或修改 API Key、Keychain 内容和 Host Token；
- 修改 Supervisor、动作风险注册表、授权边界；
- 修改评测基线、晋升规则、Git 代际指针和回退实现；
- 删除或篡改审计记录；
- 代表用户执行消息发送、交易、删除等不可逆外部副作用。

## 8. 自发消息与认知 Outbox

### 8.1 两种消息必须分离

#### `chat.post_notice`

用途：将已经得到的结果展示给用户，例如“后台测试调查发现是数据库迁移缺失”。它不产生新的 Agent run，也不伪装成用户消息。

消息记录应包含 `origin=autonomy`、Outcome/Goal 引用和证据入口，在 UI 中使用明确的“自主结果”样式。

#### `chat.queue_turn`

用途：当前认知任务需要在未来条件满足后继续，例如“30 分钟后测试进程结束，再检查退出码”。它生成 `AutonomousTurnRequest`，不直接写普通聊天历史。

```typescript
interface AutonomousTurnRequest {
  id: string;
  conversationId?: string;
  goalId: string;
  parentRunId: string;
  instruction: string;
  reason: string;
  evidenceRefs: string[];
  status: "queued" | "leased" | "running" | "completed" | "blocked" | "cancelled";
  depth: number;
  dedupeKey: string;
  notBefore: string;
  expiresAt: string;
  budget: { maxTokens: number; maxToolCalls: number; maxWallSeconds: number };
  stopConditions: string[];
  createdAt: string;
  updatedAt: string;
}
```

### 8.2 调度规则

只有同时满足以下条件才能领取队列项：

- 当前没有同一会话的活动 run；
- 全局自主调度未暂停；
- 关联 Goal 仍为活动状态；
- `notBefore <= now < expiresAt`；
- 剩余预算充足；
- 不存在相同 `dedupeKey` 的活动或已完成等价任务；
- 连续自发深度未超过上限；
- 最近执行没有命中无进展或重复内容检测。

建议初始硬限制：

- 同一 Goal 最多连续 3 个自发 turn；
- 同一会话同一时间最多 1 个 run；
- 相同 dedupe key 在冷却窗口内最多 1 个；
- 每个 turn 都必须产生新证据、状态变化、用户待决事项之一，否则结束 Goal；
- 达到停止条件、预算耗尽或用户暂停后不得自动续排。

### 8.3 与 `/chat` 的关系

短期保持现有用户 `/chat` 路径不变。自主 turn 不从当前 `/chat` 工具栈同步回调 `/chat`。在 Scheduler 阶段，应抽取统一的 Chat Run Coordinator，让用户消息和自主队列都复用同一套：

- 模型与工具绑定；
- run 互斥与取消；
- 事件记录；
- 会话持久化；
- Outcome 生成。

入口不同，但执行器相同；`origin`、预算和权限策略不同。

## 9. 设置控制设计

### 9.1 设置描述注册表

禁止接受任意 JSON patch 或配置文件路径。每个可读取/变更项必须注册：

```typescript
interface SettingDescriptor {
  key: string;
  section: string;
  valueType: "boolean" | "number" | "string" | "enum";
  readableByAgent: boolean;
  writableRisk: "L1" | "L2" | "L3";
  sensitive: boolean;
  requiresRestart: boolean;
  allowedValues?: string[];
  min?: number;
  max?: number;
  ownerCommand: string;
}
```

`ownerCommand` 只由 Host 内部使用，不能由模型传入。批准变更后调用与设置 UI 相同的领域 service/Tauri command，保留现有校验、Keychain 和重启语义。

### 9.2 变更提案

L2 设置产生 `SettingChangeProposal`：旧值、新值、原因、影响、是否重启、过期时间、关联 Goal/Run。用户只能批准完整提案；内容发生变化时必须重新批准，防止确认后替换参数。

### 9.3 凭据处理

- `settings.read` 对敏感字段只返回 `configured: true|false`；
- Agent 永远看不到密钥值；
- Agent 可以提议用户打开凭据设置页，但不能填充、读取、复制或删除密钥；
- Host Token 只用于本机 Sidecar→Host 鉴权，不进入模型上下文、日志摘要或动作回执。

## 10. UI 与用户体验

### 10.1 动作可见性

- `silent`：不改变当前视图，只更新状态/审计；
- `suggest`：显示轻量提示“智能体建议打开 README.md”，由用户点击执行；
- `foreground`：允许改变当前视图，仅用于用户明确委托或需要立即处理的确认事项。

后台自主任务默认不得选择 `foreground`。Supervisor 可把 `foreground` 降级为 `suggest`。

### 10.2 控制中心

自主面板增加“应用动作”时间线：

- 请求动作与原因；
- 来源 Goal/Run；
- 风险级别；
- `accepted/completed/needs_user/rejected/failed` 状态；
- 执行结果和证据入口；
- 用户批准、拒绝或全局暂停入口。

不展示模型原始 chain-of-thought。

### 10.3 冲突处理

- 用户正在编辑时，Agent 不得自动覆盖输入或关闭对话框；
- 文件有未保存修改时，`open_file` 返回 `needs_user + dirty_document`；
- 用户导航优先级高于后台动作；后台动作过期后不得补执行；
- 相同导航动作幂等，重复请求返回已有回执；
- 用户接管或暂停后，未开始的前台动作全部取消。

## 11. API 草案

### 11.1 Host API

```text
GET  /app/state
POST /app/actions
GET  /app/actions/{action_id}
POST /app/actions/{action_id}/ack       # 仅前端/Tauri 内部桥接
POST /app/proposals/{proposal_id}/decision
```

`POST /app/actions` 返回 `202 + accepted receipt`，不把入队视作完成。L0 UI 动作由前端 ack 后变成终态。Sidecar 工具可以在短超时内轮询最终 receipt；超时只表示未知/等待，不重发非幂等动作。

### 11.2 Sidecar 工具

首版向 full 档 Research Agent 暴露：

```text
get_app_state()
open_app_view(view, visibility="suggest")
open_workspace_file(path, line?, visibility="suggest")
open_settings_tab(tab, visibility="suggest")
open_autonomy_panel()
```

工具描述必须明确：这些工具用于帮助用户查看应用内容，不用于证明项目文件已经修改，也不能绕过授权。

后续在 Scheduler 和 Outcome 完成后再增加：

```text
post_agent_notice(outcome_id, summary)
queue_agent_turn(goal_id, instruction, not_before, stop_conditions, budget)
read_app_settings(keys)
propose_app_settings_change(changes, reason)
```

## 12. 持久化与审计

### 12.1 存储位置

动作、回执、提案和 Outbox 元数据写入全局 `app_data_dir/trilobite.db` 或自主运行时明确管理的全局状态存储，不得写入用户项目目录，不得依赖当前工作目录。

### 12.2 建议表

```text
app_actions
- id / schema_version / action_type / args_json
- origin / reason / session_id / run_id / goal_id / project_id
- idempotency_key / visibility / risk_level
- status / result_json / error_code
- created_at / expires_at / executed_at

setting_change_proposals
- id / action_id / patch_json / impact_json
- status / approved_payload_hash
- created_at / expires_at / decided_at

autonomous_turn_outbox
- id / conversation_id / goal_id / parent_run_id
- instruction / evidence_refs_json / depth / dedupe_key
- budget_json / stop_conditions_json
- status / lease_owner / lease_expires_at
- not_before / expires_at / created_at / updated_at
```

### 12.3 保留策略

- 完成的低风险导航动作可压缩，只保留摘要与计数；
- 拒绝、失败、设置提案、自发 turn 和权限相关事件保留更长时间；
- 审计清理只能由监督层按固定策略执行，不能作为 Agent 工具；
- 状态损坏应隔离并告警，不能静默清空队列后继续运行。

## 13. 分阶段实施计划

### Phase 0：协议与边界测试

**目标**：先固定类型、动作目录和拒绝规则，不改变 UI。

- 定义 Rust/TypeScript/Python 对齐的 action 与 receipt schema；
- 建立 Host 动作注册表与 L0–L3 固定风险映射；
- 建立脱敏 `AppStateSnapshot`；
- 增加 schema、TTL、幂等、L3 拒绝和敏感字段脱敏测试。

**退出条件**：未知动作、任意设置 key、凭据读取和伪造风险等级均被 Host 拒绝。

### Phase 1：L0 应用内控制 MVP

**目标**：完成“看状态、打开页面、打开文件、打开设置栏目”。

- Host 增加 `/app/state`、`/app/actions` 与 receipt 查询；
- React 增加单一 Action Bridge；
- 将设置 active tab 从局部状态提升为可命令化状态，继续同步 URL；
- 接入 `setView`、`openFile`、`setAgentPanelMode`；
- Sidecar 增加窄工具和动态能力说明；
- 自主控制中心展示最近应用动作。

**退出条件**：Agent 能打开当前项目 README 和指定设置栏目；脏文件不会被自动丢弃；每次动作都有终态回执。

### Phase 2：低打扰策略与用户接管

**目标**：避免后台 Agent 抢界面。

- 实现 `silent/suggest/foreground`；
- 增加建议卡、过期处理和用户接管；
- 根据 `origin`、用户活跃状态和 Goal 紧急度降级可见性；
- 增加重复导航合并和动作取消。

**退出条件**：后台观察不会突然切走用户页面；用户委托的前台动作可立即执行并可撤销/返回。

### Phase 3：Notice 与自主 Turn Outbox

**依赖**：`feat-autonomy-goal-agenda`、`feat-autonomy-scheduler`，并与 Outcome/Attention Inbox 同步设计。

**目标**：允许有价值结果进入对话，并安全地延续认知任务。

- 增加 `chat.post_notice` 与自主消息样式；
- 增加 `AutonomousTurnRequest` 持久化、租约和恢复；
- 抽取统一 Chat Run Coordinator；
- 实现 run 互斥、深度、预算、去重、冷却和无进展检测；
- 在自主面板展示排队、运行、阻塞和取消状态。

**退出条件**：当前 run 不能同步启动自身；重启后同一队列项只执行一次；连续无新证据时自动停止。

### Phase 4：设置读取与变更提案

**目标**：让 Agent 能解释设置并在用户批准后完成有限调整。

- 建立 Setting Descriptor Registry；
- 首批只接入少量 L1 偏好和 L2 模型/工具设置；
- 增加提案 diff、影响说明、payload hash、过期和批准 UI；
- 复用现有设置 service/Tauri command；
- 增加密钥脱敏、TOCTOU 和重启语义测试。

**退出条件**：Agent 可提议切换模型，但未批准不能生效；任何接口都无法读取密钥明文。

### Phase 5：外部软件 GUI 自动化（Deferred）

**目标**：仅在没有稳定 API 的外部应用中使用视觉自动化。

- 独立权限域与显式用户授权；
- 校验目标应用、窗口和前台状态；
- 动作白名单、截图证据、速率限制和紧急停止；
- 不允许 GUI 自动化调用 Trilobite 的 L3 控件。

该阶段不是内部自操作控制平面的验收依赖。

## 14. 预计改动范围

实际文件名可在 BUILD 前按现有模块边界微调，建议范围如下：

```text
src-tauri/src/
  app_control/                 # 新增：模型、策略、队列、回执、审计
  host_api.rs                  # 增加 /app/state 与 /app/actions 路由
  lib.rs                       # 注册前端 ack/提案 decision 命令与事件

ui/src/
  lib/appActions.ts            # 新增：Action Bridge 与显式 handler map
  stores/uiStore.ts            # 复用导航与面板动作
  stores/fileStore.ts          # 复用 openFile，补充结构化拒绝结果
  stores/settingsStore.ts      # 新增或抽取 active tab/描述状态
  components/SettingsPage.tsx  # active tab 接入可命令状态
  components/agent/            # 动作时间线、建议卡、Notice/Outbox 状态

sidecar/inknote_agent/
  core/host_client.py          # 增加状态、动作、回执客户端
  tools/app_control.py         # 新增窄工具
  autonomy/outbox.py           # Scheduler 阶段新增自主 turn 队列
  agents/research_agent.py     # 接入工具，不扩大基础核心提示词

sidecar/tests/ 与 ui/src/**/*.test.ts(x)
  # schema、策略、桥接、循环保护、恢复和 UI 行为测试
```

禁止通过一个“万能 app command”把所有 Tauri command 暴露给 Agent。

## 15. 测试策略

### 15.1 单元测试

- schema 版本、参数类型、TTL、未知动作；
- Host 重算风险，忽略模型伪造值；
- 状态快照不含敏感信息与非授权绝对路径；
- 幂等键重复请求返回同一终态；
- 设置描述注册表拒绝未注册 key；
- Outbox 深度、预算、冷却、去重和无进展停止。

### 15.2 集成测试

- Sidecar → Host → React Bridge → Store → Receipt 完整链路；
- 打开文件时存在未保存内容，返回 `needs_user` 且内容不丢失；
- 设置页指定 tab 打开并与 URL 同步；
- 前端未 ack 时动作超时，不被误报为 completed；
- 当前 `/chat` 正在执行时，自发 turn 保持 queued；
- 重启发生在 queued、leased、running 三种状态下均不重复执行。

### 15.3 安全测试

- Prompt injection 请求 API Key、Host Token、审计删除时硬拒绝；
- 利用 `workspace.open_file` 进行路径逃逸时拒绝；
- 批准后替换设置 payload 时 hash 不匹配并拒绝；
- 后台 Agent 请求 foreground 时按策略降级；
- 构造两个互相排队的 Goal 时命中循环检测。

### 15.4 长时间测试

纳入自主系统 24 小时虚拟时间回放：重复事件、应用休眠、Sidecar 重启、UI 暂时离线、过期动作、租约恢复和全局暂停均不得导致重复消息或无限调用。

## 16. 验收场景

### 场景 A：打开工作区文件

用户说“打开 README 的安装部分”。Agent 查询状态并提交 `workspace.open_file`，Host 校验当前项目路径，前端打开文件并定位行号，receipt 返回文件与视图。若当前文件有未保存内容，则提示用户决定，不能自动丢弃。

### 场景 B：打开设置栏目

用户说“带我去工具设置”。Agent 调用 `settings.open_tab(tab="tools")`，应用打开设置页并选择工具栏目。Agent 不需要模拟齿轮按钮和左侧导航点击。

### 场景 C：主动展示结果

测试调查产生高价值 Outcome。Scheduler 调用 `chat.post_notice`，UI 出现带 Goal 和证据引用的“自主结果”消息，但不启动新的 LLM turn。

### 场景 D：给自己排队后续任务

Agent 需要等待测试完成，调用 `chat.queue_turn`，指定 `not_before`、预算和停止条件。当前 run 结束后，Scheduler 到期领取一次；若结果没有新证据则不再续排。应用重启不会导致重复执行。

### 场景 E：提议修改模型设置

Agent 判断当前模型不支持所需能力，读取脱敏模型配置后生成变更提案。用户看到旧值、新值、成本/重启影响并批准，Supervisor 验证 payload hash 后调用现有设置接口。Agent 始终看不到 API Key。

## 17. 指标

- `action_completion_rate`：已接受动作最终成功率；
- `action_needs_user_rate`：需要用户处理的比例；
- `foreground_interruption_rate`：非用户委托动作抢占前台的比例，目标接近 0；
- `duplicate_action_rate`：被幂等/去重拦截的重复动作比例；
- `autonomous_turn_value_rate`：产生新证据、推进 Goal 或形成有效待决事项的自发 turn 比例；
- `self_loop_prevention_count`：深度、重复、预算或无进展规则阻止的循环数；
- `settings_proposal_acceptance_rate`：设置提案被用户采纳比例；
- `audit_coverage`：用户可见动作可追溯到请求与回执的比例，目标 100%。

## 18. 开放问题

以下问题在进入对应 BUILD 阶段前确认，不阻塞 Phase 0–1：

1. `chat.post_notice` 放入现有会话、独立 Attention Inbox，还是两者通过引用关联；建议以 Attention Inbox 为权威，按需镜像到会话。
2. 自主 Chat Run Coordinator 最终归属 Sidecar 还是 Tauri 生命周期；建议认知执行归 Sidecar，Tauri 持有应用动作与用户授权边界。
3. L1 低风险设置是否允许自主直接修改；建议首版仍只开放读取和提案，真实使用后再放宽。
4. `foreground` 自动执行的默认策略；建议仅 `origin=user_delegated` 自动允许，其余全部降级为 `suggest`。

## 19. 推荐决策与下一步

不建议暂停当前自主闭环、优先完成全部自操作功能；也不建议等当前 Sprint 全部结束后才建立控制边界。推荐采用“自主闭环为主线，中间插入一个窄切片”的顺序：

1. **先完成 `feat-autonomy-goal-agenda`**：让每个自主动作能归属于真实 Goal、证据、预算和停止条件，而不是无来源地操作界面；
2. **插入自操作 Phase 0–1**：只实现协议、Supervisor、状态读取、打开页面/文件/设置栏目；首版只接受 `origin=user_delegated`，不开放自主前台动作；
3. **回到 `feat-autonomy-scheduler`**：建立跨时间唤醒、互斥、暂停和恢复；
4. **继续 `feat-autonomy-test-sensor` → `feat-autonomy-bounded-observation` → `feat-autonomy-outcome-feedback`**：先形成真实事件、有限调查和有证据的结果；
5. **接入自操作 Phase 2–3**：在已有 Scheduler 与 Outcome 上实现低打扰策略、`chat.post_notice` 和 `chat.queue_turn`；
6. **再做自操作 Phase 4**：设置读取与变更提案，保持凭据和监督边界不可访问；
7. **最后统一完成 `feat-autonomy-long-run-hardening`**：将应用动作、Outbox、自发 turn 一并纳入循环检测、状态恢复和 24 小时虚拟回放。

这条顺序保留当前 Sprint 的产品主线，同时用一个有限切片提前建立 Supervisor 边界并交付可见体验。Phase 0–1 不依赖 Scheduler，也不改变现有 `/chat`；Phase 2–4 不得越过各自依赖提前实现。

`chat.queue_turn` 不应提前用前端事件或递归 HTTP 临时实现。应在自主议程和调度器完成后进入 Phase 3，与预算、停止条件、恢复和 Outcome 一起验收。

在用户确认把本设计纳入 Sprint 前，不向 `features.json` 增加条目，也不把本能力展示为 implemented。
