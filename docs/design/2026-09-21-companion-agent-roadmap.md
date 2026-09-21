# 伙伴智能体：分期实施排期规划（Roadmap）

- 日期：2026-09-21
- 状态：**Proposed / 排期基线，待用户批准后由新对话（PLAN 阶段）落地为 `features.json` 条目**
- 定位：把 `.harness/registry/decisions/2026-09-19-companion-agent-executable-design.md`（主设计）与
  `docs/design/2026-09-20-companion-ui-and-window-system.md`（UI 设计）收敛为**可交接、可分期执行**的排期文档。
- 本文档**不是**实现设计，不替代主设计；冲突时以主设计为准，本文只裁决"先做什么、后做什么、做到什么算完成"。
- 本文档**不修改** `features.json`、不改 Sprint 状态；PLAN 阶段才登记。

---

## 0. 一页速览

| 期 | 名称 | 一句话目标 | 用户可感知的变化 | 预估规模 |
|---|---|---|---|---|
| **P0** | 前置收口 | 把上一期 Sprint 签收干净，不留悬空账 | 无（工程卫生） | 小 |
| **P1** | 能后台干活 | 伙伴能在你不在时，自主完成一次真实取证并产出证据 | "它真的自己做了事，不是只提了个问题" | **大（核心）** |
| **P2** | 能自己决定推进什么 | 经理闭环：自己挑事、自己决定继续/转向/等待/问你 | "它自己知道下一步该干嘛" | **大（核心）** |
| **P3** | 能看见 | 主窗口内的 Workstream 工作台 + 协作轨迹 | "我能看懂它在忙什么、为什么需要我" | 中 |
| **P4** | 能跨时间记得你 | 自动召回 + 伙伴上下文长期生效 | "它记得我上次说过什么" | 中 |
| **P5** | 独立常驻 | Orb + Quick Panel + 独立控制中心 + 多窗口 | "关掉主窗口它还在" | **大（高风险）** |
| **P6** | 会适应 | SNN 接入 + 反馈学习 + 自我改进融合 | 无强感知（内部质量） | 中 |

**关键裁决（本次）**：

1. **UI 走"先主窗口内 Workstream 视图，后独立常驻窗口"**——P3 做主窗口内视图，P5 才做 Orb/多窗口。理由：P5 要动 Rust Host（多窗口 label、托盘生命周期、单实例、无孤儿进程），风险与工程量比 P3 高一个量级，不应阻塞"伙伴会推进"这个核心价值。
2. **MVP 纵向闭环 = P1 + P2**。P2 结束即"伙伴 MVP"达成：模糊方向 → 自主操作化 → 后台取证 → 结果回流 → 再决定，且无需用户补写规格或喊"继续"。
3. **Manager 闭环 + AchievementReview 放第二期（P2）的含义**：P1 只做到"能执行一次后台任务并结构化返回结果"，**不做**候选生成、优先级、状态机、成就复盘。P1 结束时伙伴还不会自己挑事——它需要一个外部触发（如用户明确设的目标）才能动。P2 才装上"经理大脑"。
4. **P5（独立常驻）与 P6（SNN/自我改进）都不是 MVP 阻塞项**，可在 P2/P3 之后按价值重排。

---

## 1. 引用与依据

### 1.1 设计文档（执行基线）

| 文档 | 作用 |
|---|---|
| `.harness/registry/decisions/2026-09-19-companion-agent-executable-design.md` | **主设计基线**：领域模型、状态机、双角色架构、切片、验收用例 |
| `.harness/registry/decisions/2026-09-20-companion-research-delegation-boundary.md` | 经理—执行者委派边界（单 owner、禁止递归、执行租约、前台接管） |
| `.harness/registry/decisions/2026-09-20-companion-tool-parity-visible-trace.md` | 工具同构（不因角色裁剪）+ 协作轨迹可见（DelegationTrace） |
| `docs/design/2026-09-20-companion-ui-and-window-system.md` | UI 设计基线：窗口层级、信息架构、会话隔离、通知 |
| `.harness/registry/decisions/2026-09-20-companion-independent-ui.md` | UI ADR：独立入口/控制中心/对话空间 |
| `docs/design/assets/2026-09-20-companion-ui-concept.png` | 视觉概念图 |

### 1.2 来源决策历史（保留，不替代）

