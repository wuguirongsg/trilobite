# Reasoning / Thinking 流兼容性修复计划

- 日期：2026-09-28
- 状态：Accepted / In progress
- 范围：Python sidecar 的模型选择、推理流归一化与契约测试
- 非目标：引入 Node 模型网关；把智能层整体迁移到 Vercel AI SDK；展示供应商不返回的隐藏思维链

## 1. 问题与目标

OpenCode DeepSeek 已收到 `reasoning_effort=high` 与 `thinking.type=enabled`，但当前
`opencode + chat/completions` 统一走 `ChatOpenAI`，DeepSeek 的非标准
`reasoning_content` 没有进入内部 thought 事件。相邻模型还存在结构化块字段不统一、能力声明与请求映射
不一致、测试只验证请求参数而没有验证原始流式响应的问题。

目标是保留现有 `get_llm()` 与 Python sidecar 边界，以按 provider / protocol / model family 分派的适配器
接住真实推理数据，并把不同 SDK 的响应统一为内部 reasoning delta。

## 2. 交付拆分

### T1 — OpenCode DeepSeek 专用适配

**实现**

- `opencode + DeepSeek + chat/completions` 复用现有 `TrilobiteChatDeepSeek`。
- 保留 OpenCode base URL、`x-opencode-session` 和自定义 User-Agent。
- 其他 OpenCode chat 模型继续使用通用 OpenAI-compatible 路径，不扩大行为变化。

**验收**

- 工厂返回 `ChatDeepSeek` 派生实例。
- 请求仍包含 OpenCode session headers 与 high 档参数。
- 合成 `reasoning_content` chunk 能被适配器保留。
- 既有 OpenCode protocol/header、DeepSeek replay 与 inference 测试全通过。

### T2 — Canonical reasoning delta 归一化

**实现**

- 把 reasoning 提取从 `research_agent.py` 的零散字段判断抽为独立纯函数模块。
- 支持 `reasoning_content`、`thinking`、`reasoning`、`thinking_content`、
  `reasoning_details`、`summary[].text`、内容块的 `text/content/thinking/reasoning`，以及 `<think>` 标签。
- 明确区分 reasoning 与 visible text，避免把同一结构化 reasoning 同时计入正文。
- 保留工具选择轮的公开行动说明，但在事件元数据中区分 `model_reasoning` 与 `agent_narration`。

**验收**

- DeepSeek、Anthropic、Gemini/LangChain、OpenAI Responses 四类 fixture 均得到相同内部 delta 契约。
- 普通正文不会被误识别为 provider reasoning；同一 chunk 不重复发 thought。

### T3 — Provider / protocol adapter registry

**实现**

- 新建轻量 registry，以 provider、OpenCode protocol 和 model family 解析适配器类型。
- registry 只负责客户端类型、URL 归一化、请求参数/headers、reasoning 响应策略与历史回放能力；
  `get_llm()` 继续是唯一外部入口。
- 收拢 OpenCode 的 `messages` / `responses` / `chat` 分派。
- 对能力表与请求映射做一致性校验；不能实际控制档位的模型不在 UI 宣称可控。

**验收**

- OpenCode DeepSeek→DeepSeek chat、MiniMax/Qwen→Anthropic messages、Grok/GPT/Muse→OpenAI responses、
  GLM/Kimi/MiMo/LongCat→OpenAI-compatible chat 的路由测试通过。
- 非 OpenCode provider 行为不变。
- capability 声明、有效 effort 与实际请求字段有表驱动测试。

### T4 — 原始流式契约回归

**实现**

- 建立脱敏的 raw SSE/chunk fixtures，不依赖联网和真实密钥。
- 从原始 chunk → SDK message chunk → canonical reasoning delta → thought/token 事件验证完整链路。
- 覆盖 reasoning-only、reasoning+text、reasoning+tool call、多轮工具回放、无 reasoning 与未知字段降级。
- 提供可选的凭据型 live smoke，默认不进入 CI。

**验收**

- fixture 回归能复现修复前 OpenCode DeepSeek 丢 reasoning，并在修复后通过。
- 所有 provider fixture 均验证 thought/text 不串流、不重复、工具调用不丢失。
- sidecar 相关测试全绿；真实 OpenCode DeepSeek 冒烟作为最终人工证据。

## 3. 顺序与提交边界

`T1 → T2 → T3 → T4`。每项独立提交并只在满足本项验收后把对应 `features.json` 的
`passes` 从 `false` 改为 `true`。T1 先恢复用户可见功能；T2/T3 消除同类缺陷；T4 锁定协议兼容性。

## 4. 风险控制

- 不改变凭据读取和 Keychain 边界。
- 不把模型普通正文伪装成供应商隐藏 reasoning；公开行动说明保留为单独来源。
- 不用 live API 测试作为唯一证据，避免供应商波动和凭据依赖。
- OpenCode 新模型默认走其文档声明的协议；未验证的 reasoning 能力保持 provider default，而非虚报档位。

