# 伙伴智能体：最小欲望自循环实验

- 日期：2026-09-23
- 状态：Proposed，待用户确认后进入 PLAN
- 阶段：DESIGN
- 代码基线：`f670af78d58f30ffa708d565fa65ed884a3e1bea` 的普通伙伴对话
- 关联决策：`.harness/registry/decisions/2026-09-23-companion-minimal-desire-loop.md`

## 1. 要验证的唯一命题

第一版不验证“伙伴能否像人一样拥有完整欲望系统”，只验证下面这条最小命题：

> 在没有新的用户消息时，伙伴能否形成一个持续存在的未满足状态，并让这个状态自动驱动多轮“思考摘要 → 真实行动 → 结果评估 → 下一轮”。

实验成功不等于模型自称“我有欲望”。必须同时出现：

1. 一个跨循环保持同一 identity 的欲望状态；
2. 至少两轮不依赖新用户消息的连续执行；
3. 至少一个真实工具行动；
4. 工具结果确实改变下一轮判断或欲望张力；
5. 整个因果链可在伙伴窗口中实时查看并在刷新后重放。

## 2. 第一版对“欲望”的定义

第一版只有一种欲望：**降低一个重要但证据不足的问题所造成的认知张力**。

它不是人格、情绪或 SNN 神经活动，而是一个由程序持久维护的功能状态：

```text
Desire = 想达到的可验证状态 - 当前观察到的状态
```

最小数据结构：

```ts
type DesireState = {
  desireId: string;
  statement: string;       // 想弄清或推进什么
  whyNow: string;          // 为什么当前上下文使它值得处理
  successSignal: string;   // 什么证据出现时可以认为已满足
  tension: number;         // 0..1，当前未满足程度
  status: "active" | "satisfied" | "paused" | "failed";
  cycleNo: number;
};
```

关键点：欲望不能只写在提示词里。`DesireState` 由运行时持有，每一轮都重新注入；LLM 负责赋予它语义、提出行动和评价结果，程序负责让它持续存在并继续循环。

## 3. 为什么第一版不用 SNN

第一版的问题不是“用什么动力学模型”，而是能否跑通从欲望到行动再到反馈的闭环。一个标量 `tension` 已足够验证这件事。

SNN 暂不进入实现，原因是：

- 它不能替代语义层的“我想解决什么、什么算满足”；
- 它会同时引入脉冲编码、时间常数、竞争与调参，增加无法归因的失败点；
- 当前最重要的可验证性来自结构化状态、真实工具结果和事件账本，而不是更复杂的动力学。

未来若要实验 SNN，只替换 `tension` 的变化/竞争机制，不改变欲望语义、Agent 执行器、事件协议和 UI。第一版不为此提前创建抽象层。

## 4. 最小纵向用例

实验在一个已选中的伙伴对话中启动。点击“启动自循环”只是打开实验开关，不向伙伴下达具体任务。

### 4.1 欲望形成

伙伴读取三类最小上下文：

1. 当前伙伴对话中最近的事实、未解问题和承诺；
2. 当前已绑定项目的简要状态；
3. 本次循环之前产生的观察和结果。

模型只能形成一个欲望，并必须给出 `statement / whyNow / successSignal`。运行时生成 `desireId` 并保存初始 `tension`。

为了让第一个实验稳定产生真实行动，验收时使用一个**已绑定项目**的伙伴对话；未绑定对话仍可形成欲望，但只能使用现有未绑定作用域允许的能力。

### 4.2 单个循环

每一轮固定经过四个阶段：

```text
观察当前状态
  → 生成可公开的思考摘要与下一步假设
  → 复用现有 ReAct/工具链执行真实行动
  → 根据证据评价结果并更新 DesireState
```

循环的结构化产物：

```ts
type CycleReflection = {
  summary: string;         // 可公开的“在想什么”，不是隐藏思维链
  hypothesis: string;
  nextAction: string;
};

type CycleEvaluation = {
  resultSummary: string;
  evidenceRefs: string[];
  tensionBefore: number;
  tensionAfter: number;
  decision: "continue" | "satisfied" | "reframe";
  reason: string;
};
```

如果结果不足，控制器自动进入下一轮；如果证据满足 `successSignal`，欲望变为 `satisfied`；如果原问题被证伪但出现更准确的问题，则保持同一 `desireId`、更新 statement 并记录 `reframe`。

实验版不新增配额、竞争性欲望、优先级系统或复杂策略层。仍保留现有工具授权、审计和不可逆副作用边界。运行可由用户暂停或停止；异常会终止当前循环并显式展示。

## 5. 最小运行架构

```text
CompanionWindow
  └─ CompanionLoopController（新增，薄编排层）
       ├─ form_desire()        结构化 LLM 输出
       ├─ reflect_cycle()      可公开思考摘要
       ├─ run_chat()           复用现有 ReAct + 工具链
       ├─ evaluate_cycle()     结构化结果评价
       └─ ChatRunSupervisor    复用现有运行账本、SSE、重连和取消
```

### 5.1 不新建第二套 Agent 内核

