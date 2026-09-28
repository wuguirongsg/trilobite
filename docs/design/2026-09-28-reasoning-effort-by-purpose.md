# ADR：按用途分流的推理档位（reasoning effort by purpose）

- 日期：2026-09-28（2026-09-29 更新：实测裁决 + 默认策略反转）
- 状态：已采纳（A3 + C + 1 + H 全部落地）
- 相关代码：`sidecar/tlb_agent/core/inference.py`、`sidecar/tlb_agent/core/models.py`、`sidecar/tlb_agent/agents/research_agent.py`
- 相关测试：`sidecar/tests/test_inference_options.py`

## 实测裁决（2026-09-29，决定性证据）

对 `https://api.deepseek.com`（model `deepseek-flash`）发起 4 组真实请求：

| # | 请求组合 | HTTP | 说明 |
|---|---|---|---|
| 1 | `thinking:{type:"disabled"}` | 200 | 网关**接受** disabled → `can_disable=True` 假设成立 |
| 2 | `thinking:{type:"enabled"}` 无 tools | 200 | 可开启 |
| 3 | `thinking:{type:"enabled"}` + tools + `tool_choice:"auto"` | 200 | **共存** |
| 4 | `thinking:{type:"enabled"}` + tools + 强制 tool | 200 | **共存** |

补充验证响应体：组合 3 返回**真实产生 123 字符 `reasoning_content`**；组合 1（disabled）无 reasoning_content。

**结论**：
1. DeepSeek 的 thinking **可以**与工具调用（含强制 `tool_choice`）共存，此前"强制降级以规避 400"的
   理由**不成立**（至少对 deepseek 官方端点如此）。
2. 因此工具轮强制关闭推理是**过度保守**的设计，直接导致"Agent 对话看起来全程不思考"。
3. 边界：仅验证 deepseek 官方端点；opencode zen/go 网关因凭据在 Keychain（监督边界不可读）**未能实测**，
   其对 thinking 的接受度**未验证**，沿用同一降级策略时风险自担。

## 背景

用户反馈：在 Agent 对话中，DeepSeek 这类变量推理模型「看起来全程不思考」。核查后确认，这不是崩溃，而是
`resolve_inference_options` 中**刻意按用途分流**的设计所产生的可观测副作用。

## 事实链（核实过的现状）

1. `InferenceOptions.reasoning_effort` 默认 `provider_default`；`resolve_inference_options` 在
   `effort == "provider_default"`（或模型不支持推理）时**提前返回，不写入任何 thinking 参数**，
   请求体完全交给网关。
2. 一轮对话构造三个模型实例：
   - `llm`（purpose=`final_answer`，不降级，档位等于用户所选）
   - `tool_llm`（purpose=`tool_selection`）
   - `background_llm`（purpose=`background`）
3. **真正跑 ReAct 工具循环的是 `tool_llm`**；当它返回无 `tool_calls` 时，其 `content` 直接作为用户可见正文，
   `final_answer` 实例仅在正文为空时兜底。
4. `purpose in {"tool_selection", "background"}` 且模型 `can_disable=True`（DeepSeek 变量推理模型满足）时，
   档位被强制降为 `"none"`，`extra_body.thinking.type = "disabled"`。
   该行为由单测 `test_tool_selection_disables_optional_reasoning` 锁定。

**推论（作为设计事实而非缺陷）**：由于用户可见正文多来自 tool_selection 实例，即便把全局档位调到 `high`，
主流路径仍是 thinking 关闭；`final_answer` 的思考只在兜底路径生效。

## 决策

### D1（已采纳，A3）：删除 `ChatRequest.thinking_enabled` 死开关

**决定**：移除 `thinking_enabled` 字段。

**理由**：
- 该字段全仓库**无任何写入方**（前端不发、其他代码不设），且其转换目标是 `"auto"`——
  一个 DeepSeek 的 `efforts` 元组中**不存在**的档位，必然回落到 `provider_default` 并产生 warning。
  即：开关既无人按，按了也无效。
- 与 `reasoning_effort` **语义重叠**。"是否开启思考"的唯一真相来源就是 `reasoning_effort`（UI 已有档位下拉）。
- 保留它只会制造"有个开关但没用"的困惑，属于典型的遗留死代码。

**替代方案**：
- A1 保留字段但改映射为 `caps.default_effort`：仍是死代码，只是"死得更正确"。否决——没消除困惑源。
- A2 保留字段并在前端真正下发：需要新增前端 wiring，且与 `reasoning_effort` 职责重叠。否决。

**不变量**：删除仅涉及字段定义与唯一读取点，无对外契约引用（已核实）。

### D2（已实施，C）：工具轮降级策略可配置化

**现状（改前）**：`purpose in {"tool_selection","background"} ⇒ 强制 none` 是硬编码策略，把"模型能否关闭"
（`can_disable`）当作"工具轮是否该关闭"（策略）使用。
**问题**：这是"全有/全无"的硬策略，导致 tool_selection 这一个降级吞掉整个主流思考能力。
**已实施**：`InferenceOptions` 新增 `tool_selection_reasoning: "auto" | "follow"`，**默认 `follow`**：
- `follow`（新默认）：工具轮**沿用用户所选档位**，不再降级 → Agent 对话可全程开启 thinking。
- `auto`（旧行为，显式可选）：可关闭的模型降为 none，mandatory 模型降到最低档。

**决策依据**：实测已证伪"thinking 与工具调用冲突"（见上），故默认不再保守降级。

### D3（已实施，1）：可观测性

`ResolvedInference.as_event()` 新增 `tool_selection_reasoning` 字段，使 UI/日志可看到当前工具轮策略。
（注：`effective_effort` 本就按 purpose 解析，UI 展示的是该次请求的真实生效档位。）

## 兼容边界（隐性策略显性化，2026-09-29 更新）

| 场景 | 现行行为（默认 follow） |
|---|---|
| 模型不支持推理 | 不发 thinking 参数，回落 `provider_default` |
| `reasoning_effort == provider_default` | 不发 thinking 参数 |
| `purpose ∈ {tool_selection, background}`（默认 follow） | **不降级，沿用用户档位** |
| 同上，显式 `tool_selection_reasoning="auto"` 且 `can_disable` | 强制 `none` → `thinking.type=disabled` |
| 同上，`auto` 且 `mandatory`（不可关闭） | 降到最低可用档（`low` 或有则取最低） |
| `purpose == final_answer` | 不降级，等于用户所选档位 |

## 影响面

- A3：`core/models.py`（删 `thinking_enabled`）、`agents/research_agent.py`（删失效转换块）。
- C：`core/inference.py`（`InferenceOptions.tool_selection_reasoning` + `resolve` 解耦 can_disable 与降级决策 + `as_event` 暴露策略）。
- 1：默认策略由"工具轮强制关"改为"沿用用户档位"。
- 行为变更（默认）：**Agent 对话的工具轮现在会按用户档位开启 thinking**，可能增加时延与 token 成本。
- 测试：`test_inference_options.py` 5 条旧断言改为显式 `auto` 路径，新增 1 条锁定 `follow` 默认；38 passed。
- 清理了 `reasoning_effort` 被写入非法值 `"auto"` 的唯一路径。

## 遗留问题

1. DeepSeek 思考模式 × 强制 / 自动 `tool_choice` 的真实兼容性（实测待做，D2 前置门）。
2. 工具轮默认是否应开启思考——性能/时延 vs 质量，待产品决策。
3. 档位标签与真实请求的一致性（D3）。
