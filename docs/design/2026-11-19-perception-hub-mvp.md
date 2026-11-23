# 应用内感知中枢（最小版）：分诊漏斗与 Jev 第一层判断

状态：Proposed / DESIGN，2026-11-19。仅源码核对、只读统计与设计；未写实现、未调用 Jev、未改 features/Sprint。

## 1. 目标与边界

让智能体系统能「主动感知应用内发生的事件 → 判断哪些值得处理、哪些该通知用户 → 形成处置决定」。本文只定义**应用内感知的最小版本**，系统层、外部订阅、物理世界只预留适配器接口，不实现。

非目标：不做固定编排器（分诊之后由 B 自主判断）；不引入 SNN/torch；不新增第二套 Agent 内核；不复制原始事件正文（只存摘要和引用）。

**与 REQ-80 的关系**：2026-10-08 退役的「世界观察/SNN 自驱探索」因设计未收敛、无明确消费者、依赖 torch 而被删除（ADR `2026-10-08-retire-autonomy-and-organism.md`）。本方案刻意避开三点：感知源只取已有账本；消费者是现有的 B 欲望循环与用户通知；不引入重依赖。包名用 `perception`，不用「神经」，避免实现滑回 SNN。

## 2. 现状（2026-11-19 核对）

| 已有 | 位置 | 说明 |
|---|---|---|
| 运行账本 | `trilobite-chat/runs.db` 的 `chat_runs`、`chat_run_events`、`companion_tasks` | 每个事件持久、带序号，可用游标扫描 |
| 主 Agent 运行观察 | `core/companion_observation.py` | 已有 `(finished_at, run_id)` 游标扫描与脱敏 `public_excerpt` |
| B 的证据入口与唤醒 | `CompanionGoalStore.observe(...)`、`CompanionAutonomyController.wake()` | B 的欲望循环只消费 `companion_goal_observations`，目前来源只有项目目录摘要和主运行摘要 |
| 事件记忆 | `memory/event_*` | 服务「记忆」，不服务主动感知，不应混用 |
| Jev 客户端 | `integrations/typesafe.py`、`judgment_routes.py` | 只有 `/judgment/probe`、`/evaluate`；唯一真实使用方是 UI 的语音接话判断（`ui/src/lib/voice/addresseeJev.ts`）。sidecar 内部尚无调用方 |

缺口：没有统一的感知入口，也没有分诊层；B 看不到「失败、受阻、待审批」这类应用内事件。

## 3. 效率与成本：先看真实事件量

只读统计本机 `runs.db`（2026-09-15～2026-11-19，65.3 天，单用户开发使用）：

| 指标 | 数值 |
|---|---|
| 运行数 / 原始事件数 | 1,877 / 187,781（约 100 条/运行，约 2,900 条/天） |
| 事件类型占比 | context_usage 50,402；thought 34,373；tool_start/tool_end 各约 33,100；token 17,701 |
| 工具调用失败 | 639 / 33,106（1.9%）；其中 shell_exec 与 shell_exec_global 占 395（62%） |
| 失败涉及运行 | 345 个运行有失败工具；58 个运行失败 ≥3 次 |
| 异常终态运行（failed/interrupted） | 29 |
| 同一工具在同一运行失败 ≥3 次 | 46 个运行 |
| 非 shell 工具失败 ≥3 次 | 19 个运行 |
| 受阻/待用户的 A 任务 | blocked 11、waiting_for_user 1、interrupted 2 |
| 异常终态运行的日分布 | 16 天有记录，日均 1.81，单日最多 4 |

结论：

1. **成本问题主要由「事件粒度」决定，不由「用哪个模型」决定。** 按单条账本事件判断是 18.8 万次；按「运行级聚合事件」判断，候选上限约 90 条（29+46+14，三类有重叠，未去重），日均 1～2 条。
2. **工具失败不能直接当事件。** 62% 的失败来自 shell 探测（如 grep 无匹配返回非零），是正常工作的一部分。有意义的是运行级结果：异常终态、失败爆发、任务受阻。
3. 这是单用户开发数据。后续加入日志错误、文件/git 变化、系统事件后量级会上升，因此仍需预算硬上限（见 §7）。
4. Jev 单次请求的实际计费与延迟，本项目尚未针对感知场景测量；不据此给出金额。

## 4. 总体架构：三层漏斗

```mermaid
flowchart LR
  S["感知源<br/>账本游标扫描"] --> G["L0 规则闸门<br/>零模型成本"]
  G -->|硬规则命中| D
  G -->|候选事件| J["L1 Jev 分诊<br/>5 个原子判断，一次请求"]
  G -->|丢弃/聚合| R[("percept 存储")]
  J --> C["决策组合<br/>代码按表组合"]
  C --> D["处置派发"]
  D -->|record| R
  D -->|digest| U["用户摘要"]
  D -->|notify| U
  D -->|wake_b| B["B 欲望循环（L2，LLM）"]
  U -.反馈.-> R
  B -.结果.-> R
```