`CompanionLoopController` 只负责保存欲望、串联循环和发出结构化事件。行动阶段复用现有 ReAct 循环，因此伙伴已有的模型配置、项目作用域、技能、工具、授权和审计行为保持一致。

> **实现订正（评审发现）**：控制器拿结构化事件的真实复用点是 `chat_observer.observe_chat()`（`AsyncIterator[dict]`），而不是直接调 `run_chat()`（后者是 `AsyncIterator[str]`，yield SSE 字符串）。控制器构造 `ChatRequest` 后，把 `observe_chat` 作为 `ChatRunSupervisor` 的 runner 注入，即可拿到已解析的 dict 事件。

#### 5.1.1 中间态事件处理（评审新增，必须实现）

`run_chat` 除 `token/thought/tool_start/tool_end/done` 外，还会 yield `auth_required`、`project_selection_required`、`queued`、`error`、`cancelled`。自循环内没有用户实时应答，必须显式定义策略：

- `auth_required`：**暂停循环**，发出 `companion_loop_paused`，等待用户在原“对话”页处理授权后手动“继续”。不自动拒绝、不自动批准。
- `project_selection_required`：**终止本次循环**并显式展示，提示用户先完成项目绑定（4.1 已要求实验用已绑定项目的对话）。
- `error`：终止循环，展示错误。
- `cancelled`：正常结束（用户主动停止）。
- `queued`：自循环首轮可能排队，正常等待；不视为异常。

#### 5.1.2 每轮 run 与活动槽（评审新增，必须实现）

`ChatRunSupervisor.start()` 先按 `(conversation_id, turn_id)` 查重，`chat_admission.reserve` 也按同样键幂等；`_active_by_conversation` 只允许一个活动 run。因此：

- 循环内**每一轮**构造独立 `turn_id`，规则为 `companion-loop:{desireId}:{cycleNo}`，`run_id` 每轮独立生成；
- 多轮 run **串行**复用同一 conversation 活动槽：第 N 轮 `done` 后再启动第 N+1 轮，绝不并发；
- 若 `start()` 返回 `busy`（用户回合占用了槽），本轮等待或暂停，不得强占。

#### 5.1.3 `origin` 字段与事件过滤

`ChatRequest` 增加 `origin: "user" | "companion_loop"`（默认 `user`）。`origin=companion_loop` 时：

- 内部指令**不进入用户对话历史**（前端不把 synthetic prompt 写成 assistant 消息）；
- 过滤内部每轮的 `done`，只在整条自循环结束时发出最终 `done`；
- `ChatRunSupervisor` 仍是唯一账本，但循环的领域事件（第 6 节）由控制器在 runner 内 `_emit` 进同一 run 的事件流，保证 `seq` 单调、可重放。

### 5.2 运行方式

在 `ChatRequest` 增加最小来源字段：

```ts
origin: "user" | "companion_loop"
```

`ChatRunSupervisor` 仍是唯一运行与事件账本。`origin=companion_loop` 时，观察器转入 `CompanionLoopController`；内部为每一轮构造一条不进入用户对话历史的指令，调用现有 `run_chat()`，过滤内部 `done`，只在整个自循环结束时发出最终 `done`。

第一版让自循环占用当前 conversation 的活动运行槽；启动后，同一对话的新用户回合需要先暂停/停止循环。这样不引入第二条执行 lane、租约或并发合并策略。其他伙伴对话不受影响。

### 5.3 持久化与恢复

第一版直接复用 `chat_runs` 与 `chat_run_events`：

- `DesireState`、循环阶段、工具行动和评价都作为事件写入同一个 run；
- UI 刷新或 WebView 重挂后从 `after_seq` 重放，保持顺序且不重复；
- 同一次 sidecar 进程内，断开界面不会停止循环；
- sidecar 重启后沿用现有语义标记为 `interrupted`，第一版不自动复活。跨进程持续运行是下一增量，而不是本实验成功条件。

因此第一版不新增数据库表。只有当后续需要“一个欲望跨多个 run、跨重启继续”时，再引入独立 `companion_desires` 存储。

## 6. 事件协议

在现有 `token / thought / tool_start / tool_end / done` 之外新增少量领域事件：

| 事件 | 最小字段 | UI 含义 |
|---|---|---|
| `companion_loop_started` | `run_id`, `conversation_id` | 自循环开始 |
| `desire_formed` | 完整 `DesireState` | 顶部当前欲望卡 |
| `cycle_started` | `desire_id`, `cycle_no` | 新建循环节点 |
| `cycle_reflection` | `summary`, `hypothesis`, `next_action` | “在想什么” |
| `tool_start/tool_end` | 沿用现有字段 | “欲望驱动的行动”与工具结果 |
| `cycle_evaluated` | 完整 `CycleEvaluation` | “产生的结果”与张力变化 |
| `desire_reframed` | 新旧 statement、原因 | 显示欲望修正 |
| `desire_satisfied` | 最终结果、证据 | 循环自然结束 |
| `companion_loop_paused` | `cycle_no` | 暂停在轮次边界 |

所有事件继续使用 run 内单调 `seq`。UI 不从 token 文本猜测阶段。