- `.harness/registry/decisions/2026-09-14-user-companion-context.md`（UserContext / Concern / ContextAssembler / DialogueDecision / Feedback）
- `.harness/registry/decisions/2026-09-14-companion-investigator-boundary.md`（伙伴 ≠ 一段 INVESTIGATE 提示词）
- `.harness/registry/decisions/2026-09-13-directed-research-loop.md`（用户主题驱动的研究闭环）
- `docs/research/2026-09-15-rsi-advice-backlog.md`（R1–R4 自我改进建议，待融合）

> ⚠️ **已知文档缺陷**（P0 处理）：上述 `2026-09-14-user-companion-context.md` 与 `2026-09-13-directed-research-loop.md` 两份文件**正文 H1 标题与文件名日期互换**（`-14-` 文件里装的是 `-13-` 的标题，反之亦然）。主设计第 0 节引用它们时沿用了错误标题。PLAN 前需修正或在主设计加映射表，否则按日期回查会查错文件。

### 1.3 代码事实（2026-09-21 于 HEAD `e5ca1c4` 核对）

- `sidecar/tlb_agent/companion/` — **不存在**（需新建）
- `sidecar/tlb_agent/agents/loop_kernel.py` — **不存在**（需抽取）
- `WorkspaceExecutor._investigate` — `autonomy/organism/adapters/workspace.py:237`；取证前生成 `follow_up_questions`
- `OrganismService._record_discovery` — `autonomy/organism/service.py:938`；按 `question` 字符串去重，命中即 `return`，**不用新证据更新**
- `run_chat` — `agents/research_agent.py:2073`（文件 2853 行，函数约 780 行，耦合前台消息/技能/授权/SSE）
- tier tiny 分支 — `research_agent.py:2143`；tiny 档**丢失用户记忆注入**
- 功能权威：`.harness/state/features.json`；阶段目标：`.harness/state/current-sprint.md`

---

## 2. P0 · 前置收口（无新功能）

**为什么必须先做**：上一期 Sprint 的完成标准**未达成**，直接切新 Sprint 会让 3 个验收条目永久悬空（`features.json` 只允许 `false → true`，禁止删条目）。

### 2.1 事实

`features.json`（122 条）实测：

| 分组 | 结果 |
|---|---|
| `feat-proc-*`（8） | ✅ 全 PASS |
| `feat-opt-*`（5） | 4 PASS，**`feat-opt-context-verify` FAIL** |
| `feat-process-*`（3） | 2 PASS，**`feat-process-guidance-verify` FAIL** |
| `feat-chat-context-usage-meter` | **FAIL** |

即**功能全部实现，缺口集中在 3 个"验收"条目**。

### 2.2 任务

| 任务 | 内容 | 证据要求 |
|---|---|---|
| P0-1 | 收口 `feat-opt-context-verify` | `tests/test_context_injection_once.py` 8 passed（已跑通） |
| P0-2 | 收口 `feat-chat-context-usage-meter` | `tests/test_context_usage.py` 4 passed；**建议补 `ContextUsageMeter.tsx` 组件测试**（当前无专门 UI 用例） |
| P0-3 | 收口 `feat-process-guidance-verify` | 需**行为评测**：给 Agent 一个 discover 场景，观察是否真实调用 `add_project_requirements`（规格 §12 第 1 条明确要求行为证据，单测不足） |
| P0-4 | 修两份来源文档标题/日期互换 | 文档级修正 |
| P0-5 | 处置悬空任务 `B5`（`REQ-CONV-MEMORY` 第 5 切片，看板 `todo`，但需求已被标 `done`） | 建议**并入 P4**（B5 的自动召回正是伙伴"记得上次决定"的地基）；需求状态需相应回改 |
| P0-6 | 修两个存量问题（各一行，快修） | ① `ui/src/components/ProjectsPage.tsx:1101` 未使用变量 `onChanged`（TS6133）；② `sidecar/tests/test_logic_routing.py:91` 断言含已移除的 `graph` 包 |

### 2.3 出口标准

- 3 项 verify 全部 `passes=true`，Sprint 完成标准满足；
- 全量测试通过（`feat-runtime-node-windows` 除外，已知阻塞于外部环境）；
- 阶段历史写入，Sprint 正式结项；
- B5 有明确处置结论。

---