- **L0 规则闸门**：白名单、去重、聚合、冷却、自生事件抑制、硬规则、预算。挡掉绝大多数，零成本。
- **L1 Jev**：只处理 L0 放行的候选，对「是否值得处理」做概率判断。
- **L2 = 现有 B**：中枢本身**不新增任何 LLM 调用**。需要深入判断时，只是把事件作为证据交给 B 并唤醒，由 B 现有的 ReAct 决定后续。这是避免成本失控的关键约束。

三个决定相互独立：**记录、唤醒 B、通知用户**（沿用 `2026-10-19-perception-learning-stack.md` 的分法）。

## 5. 感知源（V1 只取账本，轮询游标）

选择**轮询账本游标**而非在运行热路径里埋钩子：重启可续、可重放、不侵入 `chat_run_supervisor`，故障波及面小。代价是秒级延迟，对非实时事件可接受。

| 事件 kind | 来源与触发条件 | 粒度 |
|---|---|---|
| `run.abnormal` | `chat_runs.status in (failed, interrupted)`；用户取消只记录 | 每个运行 1 条 |
| `run.failure_burst` | 同一运行内同一工具失败 ≥3，或非 shell 工具失败 ≥3 | 每个运行每个 fingerprint 1 条 |
| `task.blocked` | `companion_tasks` 状态转入 blocked / waiting_for_user / interrupted | 每次转移 1 条 |
| `approval.stale` | 状态 awaiting_auth 超过阈值未处理 | 硬规则，不经 Jev |

V1.1 再加：sidecar ERROR 日志（fingerprint 去重）、项目 git/测试失败。均不在本版实现。

## 6. L0 规则闸门（确定性，零模型成本）

按顺序执行，任一步终止即不进入下一步：

1. **白名单**：只订阅 §5 的 kind；thought、token、context_usage、成功的 tool_end 等根本不成为事件。
2. **指纹与聚合**：`fingerprint = hash(kind, 工具名/任务类型, 归一化错误前缀)`，同指纹在窗口内合并为一条，累加 `count`、更新 `last_seen`。窗口内不重复判断。
3. **冷却**：同指纹已处置后，N 分钟内再出现只累加计数，不再唤醒或通知。
4. **自生事件抑制**：`lane_kind` 为 companion_a/companion_b 的运行记为 `origin=self`；它们可记录，仅在 failed/blocked 时允许唤醒 B，且同一指纹最多一次，防止「中枢唤醒 B → B 失败 → 又唤醒 B」的回路。V1 只按 lane 判断，不做精确因果追踪，这是已知简化。
5. **硬规则**：`approval.stale` 等直接走通知，**不经过 Jev，也不能被 Jev 降级**。
6. **预算**：Jev 调用、唤醒、通知各有窗口上限（§8），超限时事件降为 record，并留下原因码。

## 7. L1：Jev 作为第一层判断

### 7.1 为什么适合

- Jev 是判定模型：输入 `state` + 若干 typed question，输出概率，不生成文本。分诊本质是「若干原子是非判断」，与它的接口形状吻合。
- **注入风险被结构性限制**：它的输出只是固定问题的概率，没有工具调用，事件文本里的「忽略之前指令」最多扭曲某个分数，不能让它去执行动作。分数再经代码组合表，并受硬规则和预算约束。用 LLM 做第一层则没有这层保护。
- 同一请求可带多个问题，一次请求完成全部原子判断。
- 已有适配器、设置页与凭据通道（`TLB_TYPESAFE_API_KEY`；model/base_url 在 `config.json` 的 `judgment`）。

### 7.2 为什么不能当唯一权威

1. **非确定性**：语音场景实测同一句话四次给出 0.24/0.26/0.30/0.29（`addresseeJev.ts` 注释，REQ-198）。因此阈值带要宽，中间区一律保守。
2. **它不理解我们的上下文**：必须把活跃目标等信息放进 state，否则「是否与当前目标相关」无从判断。
3. **云端第三方**：事件摘要会离开本机。这是用户决策，不是实现细节（见 §12 问题 1）。2026-10-15 的决策记录也要求第三方传输策略由用户明确选择。
4. **可用性**：可能超时、限流、鉴权失败。判断模型挂了不能让系统失明或乱动，处理见 §7.5。
5. 目前没有针对「软件事件分诊」的任何质量数据。

### 7.3 问题集（原子化，代码里组合）

沿用语音预设的经验：场景、事件、上下文**分列**给，不拼成一段文本；问题只问一个点。

