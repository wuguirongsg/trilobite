# 对话上下文用量计（Context Usage Meter）

- 日期：2026-09-16
- 状态：**Planned / 已完成设计，未排期、未实现**
- 触发：用户希望在 Agent 输入区右下角显示类似电池电量的上下文占用条，并在悬停时查看 token 数量
- 相关：`docs/design/2026-09-16-in-loop-context-compaction-and-round-budget.md`、`.harness/registry/decisions/2026-09-16-tool-history-in-context.md`

## 1. 决策摘要

Trilobite 增加会话级上下文用量计，放在 Agent 输入框下方提示行的右侧。进度条表达的是**最近一次前台 LLM 调用的上下文窗口占用**，不是历史账单累计值；悬停详情同时展示最近调用明细、本次 run 累计和会话累计。

计量采用混合策略：

1. Provider 返回的 LangChain `usage_metadata` 是精确值，优先使用。
2. 调用开始前由 sidecar 对已经完整装配的消息与工具 schema 做估算，用于提前显示和溢出预警。
3. Provider 未返回 usage 时保留估算值，并明确标记“估算”，不得伪装为精确数据。
4. 上下文窗口长度按“本地运行时有效值 → Profile 覆盖 → 模型能力表 → Provider 元数据 → 未知”解析；未知时只显示 token 数量，不计算虚假百分比。

模型上下文容量与 `max_output_tokens` 是两个不同概念，必须分开配置与展示。

## 2. 为什么不能在前端直接数消息

前端保存的对话不是模型实际收到的完整输入。sidecar 还会加入：

- system prompt、技能正文和工具包目录；
- 项目规则、仓库状态、记忆与项目 scope；
- 工具 schema、工具调用结果和循环内系统提示；
- 历史压缩摘要、附件解析内容与深度分析上下文。

因此前端按字符数或可见消息估算会系统性偏低。计量 owner 必须是 sidecar，且应在每次实际调用 LLM 前、消息和工具都装配完之后计算。前端只消费结构化事件、保存摘要并渲染。

## 3. 指标语义

### 3.1 进度条指标

`context_used_tokens = input_tokens + output_tokens`

- `input_tokens`：最近一次前台调用实际提交给模型的全部输入。
- `output_tokens`：该调用已生成的输出；Provider 把 reasoning token 计入输出时沿用 Provider 口径。
- `context_window_tokens`：当前 endpoint 的有效上下文窗口。
- `utilization = min(context_used_tokens / context_window_tokens, 1)`。

“前台调用”包括 `tool_selection` 和 `final_answer`。`background` 压缩、标题生成、复盘和深度分析调用计入累计用量，但不得替换主进度条的当前上下文，否则一次很小的后台调用会让电量条突然回落。

调用开始时发送估算快照；调用完成后如有 Provider usage，则用精确快照替换同一 `call_id`。流式期间不按每个文本 chunk 重新 tokenize，避免再次制造 UI/sidecar 高频更新。

### 3.2 累计指标

- `run_total_tokens`：本次 chat run 内所有 LLM 调用之和，包括前台、后台与深度分析。
- `conversation_total_tokens`：前端将每条 assistant 消息持久化的 `run_total_tokens` 相加得到。
- 累计值只用于悬停详情和诊断，不参与进度条比例。

若同一个累计值混合了精确与估算调用，标记为 `mixed`；全部来自 Provider 时才标记 `exact`。

## 4. 上下文窗口解析

### 4.1 Profile 字段

为 `LlmProfile` 增加可选字段：

```text
context_window_tokens: Option<u32>
```

语义是用户对当前 provider/model endpoint 的**有效窗口覆盖值**。缺省表示“自动”，不是 0。设置页在“高级推理设置”中增加：

```text
上下文窗口：自动（推荐） / 自定义 token 数
```

校验范围建议为 1,024–10,000,000；该字段不能复用 `max_output_tokens`。

### 4.2 解析优先级

sidecar 新增单一 resolver，避免 Rust、Python、React 各维护一份不一致的表：

1. `local_runtime`：受管 llama.cpp 实际启动时的 `--ctx-size`，这是本地模型的真实有效值。
2. `profile_override`：用户自定义值，适用于 OpenRouter、OpenCode、自建网关和外部本地服务。
3. `provider_metadata`：Provider 的模型接口明确返回上下文长度时采用。
4. `builtin_catalog`：按 provider + 精确 model id/受控别名匹配的内置能力表。
5. `unknown`：不猜测，不显示百分比。