## 3. P1 · 能后台干活（MVP 前半）

**目标**：让伙伴能在**没有用户消息**的情况下，按一个已确定的目标完成一次真实取证，并返回**结构化结果**（不是自然语言报告）。

**为什么先做这个**：当前所有"自主"行为止于"提出问题"——`_investigate` 在读到证据前就生成了 `follow_up_questions`，`_record_discovery` 按问题字符串去重后直接丢弃新证据。不先解决"能真的做完一件事并留下证据"，后面所有经理逻辑都是空中楼阁。

### 3.1 交付内容

| 项 | 内容 | 对应主设计 |
|---|---|---|
| P1-1 `feat-companion-contracts` | Companion / Delegation / Outcome schema + 版本；固定三方交互协议（两类 Conversation + 一类 Delegation）；legacy discovery revision；**脱敏契约**（哪些字段脱、按什么规则、审计原因如何记） | Slice 0 |
| P1-2 `feat-companion-context-store` | UserClaim / Direction / Concern / Workstream / AchievementReview 持久化 + ContextAssembler（**所有档位可用**，含 tiny） | Slice 1 |
| P1-3 `feat-companion-orientation` | 模糊方向自主定向：暂定目标树、horizon、最小可逆探索、framing revision | Slice 1 |
| P1-4 `feat-research-loop-kernel` | 从 `run_chat` 抽取共享 `AgentLoopKernel`；**必须保持 `/chat` 行为与 SSE 兼容** | Slice 2 |
| P1-5 `feat-companion-delegation-boundary` | 两类 Conversation + Delegation 协议、BlockedRequest 路由、执行租约、stale 检测、禁止递归、前台接管 | Slice 2 |
| P1-6 `feat-research-executor` | 后台 `DelegationTask → ResearchOutcome`；持久 job、取消、超时、迟到结果、幂等 | Slice 2 |

### 3.2 范围裁剪（本次裁决）

- **首版自动动作范围 = A0/A1**（只读 + 低风险内部动作）+ 允许生成工作区 artifact；
- **A2（项目内可逆写入）** 仅在"会话已绑定项目 **且** 已有 standing grant / 明确批准计划"时开放；
- **不做**候选生成、优先级、状态机、成就复盘（留给 P2）；
- **不做**独立窗口/Orb（留给 P5）。

### 3.3 出口标准（验收）

1. 同一执行内核既服务 `/chat`，也能在**无用户消息**时完成一次后台取证；
2. 取证结果以结构化 `ResearchOutcome` 返回（含事实、证据、推断置信、反证、未解决项、停止原因），**不是自由文本**；
3. 取消后无残留工具工作；重启不重复执行副作用；
4. 同一问题获得新证据后能创建**新 revision**，不因字符串相同丢弃结果；
5. 小模型（tiny）档能拿到精简用户背景（修复当前 tiny 丢记忆的缺口）；
6. `/chat` 既有测试全绿，SSE 行为无回归。

---

## 4. P2 · 能自己决定推进什么（MVP 后半）

**目标**：装上"经理大脑"——伙伴自己决定**关注什么、什么时候推进、推进到什么程度、何时该问你**。

### 4.1 交付内容

| 项 | 内容 | 对应主设计 |
|---|---|---|
| P2-1 `feat-companion-manager-loop` | 事件触发、候选资格、规则基线；Orientation Loop（目标树 / horizon / 假设版本 / 自主最小实验）；Workstream 状态机；继续/转向/等待/`needs_user` | Slice 3 |
| P2-2 `feat-companion-outcome-router` | 证据校验、**三线回流**、**强制 AchievementReview**、successor/maintaining 决策、no-progress 退避与通知抑制 | Slice 3 |
| P2-3 `feat-companion-mvp-verify` | 真实纵向闭环、重启、取消、权限、通知验收 | Slice 3 |

### 4.2 "Manager 闭环 + AchievementReview" 具体指什么

- **Manager 闭环**：候选从哪来（事件/未完成事项/失败/时效变化）→ 谁有资格被推进（规则基线 + 优先级）→ 决定动作（继续 / 委派 / 转向 / 等待 / 问用户）→ 结果回流 → **再决定**。P1 结束时伙伴只会"执行被指定的任务"，P2 才自己挑任务。
- **AchievementReview**：局部成功标准满足后**强制**做一次反思，判断残余问题、副作用、新机会和下一层目标，然后决定继续推进还是转入"有唤醒条件的维护观察"。**核心约束：一次 `completed` 不等于方向永久结束**（主设计 §2.9）。