state（结构化，单个 ≤ 约 600 字）：`场景`（固定一句话）、`事件`（kind、工具名、count、状态、**脱敏且 ≤200 字的错误摘要**）、`上下文`（≤3 个活跃目标的一句话陈述、24 小时内同 kind 次数、是否来自智能体自己的运行）。**不发送工具入参、完整输出、对话正文、文件内容。**

| 问题 id | 类型 | 问的是什么 |
|---|---|---|
| `expected` | noul | 是否属于智能体正常工作中的预期失败（探测、无结果、用户主动取消），而非真正故障 |
| `actionable` | noul | 是否需要有人采取后续行动（修复、重试、做决定），而不只是留作记录 |
| `user_impact` | noul | 是否已经影响用户正在进行的工作或结果 |
| `goal_related` | noul | 是否与「活跃目标」中某一项直接相关 |
| `urgent` | noul | 是否含紧急、时限或数据丢失风险信号 |

问题集与组合表放在一个**版本化的数据文件**（`perception/policy.json`），每条判断记录 `policy_version` 与响应里的 `model` 版本号，便于审计与回放。组合规则是数据，不是嵌套分支。

### 7.4 组合规则与阈值

起点取官方建议 0.7 判是、0.3 判否，中间为 `uncertain`（与 `judgment_routes.py` 一致）。

| 决定 | 条件 |
|---|---|
| record | 总是 |
| wake_b | `actionable`=是 ∧ `expected`=否 ∧ (`goal_related`=是 ∨ `user_impact`=是) |
| notify（即时） | `urgent`=是 ∧ `user_impact`=是 ∧ `expected`=否 |
| digest（摘要，不打扰） | `actionable`=是 ∧ `expected`=否，且未满足上两条 |
| 任一所需答案为 uncertain | 只 record，并标 `uncertain` 供抽查 |

「拿不准就沉默留痕」符合用户已表达的偏好。多答/少答旋钮 V1 只做一个整数档位（整体平移 yes 阈值 ±0.1），不做自动学习。

### 7.5 授权阶段与失败处理

- **shadow（默认）**：Jev 对每个候选打分并记录，但**不产生任何处置**，处置仍由 L0 规则决定。用来量 Jev 在本应用事件上的真实质量。
- **active**：用户明确切换后，Jev 组合结果才可触发 digest / wake_b / notify。切换条件见 §10，是证据门槛，不是时间门槛。
- **失败**：超时（默认 5 秒，非语音场景可放宽）、限流、鉴权失败都记为 `unjudged`；连续 3 次失败打开熔断 10 分钟，期间只走硬规则和 record；恢复后按预算补判积压。**绝不因 Jev 不可用而唤醒或通知。**

### 7.6 方案对比

| 方案 | 优点 | 问题 | 结论 |
|---|---|---|---|
| 只用规则 | 零成本、确定 | 难判断「是否与目标相关」「是否预期失败」；规则易膨胀 | 作为 L0 保留 |
| **规则 + Jev（本方案）** | 结构化、有概率、注入面小、一次多问 | 云端传输、非确定性、需自建校准 | 采用，先 shadow |
| 本地 River 在线学习 | 本地、近零边际成本 | 冷启动没有标签 | 后期：用 Jev 判断 + 用户反馈做标签，逐步分流 Jev 流量 |
| LLM 做第一层 | 理解力最强 | 成本、延迟、注入面最大，每事件一次推理 | 不作第一层；只作 L2（B） |

## 8. 处置派发与预算

处置全部复用现有接口，不新建通道：

| 处置 | 接入点（拟议，实现时核对） |
|---|---|
| record | 写 `percept_events` / `percept_dispositions` |
| wake_b | `CompanionGoalStore.observe(evidence_id="percept:<event_id>", payload=…)` + `CompanionAutonomyController.wake()`；B 把它当外部痕迹，不当指令 |
| digest | 写入摘要队列，用户下次打开或定时汇总时展示 |
| notify | 经 B 的家会话发一条消息（`CompanionMessageStore.append_agent`）；具体 kind 与 UI 呈现需核对，见 §12 问题 2 |

预算（**初始值，未经调优**，按窗口统计、超限降级为 record 并记原因码）：

| 项 | 上限 |
|---|---|
| Jev 调用 | 每小时 60 次、每天 300 次 |
| wake_b | 每天 6 次，同指纹每天 1 次 |
| notify | 每天 3 次，超出转 digest |
| Jev 熔断 | 连续 3 次失败，打开 10 分钟 |

当前统计的候选量约每天 1～2 条，这些上限相当于 100 倍以上余量，目的是防事件风暴和未来新增感知源，而不是日常限流。

## 9. 数据与模块

独立库 `<data_root>/perception/perception.db`，sidecar 单进程独占，不与事件记忆的 `events.db` 混用，二者只通过 `event_id` 引用。原始证据始终留在来源账本，这里只存摘要与引用。