受管本地模型需要在 `LocalAiStatus` 中回传 `context_tokens`，激活 `llamacpp` Profile 时写入有效值。自定义 `base_url` 会改变模型实际能力；不能仅因 model 名称命中官方模型就无条件采用官方窗口，除非 endpoint 可确认或用户显式覆盖。

`/llm/capabilities` 响应扩展 `context_window_tokens` 与 `context_window_source`，设置页可显示自动解析结果。内置能力表只放 sidecar，并带单测；v1 不为了拿模型窗口而在每次对话前访问互联网。

## 5. Token 计量

### 5.1 精确值

当前 LangChain 版本的 OpenAI、Anthropic、Gemini 与 DeepSeek 适配器都能在支持的响应中提供 `AIMessage.usage_metadata`。实现时：

- 在 `run_chat` 请求作用域使用 LangChain `UsageMetadataCallbackHandler` 或等价的请求级 accumulator，收集所有模型调用累计值；
- `_astream_message_with_thought`、`_astream_filtered_events` 等前台调用 helper 在聚合 chunk 后提取单次 usage；
- OpenAI 官方 endpoint 可启用 stream usage；OpenAI-compatible 自定义 endpoint 必须先按 capability 开启，不能全局强塞 `stream_options.include_usage`，避免不兼容网关直接报错；
- 每次调用以稳定 `call_id` 登记，精确值替换估算值而不是重复累加。

### 5.2 估算值

估算器输入必须同时包含 LangChain messages 与序列化后的 tool schemas。优先级：

1. 模型适配器提供的 `get_num_tokens_from_messages`；
2. 已知 OpenAI-compatible tokenizer（项目已有 `tiktoken` 依赖）；
3. Provider/本地模型专用 tokenizer 或 tokenize endpoint（可用时）；
4. 保守的中英文/JSON 字符启发式，结果标记 `heuristic`。

估算器失败不得阻断模型调用。未知模型、未知窗口和缺 usage 都是正常降级路径。

## 6. SSE 与持久化契约

新增可重放事件 `context_usage`。事件进入现有 `chat_run_events` 账本，沿用 `seq` 去重与重连机制，不新增数据库。

示意：

```json
{
  "type": "context_usage",
  "schema_version": 1,
  "call_id": "run-id:call-3",
  "phase": "tool_selection",
  "status": "final",
  "context": {
    "input_tokens": 60902,
    "output_tokens": 1282,
    "used_tokens": 62184,
    "window_tokens": 128000,
    "utilization": 0.4858,
    "measurement_source": "provider",
    "window_source": "profile_override"
  },
  "run_total": {
    "input_tokens": 166410,
    "output_tokens": 7010,
    "total_tokens": 173420,
    "accuracy": "exact"
  }
}
```

规则：

- `status=estimated|final`；同一 `call_id` 的 final 覆盖 estimated。
- `phase=tool_selection|final_answer|background|deep_analysis|title|reflection`。
- 事件只包含计数、模型、来源和阶段，不包含 prompt、工具参数、工具结果或凭据。
- 对话结束时，前端把最新前台 `context` 与 `run_total` 写入目标 assistant `Message.usage`。旧消息没有该字段时正常显示。
- 重连回放同一个事件不得重复累计；前端消费 snapshot，不能对每次回放做增量加法。

前端类型建议：

```ts
interface MessageUsage {
  context?: ContextUsageSnapshot;
  runTotal?: TokenTotals;
}
```

会话累计由已持久化消息派生，不另建第二份权威状态。

## 7. UI 设计

### 7.1 位置

全页 Agent 对话放在输入框下方辅助提示行右侧，即用户截图红框处；左侧继续显示快捷键/运行时提示。侧边 Agent 面板复用同一组件，但采用更窄尺寸。

- 全页：约 152 px × 6 px，右侧附一个常显百分比。
- 侧栏：约 96 px × 6 px；空间不足时只保留进度条，百分比进入 tooltip。
- 离线或未配置模型时沿用现有“前往设置”操作，不与用量计抢位。
- 新会话尚无用量时显示灰色空轨道与 `—`；窗口未知时显示灰色斜纹和已知 token 数，不显示伪百分比。

### 7.2 颜色与状态