### 4.3 出口标准（验收）

1. 一个模糊 Direction 至少完成**两代推进**：第一代自主把方向操作化，第二代由第一代的**实际证据或成就复盘**产生；
2. 全过程**不需要用户补写完整目标**，也**不需要用户输入"继续"**；
3. 关闭 SNN 时闭环仍完整可用（不依赖实验性组件）；
4. 后台 Research 遇阻塞时先做范围内最小取证，再返回 `BlockedRequest`；**只有伙伴判断必要时**才生成一项 `needs_user`——用户不会收到两个 Agent 的重复提问；
5. 同一冲突性作用域只有一个活动执行租约；用户前台接管时后台先暂停。

> **P2 结束 = 伙伴 MVP 达成。** 此时"伙伴会自主推进"这一核心价值已可被用户体验与验收。

---

## 5. P3 · 能看见（主窗口内 Workstream 视图）

**目标**：把现有"发现卡片"改造成"自主推进卡片"，**在现有主窗口内**提供 Workstream 视图。**不重写 UI、不动 Rust Host 多窗口**。

### 5.1 交付内容

| 项 | 内容 | 对应设计 |
|---|---|---|
| P3-1 `feat-companion-workbench` | 四组视图（活动 / 维护观察 / 等待 / 需要你）+ 里程碑；卡片字段：Direction/horizon、暂定假设、最近行动、证据、成果、下一步、成就复盘、唤醒条件 | 主设计 §12 |
| P3-2 轨迹详情 | 从 Workstream/Delegation 卡展开**只读 Trace Viewer**：实际 Agent 往返、注入上下文清单、工具参数与脱敏结果、证据、模型/usage、状态变化 | tool-parity ADR §7 |
| P3-3 控制与反馈 | 暂停/恢复、纠正、授权；`helped / correction / not_now / irrelevant / completed` 反馈 | 主设计 §6.9 |
| P3-4 通知抑制 | 仅有意义变化通知（重要成果、真实阻塞、用户决策、故障） | 主设计 §12.4 |

### 5.2 需在 P3 一并修正的 UI 文档缺陷

1. **概念图 4 列 vs 文档 3 列**：概念图把「伙伴对话」列表放在左导航下方，文档 §4.3 是列在主内容区、右栏为对话输入区。**需定一个基准**（建议以主窗口 Workstream 视图为准重新对齐）。
2. **"维护观察"状态无对应枚举**：概念图卡片文案用了「正在推进 / 维护观察 / 等待条件」，而主设计 §7 状态机是 `proposed|orienting|ready|running|evaluating|reflecting|waiting|needs_user|blocked|completed|failed|cancelled|superseded`。**需补一张"UI 展示态 → 内部状态"映射表**（`maintaining` 只存在于 Direction 层）。

### 5.3 出口标准（验收）

1. 用户**不打开日志**也能回答："它为什么做、做了什么、得到什么、下一步是什么、为何需要我"；
2. 每条轨迹记录**清楚标出 actor**（是伙伴自己做的，还是委派 Research 做的）；
3. Trace Viewer 不泄露凭据、访问令牌、隐藏思维链和受保护监督指令，省略/脱敏须标明原因；
4. UI **不把**概念状态、模型自述或普通工具日志表述为真实进展。

---

## 6. P4 · 能跨时间记得你

**目标**：让伙伴真的"记得你上次的决定"，并把前台/后台的用户理解打通。

### 6.1 交付内容

| 项 | 内容 |
|---|---|
| P4-1 | 吸收 `B5`：自动召回路由（用户说"上次那个"无需手动调工具即可命中）+ 隐私开关（哪些会话不参与召回）+ 跨会话评估 |
| P4-2 | `REQ-CONV-MEMORY` 账实对齐：需求状态回改，B5 纳入本期 |
| P4-3 | UserClaim 可视化与纠正（原 UI Slice E 的"记忆与理解"页，先在主窗口内实现） |
| P4-4 | 前台聊天与后台共享同一 ContextAssembler；后台发现能在下次对话自然接续 |

### 6.2 出口标准（验收）

