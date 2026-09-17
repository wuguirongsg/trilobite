# 单轮上下文压缩与工具轮次预算

- 日期：2026-09-16
- 状态：**部分 implemented**（去计划模式 + 默认 100 已落地）；循环内压缩 / 无进展闸门 / 墙钟 / 200–1000 上限为 **planned**
- 关联：`docs/design/2026-09-10-conversational-plan-mode.md`（其「工具轮次」一节按计划模式区分轮次，本文档取代该部分）

## 1. 背景

原设计下 full 档单轮默认只有 **24** 次工具调用，且只有「本轮存在 running 计划」或「本轮 `start_plan` 成功」才放宽到 100。后果：一个真实的开发/重构任务只要没先走计划模式，就会在第 24 次调用后被硬截断，留下半成品并让 Agent 写一段「我做到哪了」的总结收场。

24 对编码类任务是明显不够的。但**不能只把数字调大**——单轮内没有任何上下文压缩，调大会以更贵的方式崩掉。

### 已实现（本轮）

- `_MAX_TOOL_ROUNDS = 100`，`_full_max_tool_rounds()` clamp 5..100、缺省 100（`sidecar/tlb_agent/agents/research_agent.py`）。
- 删除计划模式对轮次的特殊处理：`_chat_max_tool_rounds` 与 `_raise_rounds_after_start_plan` 均已移除，full 档统一读配置。
- 默认值 24 → 100 四层同步：`crates/trilobite-runtime/src/config.rs`、`sidecar/tlb_agent/core/settings.py`、`ui/.../SettingsLlmTab.tsx`、i18n（`zh-CN`/`en-US`）。
- `tiny=2 / light=3` 硬顶保持不变（这是**按模型能力**分档，不是任务模式）。

### 现状事实（放开上限的阻塞点）

`_maybe_compress` 只在**进入 ReAct 循环之前**调用一次（`research_agent.py:2189`），压缩的是**进来的对话历史**（Human/Assistant 交替，可自由切片）。循环体（`research_agent.py:2218-...`）每轮 `messages.append(response)` + `messages.append(ToolMessage(...))`，**从不裁剪**。因此单轮 N 越大，上下文线性膨胀，直到超出模型窗口或触发 lost-in-the-middle。

## 2. 目标 / 非目标

**目标**：让单轮工具预算可安全放大到 200（上限 1000），且失败模式仍然是「快速且便宜地停」，而不是「跑爆上下文/烧光额度」。

**非目标**：不引入跨轮持久化检查点（那是「可续跑」的独立议题）；不引入成本计费统计；不改 tiny/light 分档逻辑。

## 3. 设计

### A. 循环内压缩（前置条件）

**关键约束：tool_call 与 ToolMessage 必须配对完整。** OpenAI/Anthropic 协议要求每条带 `tool_calls` 的 AIMessage 后面紧跟其全部 `ToolMessage`。所以压缩单位必须是**整轮** `(AIMessage-with-tool_calls + 其全部 ToolMessage)`，不能只删 AIMessage 或只删部分 ToolMessage。

- **触发**：每轮结束时检查 `len(messages)` 与字符数是否超阈值（复用 `_MAX_HISTORY_MSGS=40` / `_MAX_HISTORY_CHARS=120_000` 口径，可按轮次单独设阈）。
- **保留**：`SystemMessage` + 首条用户消息 + 最近 `_KEEP_RECENT` 轮（整轮）不动。
- **压缩**：把中间轮次折叠成一条摘要消息，内容保留：每轮调用的工具名、是否产生文件变更及 `delta`、关键结论；**不得丢失「改过哪些文件」**，否则会诱发重复劳动。
- **实现位置**：在 `research_agent.py:2432` / `2497` 追加完 `ToolMessage` 之后，按轮边界做一次检测式压缩。
- **风险**：摘要丢细节导致 Agent 重做已完成的步骤 → 与 B 的进展账本配合缓解。

### B. 无进展闸门

- **信号源**（运行时可观、不可伪造）：`edit_file`/`write_file` 的 `delta != 0`；成功的 build/test 工具；本轮出现此前未用过的工具。
- **判定**：连续 K 轮（建议 K=3~5）无上述任一信号 → 判定空转，走与「额度耗尽」相同的收尾路径（`research_agent.py` 尾部的 final summarize + `done`）。
- **复用**：扩展 `InvariantChecker.check_tool_results`（已具备「同名同参同结果」判重能力）。

### C. 墙钟预算

- 请求开始记录 start time；循环顶部（`research_agent.py:2218`）检查 `elapsed > T`（建议 10–15 分钟），到点优雅收尾。
- 目的：兜住「有进展但在无限刷」的极端情况，是 B 的补充而非替代。

### D. 放开上限

前置条件：A（+B/C）已落地并通过验证。之后四层同步：

| 层 | 文件 | 变更 |
|---|---|---|
| Rust 默认 | `crates/trilobite-runtime/src/config.rs` | `default_max_tool_rounds` → 200 |
| Rust clamp | `src-tauri/src/commands/config.rs` | `clamp(5, 100)` → `clamp(5, 1000)` |
| sidecar 默认/上限 | `sidecar/tlb_agent/core/settings.py`、`research_agent.py` | 默认 200，`_MAX_TOOL_ROUNDS_CAP` → 1000 |
| UI | `SettingsLlmTab.tsx` + i18n | 输入上限与文案 5–1000，默认 200 |

## 4. 验证计划

- 压缩：单测覆盖——(1) 压缩后 `tool_calls` 与 `ToolMessage` 配对仍完整（用 mock llm 断言消息序列合法）；(2) 超阈值触发、未超不触发；(3) 最近 K 轮与 system/首条 user 不被压缩。
- 进展闸门：单测——有 `delta != 0` 续命 / 连续 K 轮无变更提前收尾。
- 墙钟：注入假时钟，断言到点走收尾路径。
- 上限放开：`test_max_tool_rounds.py` 断言默认 200、clamp 到 1000；端到端冒烟——一个需要 >100 轮的真实小任务能跑完且上下文不爆。

## 5. 分阶段

1. **A 循环内压缩**（独立可验证，`cargo check` 无关，纯 sidecar + 单测）。
2. **B 无进展闸门** + **C 墙钟**。
3. **D 放开到 200/1000**（四层同步 + 端到端冒烟）。

## 6. 未决问题

- 摘要阈值该按「轮数」还是「估算 token」触发？当前 `_MAX_HISTORY_CHARS` 用字符数近似。
- 压缩摘要用哪个模型（`background_llm`）在长任务里会不会本身成为延迟瓶颈？
- 「可续跑」是否要一并做：撞预算时持久化 todo/计划，让下一次请求接着干，而不是每次重新开始。