## 7. 前端设计

### 7.1 信息架构

> **实现订正（评审发现）**：`ui/src/CompanionWindow.tsx` 当前只是壳层（仅有顶栏 + 关闭按钮，注释写明“对话数据与 ReAct 在后续切片接入”），**没有现成页签结构可“增加”**。本节实为在空壳上**新建**页签信息架构，工作量按新建计。

伙伴窗口主区域新建两个一级页签：

- **对话**：承载当前普通伙伴对话（复用 `AgentPanel`），不把内部循环伪装成用户消息；
- **自驱轨迹**：专门展示欲望状态和循环因果链。

循环运行时，顶栏显示状态与“暂停/继续”“单步”控制。切回“对话”不会终止循环。

### 7.2 自驱轨迹页

顶部固定一张“当前欲望”卡：

- 欲望陈述；
- 当前张力；
- 满足信号；
- active / satisfied / paused / failed 状态。

下方按循环编号展示纵向轨迹。当前循环展开，旧循环默认折叠。每个循环始终包含三段：

1. **在想什么**：模型专门生成的可公开思考摘要、假设和下一步；
2. **欲望驱动的行动**：工具名、脱敏后的关键参数、执行状态；
3. **产生的结果**：结果摘要、证据引用、张力变化和 continue/satisfied/reframe 判断。

“在想什么”不展示模型隐藏思维链，也不直接把 provider 的 raw reasoning 当作产品数据。它是面向用户生成的、可持久化和可审计的 `CycleReflection`。

### 7.3 为什么不用聊天气泡承载循环

自循环可能产生很多轮。如果每一步都写成 assistant 消息，会污染对话历史、混淆“用户要求”与“伙伴自发行为”，也很难看出欲望—行动—反馈的对应关系。独立轨迹页保留同一伙伴身份，同时把内部运行变成可观察的状态机。

## 8. 现有代码复用清单

| 现有能力 | 处理方式 | 原因 |
|---|---|---|
| `CompanionWindow.tsx` | 复用壳层并**新建**页签信息架构 | 已有独立窗口；当前无页签结构，按新建计 |
| `companion:<uuid>` 会话隔离 | 复用 | 保持伙伴与主 Agent 历史隔离 |
| `run_chat()` / `observe_chat()` | 复用 | `observe_chat` 提供结构化 dict 事件，作为 supervisor runner 注入 |
| `ChatRunSupervisor` | 复用 | 已有异步运行、SQLite 事件账本、SSE 重放、取消 |
| `chatRunClient` 的 seq 去重/恢复 | 抽取后复用（需先核实其当前是否可被 companion 直接引用） | 自循环同样需要刷新重连和无重复渲染 |
| `thought` raw stream | 不作为轨迹真相源 | 阶段不可解析，且不能承诺展示隐藏思维链 |
| 旧 OrganismCore/SNN | 不复用 | 不是本实验所需，且已归档 |
| Research 委派/Trace | 不复用 | 与本实验核心无关 |

## 9. 首个增量的代码边界

建议实现仅触及：

```text
sidecar/tlb_agent/core/models.py
sidecar/tlb_agent/core/chat_observer.py
sidecar/tlb_agent/core/companion_loop.py          # 新增
sidecar/tlb_agent/server.py                       # 启动/暂停/继续端点
ui/src/CompanionWindow.tsx
ui/src/components/companion/CompanionLoopView.tsx # 新增
ui/src/components/companion/companionLoopClient.ts# 新增/复用 SSE 解析
```

`research_agent.py` 只增加 `origin=companion_loop` 对应的最小提示上下文，不复制工具循环。第一版不修改旧自主模块、不增加新表、不接 Research Agent、不实现 SNN。

## 10. 验收场景

在真实 Tauri 伙伴窗口中：

1. 选择一个已绑定项目的伙伴对话；
2. 不发送新的任务消息，点击“启动自循环”；
3. UI 出现一个带 `desireId`、张力和满足信号的欲望；
4. 伙伴自动完成至少两个 cycle，并发生至少一次真实工具调用；
5. 第二轮的 `CycleReflection` 明确引用第一轮结果或证据；
6. `tension` 随结果变化，最终可继续、重构或满足，而不是每轮随机生成新目标；
7. 刷新伙伴窗口，轨迹按相同 `seq` 恢复且不重复；
8. 暂停后不再启动下一轮，继续后从同一欲望进入下一轮；
9. 普通“对话”页历史没有被内部 synthetic prompt 污染。

满足以上九项，才证明“最小欲望 + Agent 自我循环”跑通。它仍不是完整自主伙伴：多欲望竞争、长期心智、跨重启续跑、主动感知源、习惯形成和 SNN 都留到实验结果之后再讨论。

## 11. 待用户确认的单一决策

是否接受以下实验取舍：**第一版自循环绑定到当前伙伴 conversation，运行期间占用该 conversation 的单活动 run；要继续人工对话时先暂停循环。**

接受后即可进入 PLAN，并按“控制器与事件 → 轨迹 UI → 真实工具闭环 → Tauri 验收”拆成最小实现任务。