1. 用户隔几天说"我又想继续这个项目"→ 伙伴找回上次决定与当前有效约束、指出真正未决的事、给出一个有依据的问题或可执行小行动；
2. 用户纠正后，**下一轮前后台同时生效**；
3. 明确陈述（`explicit`）与系统推测（`inferred`）在数据与 UI 上**可区分**；
4. 隐私开关生效，被排除的会话不进入召回。

---

## 7. P5 · 独立常驻（高风险，非 MVP）

**目标**：伙伴成为**独立常驻**入口——主窗口关闭后仍运行。

**为什么排在后面**：需要动 Rust Host（多窗口 label、托盘生命周期、单实例、位置持久化、多屏恢复、无孤儿进程），风险与工程量远高于 P3。**且它不改变"伙伴会不会推进"这一核心价值**。

### 7.1 交付内容

对应 UI 设计 §12 的 Slice A–E：

| 项 | 内容 |
|---|---|
| P5-1 | 多窗口壳与生命周期：后台/托盘模式、Orb/Quick Panel/Control Center 三个 window label、单实例、关闭/退出语义、Companion Runtime 独立健康与重启 |
| P5-2 | 独立伙伴对话：Conversation namespace、伙伴专属列表/未读/归档/检索、显式 handoff、Research Run 不进对话列表 |
| P5-3 | Control Center：首页、推进中、需要你、Workstream 详情、Timeline/Evidence/Reflection |
| P5-4 | Quick Panel 与主动通知：Orb 状态机与 badge、通知等级、静默时段、`not_now`、系统通知深链 |
| P5-5 | 可访问性收口：动画降级、键盘、读屏、多屏、缩放、崩溃恢复 |

### 7.2 出口标准（验收）

1. 主窗口关闭后伙伴继续运行；"退出 Trilobite"能终止 Host、Companion Runtime 和所有受管 Research worker，**无孤儿进程**；
2. 伙伴对话与主 Agent 对话的列表、未读、默认检索**严格隔离**；
3. Research Agent 后台运行**只出现在 Workstream Timeline**，不自动生成伙伴对话；
4. 用户从 Quick Panel 可在 10 秒内确认"当前最重要事项、最近进展、是否需要自己"；
5. Orb 在 idle/working/needs_user/paused/faulted 下可辨认但不过度打扰；可隐藏，菜单栏/托盘始终有退路。

---

## 8. P6 · 会适应（非 MVP 阻塞）

### 8.1 交付内容

| 项 | 内容 |
|---|---|
| P6-1 `feat-companion-snn-integration` | Workstream frontier；用户目标相关特征与 **encoder version**；rule-only / SNN 两种策略**对照**；参与/学习/任务价值三类报告分开 |
| P6-2 | RSI 融合（主设计 Slice 6）：**R1** 自我变更完成前强制检查自身描述/技能/feature/总览是否过期；**R2** 改动—验证结果作为结构化 Outcome 回流；**R3** 反复成功的技能 → 确定性工具提案（须过沙箱与既有验证门控）；**R4 不作为既定路线** |

### 8.2 边界（不可越）

- verifier、凭据、代际指针、回退实现、评测基线和监督器**继续不可写**；
- 不把一次漂亮轨迹当作优越性证明；关闭 SNN 时闭环必须仍可用。

---

## 9. 依赖关系与建议顺序

```mermaid
graph LR
  P0[P0 前置收口] --> P1
  subgraph P1[P1 能后台干活]
    C[contracts] --> CS[context-store]
    CS --> OR[orientation]
    C --> LK[loop-kernel]
    CS --> DB[delegation-boundary]
    LK --> RE[research-executor]
    OR --> RE
    DB --> RE
  end
  RE --> M[P2 manager-loop]
  M --> OUT[P2 outcome-router]
  OUT --> WB[P3 workbench]
  OUT --> P4[P4 记忆与理解]
  WB --> P5[P5 独立常驻]
  M --> SNN[P6 SNN + RSI 融合]
  P4 -.B5.- P1
```

**建议执行顺序**：`P0 → P1 → P2 → P3 → P4 → P5 → P6`