- 0–65%：绿色。
- 65–85%：由绿色平滑过渡到黄色。
- 85–100%：由黄色平滑过渡到红色。
- 100% 以上按满格红色显示，并在 tooltip 标明已超出已知窗口。

颜色不能是唯一信息：组件同时提供百分比文字、tooltip 与 `role=progressbar`/ARIA 值。`prefers-reduced-motion` 下禁用任何过渡动画；默认也不使用闪烁或脉冲。

### 7.3 悬停/聚焦详情

```text
上下文       62,184 / 128,000 tokens（48.6%）
最近调用     输入 60,902 · 输出 1,282
本次运行累计 173,420 tokens
本会话累计   428,105 tokens
统计来源     Provider 精确值 · 窗口来自 Profile
```

如果为估算值，标题与来源都显示“约”；键盘聚焦必须能打开同一详情，不能只有鼠标 hover。

## 8. 与压缩和溢出保护的关系

当前 `_maybe_compress` 用 `_MAX_HISTORY_MSGS=40` 和 `_MAX_HISTORY_CHARS=120_000` 固定阈值，只在进入 ReAct 循环前检查一次。它不能适配 32k、128k、1M 等不同窗口，也不能约束工具循环内部增长。

本功能分两层交付：

1. **可观测层**：先把窗口和用量如实显示，不改变消息或调用行为。
2. **保护层**：复用同一个 token estimator，把跨回合压缩和循环内压缩改为 token 预算；建议 70% 进入预警/可压缩区，85% 主动压缩，95% 在为输出预留预算后拒绝继续扩张并优雅收尾。

保护层必须以完整 `(AIMessage tool_calls + 全部 ToolMessage)` 为压缩单位，遵守既有《单轮上下文压缩与工具轮次预算》设计。进度条的分母始终是物理窗口，不因安全阈值而伪造占用率。

## 9. 实现切片

### Slice A：窗口能力与配置

- `LlmProfile`/Tauri/前端类型增加 `context_window_tokens`。
- 设置页增加“自动 / 自定义”。
- sidecar 增加 resolver 和内置能力表。
- `LocalAiStatus` 返回受管 llama.cpp 实际 context。

### Slice B：计量与事件

- 新增 token estimator、请求级 usage accumulator 和调用分类。
- 前台调用发送 estimated/final `context_usage`。
- run supervisor 按现有机制持久化、回放。
- Provider 不返回 usage 时稳定降级。

### Slice C：前端展示与会话持久化

- `Message.usage`、SSE 事件处理和 conversation 派生累计。
- 新增 `ContextUsageBar`，接入全页与侧栏输入区。
- tooltip、未知态、估算态、ARIA 与 i18n。

### Slice D：token 预算压缩与保护

- 用 token 阈值替代固定字符阈值。
- 在工具循环中按完整调用/结果轮次压缩。
- 增加输出预留与接近满窗时的优雅收尾。

Slice D 可以独立排期，但 A–C 不应依赖它才能上线。

## 10. 验收标准

1. 两个上下文长度不同的 Profile 在相同 token 用量下显示不同占用比例。
2. Provider 返回 usage 时，完成调用后显示精确输入/输出/总量；不返回时显示“约”且不中断对话。
3. 未知窗口不显示百分比；用户填写自定义窗口后立即可以计算。
4. 受管 llama.cpp 使用实际 `--ctx-size`，不是 GGUF 理论最大值。
5. 多轮工具调用时，进度条跟随最近前台调用；后台压缩/标题调用不会让进度条错误回落。
6. run 累计不会因 estimated→final、SSE 重连或事件回放而重复计数。
7. 切换 conversation 后各自显示自己的用量；重启加载历史后仍可恢复。
8. 65%/85% 边界颜色正确，未知/超限/估算态可辨识，并通过键盘与屏幕阅读器读取。
9. 用量事件和持久化内容不包含 prompt、工具参数、工具结果或凭据。
10. sidecar estimator/resolver/accumulator 单测、前端事件/组件/持久化单测、真实 Provider 与无 usage 兼容网关各至少一次冒烟通过。

## 11. 非目标

- v1 不做金额账单或不同 Provider 的价格换算。
- 不把 token 累计当作上下文占用。
- 不要求每个自定义 OpenAI-compatible endpoint 都支持流式 usage。
- 不在每次对话前联网抓取模型规格。
- 不因显示功能自动删除历史；压缩与保护按 Slice D 单独验收。
