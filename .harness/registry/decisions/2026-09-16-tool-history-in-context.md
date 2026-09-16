# 跨回合工具历史进入上下文：长程智能体定位重定

- 日期：2026-09-16
- 状态：**Proposed**（定位已定；实现未排期，待确认项见第 6 节）
- 取代：`docs/design/2026-09-10-chat-timeline.md` 的"非目标/验收"中「不把 `blocks` 或完整 `toolCalls` 回传给模型」（该决策面向 InkNote 轻量问答定位，已不适用）
- 相关：`docs/design/2026-09-15-software-engineering-agent-runtime-kiss.md`、`.harness/state/current-sprint.md`
- 触发：用户发现每轮对话都会重复注入项目规则/仓库上下文并重复读取 `.harness` 协议文件

---

## 1. 背景与诊断

**同一回合内（多轮 ReAct）是正常的**：`AIMessage(tool_calls)` 与工具结果 `ToolMessage` 会追加进本轮 `messages` 并喂给下一轮 LLM（`research_agent.py:2443`、`:2517`、`:2582`）。

**跨回合是断裂的**：新一轮用户消息到来时，前端 `toSidecarChatHistory()` 重建历史，只保留 `role/content/thought/deep_analysis/mentions/attachments`，**显式丢弃 `blocks` 与 `toolCalls`**（`ui/src/components/agent/convStorage.ts:41-73`），并由测试固化（`ui/src/components/agent/convStorage.test.ts:123` "does not send blocks or toolCalls to the sidecar"）。模型侧 `ChatMessage` 亦只有 `user|assistant` 两种 role（`sidecar/tlb_agent/core/models.py:42-48`）。

**原决策**：`docs/design/2026-09-10-chat-timeline.md:19`（非目标）与 `:120`（验收）。当时目的是控制历史体积、避免回放大段工具原始输出。

**后果**（当前定位下不可接受）：
- 跨回合模型只记得自己写进正文/思考的字，丢失工具原始轨迹与结果；
- 反复读取同一文件（如 `.harness` 协议）、重复执行同一命令、重复劳动；
- 长任务证据链在回合边界断裂，前后结论可能不一致；
- 与产品北极星「跨时间持续性」直接冲突。

## 2. 决策

Trilobite 定位为**可长程运行的通用智能体**，跨回合对话历史**必须携带工具调用轨迹与结果**，作为连续经验与可追溯证据；不能只回传模型自述的正文/思考。2026-09-10 的"不回传 toolCalls"决策正式 **superseded**。

## 3. 设计要点（实现时遵循）

1. **历史模型扩展**：`ChatMessage` 支持 assistant 的 `tool_calls` 与 `role=tool` 的结果（保持 `tool_call_id`）。sidecar 据此重建 provider 原生序列；Anthropic 等由 LangChain 转换，但输入顺序与配对必须合法。
2. **必须有界（关键）**：原始工具输出体量大且随回合增长。建议：
   - 近 N 回合（建议 2–3）保留「调用 + 结果」原文，单条结果设字节上限（建议 4 KB）；
   - 更早回合折叠为**工具轨迹摘要**：工具名 + 参数摘要 + 结论/证据引用，丢弃原始 payload；
   - 总量纳入统一预算，与第 3 点压缩器协同。
3. **压缩器改造**：现有 `_maybe_compress`（`research_agent.py:1681`，阈值 `_MAX_HISTORY_MSGS=40` / `_MAX_HISTORY_CHARS=120_000`）把非 Human 一律当"助手"截断 400 字，会压坏工具消息；需识别 tool 角色/tool_calls 并按配对整体保留或整体折叠。
4. **大产物**：超大输出落为工作区 artifact，上下文只留指针 + 摘要（复用 run trace / 工作区文件），不整块回灌。
5. **配对完整性**：不得产生孤立 `tool_call` 或孤立 `tool` 结果；截断/折叠以「调用+结果」为最小单位。
6. **持久化来源**：UI `Message.toolCalls{name,input,output,status}` 已随 `save_conv` 落盘、跨重启存在；实现主要在回传与 sidecar 重建，不需新存储。
7. **测试反转**：`convStorage.test.ts:123` 改为验证"回传有界工具轨迹"。

## 4. 影响面

- UI：`ui/src/components/agent/convStorage.ts`（`toSidecarChatHistory`）、`types.ts`
- sidecar：`core/models.py`（`ChatMessage`）、`agents/research_agent.py`（历史构建 `:2233`、压缩 `:1681`）
- 测试：`ui/src/components/agent/convStorage.test.ts`、sidecar 历史/压缩相关测试
- 其余（UI 时间线展示、run trace）无需改动

## 5. 与既有决策的关系

- 取代 `2026-09-10-chat-timeline` 的"不回传 toolCalls"；时间线**展示**设计本身不受影响。
- 不回退 `2026-09-14-multi-conversation-parallel-runs` 的并发约束。
- 与 `2026-09-15-se-runtime-kiss-review` 的"只读 bootstrap 注入项目规则"互补：本项目规则可保留每轮注入（作为约束），工具历史回传用于消除重复读取。

## 6. 待确认（进入 PLAN 前）

1. 近 N 回合的 N 与单条结果字节上限取何值？
2. 更早回合采用**生成式摘要**，还是只保留调用记录（名字/参数）并丢弃结果？
3. 是否本期实现，还是仅记录定位、后续排期？
4. 是否与"项目规则/仓库上下文按会话缓存"合并成同一增量？

## 7. 非目标

- 不改变单回合 ReAct 行为。
- 不追求完整重放所有历史工具原始输出（须有界）。
- 不新增独立事件账本（复用现有会话持久化与 run trace）。