**可并行/可重排**：
- P3（主窗口 Workstream 视图）可在 P2 后半段与 P2 并行（视图依赖 outcome 结构，但骨架可先行）；
- P4 的 B5 部分**独立于伙伴主线**，可随时插入；
- P5 与 P6 均非 MVP 阻塞，按价值重排；
- P6 的 R1（自我描述重标定）**成本最低、收益明确**，可提前到任意期做。

---

## 10. 风险与未决问题

| # | 风险 / 未决 | 影响 | 处置建议 |
|---|---|---|---|
| R1 | 从 780 行 `run_chat` 抽共享内核且不破坏 SSE | 高风险，可能引入前台回归 | P1-4 单独立项；抽取前先补 `/chat` 回归测试网 |
| R2 | 脱敏规则未定义 | Trace Viewer 可能泄露 | **在 P1-1 contracts 阶段就定脱敏契约**，不要留到 P3 |
| R3 | 后台任务如何取得 A2 写入授权（后台无法弹前台对话框） | 阻塞 delegation-boundary | **P1-5 之前必须定**：复用前台授权队列 or 新开后台授权通道 |
| R4 | UI 文档与概念图的 3 处不一致（列数、状态枚举、日期标题互换） | PLAN 时任务分叉 | P0-4 + P3.2 修正 |
| R5 | `REQ-1/2/3`（RSI）归属未定 | 需求池混乱 | 并入 P6-2 且**不阻塞 MVP**（与主设计一致） |
| R6 | MVP 范围仍偏大（P1+P2 含 9 个 feature） | 完成合约长期挂空 | 严守 P1/P2 边界；P2 验收未过不得开 P3 |
| R7 | 执行租约 / stale 检测的确定性语义未细化 | 并发覆盖风险 | P1-5 明确：单作用域单活动租约 |

---

## 11. 交接说明（给新对话）

**新对话开局应做**：

1. 读本文件 + 主设计（`2026-09-19-companion-agent-executable-design.md`）§17/§18；
2. 确认 P0 是否已完成（3 项 verify + 存量修复 + B5 处置）；
3. 若 P0 完成 → 进入 **PLAN**：
   - 用 `add_project_requirements` 登记需求（带验收标准）；
   - 用 `create_project_tasks` 按本文件的分期拆任务，绑定 req_id 与验收标准、标依赖；
   - 把 feature 候选写入 `.harness/state/features.json`（**只能新增，不能改既有条目**）；
   - 更新 `.harness/state/current-sprint.md` 的完成标准；
4. 按 `P1 → P2` 顺序执行，每期结束**用可核对证据**提交验收，不自行置 `verified`。

**纪律提醒**：
- 本文件是**排期基线**，不是已批准计划；PLAN 阶段如发现依赖冲突，先改本文件再拆任务；
- 不得修改监督层边界（凭据、代际指针、评测基线、回退实现、监督器、不可逆副作用授权）；
- 每期收尾写开发日志（`append_dev_log`）：决策 / 约束 / 已否决 / 下一步。

---

## 附录 A · 分期 ↔ 主设计 Slice 映射

| 本文件 | 主设计 Slice | UI 设计 Slice |
|---|---|---|
| P0 | —（前置） | — |
| P1 | Slice 0 + 1 + 2 | — |
| P2 | Slice 3 | — |
| P3 | Slice 4（**收敛为主窗口内**） | Slice C（**收敛为主窗口内**） |
| P4 | —（含 `REQ-CONV-MEMORY` B5） | Slice E 的记忆部分 |
| P5 | — | Slice A + B + C + D + E |
| P6 | Slice 5 + 6 | — |

## 附录 B · 本次相对原设计的修订点

1. **UI 分期前移后置调整**：主设计 §17 把"可见工作台"排在 Slice 4（紧接 MVP），UI 设计把多窗口排在最前。本次裁决为**先主窗口内视图（P3）、后独立常驻（P5）**，解决两份文档的工程量级矛盾。
2. **明确 P1 不含 Manager 闭环**：主设计 Slice 2 只到 ResearchExecutor，本次把"能后台干活"独立成 P1 并显式声明不含候选/优先级/状态机，避免范围蔓延。
3. **B5 归入 P4**：主设计未涉及 B5，本次把 `REQ-CONV-MEMORY` 悬空切片显式纳入伙伴路线。
4. **脱敏契约与 A2 授权通道前移**：主设计未指定时点，本次要求在 P1 内解决（见 R2/R3）。