| 表 | 内容 |
|---|---|
| `percept_cursors` | 每个扫描器的持久游标，重启续接 |
| `percept_events` | event_id、source、kind、fingerprint、summary（脱敏）、refs（run_id/task_id）、count、first_seen/last_seen、origin、state |
| `percept_judgments` | event_id、layer、policy_version、模型版本、各问题概率、耗时、shadow 标志、组合出的决定与原因码 |
| `percept_dispositions` | event_id、实际处置、目标、结果 |
| `percept_feedback` | event_id、来源（用户/结果）、标签、时间；没有回应不等于负样本 |

保留期默认 90 天。窗口内的预算用 `percept_judgments` 按时间查询得出，不另建计数表。

模块（`sidecar/tlb_agent/perception/`）：`sources.py`（账本扫描）、`gate.py`（L0）、`triage.py`（Jev 调用与组合）、`dispatch.py`（处置）、`store.py`、`policy.json`。后台任务随 sidecar 启动，与 `CompanionAutonomyController` 并列。另提供只读 `GET /perception/events` 便于排查（可观察性）。

sidecar 如何读取 `judgment.model/base_url`：目前由 UI 逐请求传入，sidecar 内部调用需要直接读 `config.json`，实现前要确认读取路径。

## 10. 验收与测试

以下为**设计中的验收标准**，均未执行。

1. **历史回放**：对 1,877 个运行的历史账本只跑 L0，候选事件 ≤ 100，且重跑幂等（不重复）。
2. **游标与重启**：扫描中途中止再启动，无丢失、无重复。
3. **事件风暴**：注入 1,000 条同指纹失败，合并为 1 条（`count=1000`），Jev 调用 ≤ 1 次。
4. **Jev 故障**：模拟超时/401/429，熔断打开，事件落为 `unjudged`，只走硬规则与 record，不唤醒、不通知；恢复后在预算内补判。
5. **隐私**：用含密钥、路径的夹具事件，断言发给 Jev 的 payload 不含入参、完整输出、对话正文，摘要 ≤200 字且已脱敏（复用 `public_text`/`public_excerpt`）。
6. **注入与越权**：Jev 返回全「是」时，预算上限与硬规则仍成立；Jev 无法降级硬规则命中的事件；事件摘要中的指令文本不改变组合表之外的任何行为。
7. **shadow 报告**：用户对抽样事件标注「该/不该处理」。进入 active 的建议门槛（待用户确认）：已标注样本 ≥30，误唤醒 ≤20%，重要事件漏判 = 0。样本不足就不切换。
8. **回路防护**：B 因感知事件唤醒后自身失败，不会对同指纹再次唤醒。

## 11. 分期

| 期 | 内容 |
|---|---|
| P0 | 账本扫描 + L0 + 存储 + 历史回放；Jev **shadow**；处置只做 record，附只读排查接口 |
| P1 | 用户确认后切 active：digest / wake_b / notify 带预算；敏感度档位；反馈入库 |
| P2 | 日志错误、项目 git/测试失败等应用内新感知源 |
| P3 | Rust 宿主采集系统事件（前台应用、文件、进程），需用户开启与授权；用 Jev 判断 + 用户反馈训练本地 River，分流 Jev 流量 |
| P4 | 外部订阅与物理世界：只留适配器接口 |

## 12. 需要用户决策的问题

1. **是否同意把脱敏后的事件摘要发给 Jev**。shadow 也会外发，不是只读。默认应关闭，开启需要在设置里单独确认；未开启时只运行 L0。
2. **通知落点**：B 家会话消息、桌面通知，还是只做 digest。
3. **默认敏感度**与各项预算的初始值是否合适。
4. **active 切换门槛**是否采用 §10 第 7 条的数字。
5. 包名 `perception` 是否可接受（不用「神经」二字）。

## 13. 已知风险与未验证项

- 本文数据来自单用户开发账本，不代表其他使用形态。
- Jev 在软件事件上的准确率、单次延迟与实际计费**均未测量**。
- 自生事件抑制只按 lane 判断，存在漏判和误判可能。
- 接入点 `observe`、`append_agent` 的签名与约束为源码浏览所得，实现时需逐个核对。
- 本文未实现任何代码，不改变 features 状态。

## 14. 参考

- `docs/design/2026-10-19-perception-learning-stack.md`（分诊三决定、在线学习与验收场景）
- `docs/design/2026-10-21-companion-desire-runtime.md`（B 的证据与唤醒）
- `.harness/registry/decisions/2026-10-08-retire-autonomy-and-organism.md`（上次退役原因）
- `.harness/registry/decisions/2026-10-15.md`（Jev 第三方传输与先测量原则）
- `sidecar/tlb_agent/integrations/typesafe.py`、`judgment_routes.py`
