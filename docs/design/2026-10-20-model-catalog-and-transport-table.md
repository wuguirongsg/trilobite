# 模型目录表：把协议 / 地址 / 推理与生成参数收敛为一份可维护数据

- 日期：2026-10-20
- 状态：设计待评审
- 触发问题：`opencode/gemini-4-argon-contributor` 返回 `400 ModelProtocolUnsupported`
- 关联提交：`cd8bb53`（同类问题的上一次修补）、`f966443`（引入 provider_adapters）

## 1. 问题

一个 400 暴露的不是单点缺陷，而是四处分散的硬编码判断：

| 判断 | 位置 | 形式 |
|---|---|---|
| 模型该走哪条 wire protocol | `core/provider_adapters.py` `_OPENCODE_*_PREFIXES` | 前缀元组 + 兜底 `chat` |
| 网关地址要不要改写 | `provider_adapters.opencode_endpoint` | 域名 + 路径字符串判断，只认 openai/anthropic 两段 |
| 模型支持哪些推理档位 | `core/inference.py` `get_reasoning_capabilities` | 逐 provider 的正则/版本比较硬分支 |
| 档位怎么变成请求参数 | `core/inference.py` `resolve_inference_options` | 逐 provider 的 `if/elif` 分支 |
| 用户地址与参数存哪 | `config.rs` `llm_profiles: HashMap<provider, LlmProfile>` | **每 provider 仅一份** model + base_url + 参数 |

后果：

1. 新增模型（尤其聚合网关）必须改代码、发版；未收录模型被静默猜成 `chat`。
2. 网关的第三种传输（Google 原生 `…/google/v1beta/models/{id}`）在数据里无法表达，因为地址改写函数只认识两段。
3. 同一 provider 下不同模型要用不同主机/路径时，用户只有**一个**地址字段，切换模型等于覆盖它。
4. 每加一个模型要同时改三处（协议前缀、推理能力、参数映射），易漏，且漏了只有运行时 400 才暴露。

## 2. 目标与非目标

目标：

- 给定 `(provider, model)`，能从**一份表**得到：wire protocol、最终 base URL、推理能力、生成默认值。
- 新增/修正模型 = 改表里一行，不改逻辑；无需重新发版也能由用户覆盖。
- 协议、地址、参数对 opencode / openrouter / 自定义聚合网关使用同一套机制。
- 每个模型可以有自己的地址与参数（配置按 `(provider, model)` 索引）。
- 未收录模型不再是静默猜测，而是显式兜底 + 可见提示。

非目标（本轮不做）：

- 不做按网关 `/models` 元数据自动推导协议（网关不发布协议字段，仍须人工核实）。
- 不做失败后自动切换 protocol 的自愈重试（留作后续增强，见 §7）。
- 不把协议表复制到 Rust；Rust 只存用户覆盖。

## 3. 设计

### 3.1 唯一事实来源：`ModelSpec`

新增 `sidecar/tlb_agent/core/model_catalog.py`，纯数据 + 纯查表，不含网络与 SDK 调用：

```python
Transport = Literal["chat", "messages", "responses", "google"]

@dataclass(frozen=True)
class ReasoningSpec:
    efforts: tuple[ReasoningEffort, ...]
    default_effort: ReasoningEffort = "provider_default"
    can_disable: bool = False
    mandatory: bool = False
    stream_visibility: Literal["full", "summary", "none", "unknown"] = "unknown"
    # 参数机制（不是参数值）：决定 kwargs 怎么构造
    param_style: ParamStyle
    budget_map: Mapping[str, int] | None = None

@dataclass(frozen=True)
class ModelSpec:
    provider: str              # 归一化后的 gateway / provider
    match: str                 # 模型名匹配（小写比较，支持尾 `*`）
    transport: Transport
    base_url: str | None = None          # 该模型专属地址；None 走网关规则
    reasoning: ReasoningSpec | None = None
    max_output_tokens: int | None = None
    context_window_tokens: int | None = None
    temperature: float | None = None
    supports_vision: bool = False
    source: Literal["builtin", "user"] = "builtin"
    note: str = ""             # 依据来源（文档 URL / 实测日期），便于追溯
```

关键点：

- **`client` 不再独立存在**，由 `transport` 经一张映射表推导（`messages→anthropic`、`responses→openai+use_responses_api`、`google→gemini`、`chat→` 再由 provider 决定 openai/openai_compatible/deepseek）。减少一个可以互相矛盾的自由度。
- `param_style` 只选**机制**（`anthropic_thinking` / `gemini_thinking_level` / `gemini_thinking_budget` / `openai_reasoning` / `deepseek_thinking` / `effort_field` / `enable_thinking` / `extra_body_reasoning`），参数值（如各档 budget token 数）放 `budget_map`。这是策略与机制分离：表说"用哪种机制、什么值"，代码只保留"机制怎么翻译成 kwargs"。
- `note` 记录依据，避免下次又靠猜；表里每条都写来源。

### 3.2 匹配与优先级

- 归一化 provider 复用现有 `gateway_provider()`（custom + 已知域名 → opencode/openrouter/teamorouter）。
- 优先级：**用户覆盖（精确 model）> 内置精确 model > 用户覆盖（pattern）> 内置 pattern（最长前缀）> provider 兜底条目 > 全局兜底**。
- 匹配用 glob（仅支持尾部 `*`），不引入正则。版本号差异（`glm-5.2` / `glm-5.3`）在表里各占一行——表变长、逻辑变简单，符合"表示重于逻辑"。
- 每条 provider 至少一条 `match="*"` 兜底条目，`note` 写明"未收录模型兜底"，解析结果带 `is_fallback=True`，供 UI 与日志使用。

### 3.3 地址解析：三层，无模板引擎

1. `ModelSpec.base_url`（模型专属，最高优先）
2. **网关传输根表**：`GATEWAY_TRANSPORTS[provider][transport]`，例如

   ```python
   "opencode": {
       "chat":      "https://opencode.ai/inference/go/openai/v1",
       "responses": "https://opencode.ai/inference/go/openai/v1",
       "messages":  "https://opencode.ai/inference/go/anthropic/v1",
       "google":    "https://opencode.ai/inference/go/google/v1beta",
   }
   ```
   旧 Zen 地址（`/zen/go/v1`）保留为兼容分支，命中即按 transport 在 `/v1` 之上拼对应后缀。
3. provider 默认 base_url（现有 `PROVIDERS` 默认值）

用显式表代替 URL 模板字符串：可读、可测、不可能拼出错。**不引入 `{transport}` 占位符语法**——那等于自造 DSL，收益不抵维护成本。

### 3.4 推理与生成参数并入表

`get_reasoning_capabilities(provider, model)` 保留为**查表函数**（签名不变，调用方不用改），内部只做：解析 ModelSpec → 取 `reasoning` → 返回 `ReasoningCapabilities`。逐 provider 的正则分支全部删除，迁进表数据。

`resolve_inference_options` 同样只按 `param_style` 分发到一组小的构造函数，删掉 provider 名 `if/elif`。temperature 是否允许、`max_output_tokens` 还是 `max_tokens`、mandatory 降档规则继续留在这一层（它们由 `param_style` + 能力字段决定，不需要每模型硬编码）。

### 3.5 配置模型升级：profile 按 `(provider, model)` 索引

```rust
// 之前：provider -> profile（每 provider 仅一份 model + base_url + 参数）
// 之后：provider -> model -> profile
pub llm_profiles: HashMap<String, HashMap<String, ModelProfile>>,
```

- 这正面回答"地址字段只有一个"：地址与参数挂在**模型**上，切模型即换地址。
- 迁移：加载时若发现旧格式（`HashMap<String, LlmProfile>`），就地升级为 `{provider: {profile.model: profile}}`；用 `#[serde(untagged)]` 兼容读，只写新格式，二次读取幂等。迁移逻辑要有单测（旧 JSON → 新结构 → 再读一次不变）。
- 对话级 override 已有 `{provider, model, baseUrl, ...}` 内联快照，语义天然一致，不改协议、只改取值来源（从 `providers[provider].models[model]` 取）。

### 3.6 UI

设置 → LLM 服务：每个 provider 展开后是**模型清单**（内置目录 + 用户新增 + 历史），每行可编辑 Endpoint / 推理档位 / 最大输出 / 上下文窗口；当前生效模型高亮。未收录模型行标 `未收录（按 chat 兜底）` 并提供"从这里纠正协议"入口（写用户覆盖层）。这正是把"唯一地址输入框"变成"每个模型一行"。

## 4. 关键取舍

| 决策 | 选择 | 理由 | 被否决 |
|---|---|---|---|
| 目录表形态 | Python 数据模块 + sidecar 端点 | 已有 `get_reasoning_capabilities` 端点在用；类型检查；单一来源 | JSON 文件（需 schema 校验 + 打包 + 双端读取）、Rust 侧复制（边界污染） |
| 匹配方式 | glob 尾通配 + 显式多行 | 可读、可 diff、不可能回溯爆炸 | 正则（难核对）、按版本号算术比较（隐式规则，正是当前 bug 来源） |
| 地址表达 | 网关传输根表 | 显式、可测 | URL 模板字符串（自造 DSL） |
| 用户覆盖 | 配置按 `(provider, model)` | 直接解决"一个 provider 多地址" | 新增独立 overlay 文件（多一层概念、多一处同步） |
| 未知模型 | 兜底 + `is_fallback` 标记 + UI 提示 | 保持可用（worse is better），但不再假装正确 | 直接报错拒绝（会让新模型完全不可用） |

## 5. 风险与未验证项

1. ~~OpenCode google 传输是否接受现有 OpenCode key~~ → **已实测通过（2026-10-20）**。
   `https://opencode.ai/inference/go/google/v1beta/models/gemini-4-argon-contributor:generateContent`
   在 `x-goog-api-key`、`Authorization: Bearer`、两者并存三种组合下均返回 200（正文 `pong`）。
   附带发现：**该端点强制要求 `x-opencode-session` 头**，缺失即
   400 `{"type":"MissingSessionID"}`——这不在原方案里，已作为硬约束写进目录表。
2. ~~`ChatGoogleGenerativeAI` 的 `base_url` 拼接方式~~ → **已实测确认**。`base_url` 透传为
   `HttpOptions(base_url, api_version)`，google-genai 的 `join_url_path()` 把
   `/{api_version}/models/{model}:generateContent` 拼在其后。因此
   `base_url="…/inference/go/google"` + `api_version="v1beta"` 正好命中官方端点；
   自定义请求头须走 `additional_headers`（不是 Anthropic/OpenAI 客户端用的 `default_headers`）。
3. openrouter / 自定义聚合商的协议分布没有公开端点表，只能逐条核实；未核实的一律走兜底，
   由目录表自动标注「既有规则迁移（未经外部端点表核实）」。
4. 配置结构变更属于用户数据变更，迁移必须幂等且有回退路径（保留旧字段读取能力一个版本）。

## 6. 落地顺序

1. **T1 spike**：验证 google 传输可行性（真实 key，最小请求）。
2. **T2 目录表**：`model_catalog.py` + opencode 全表（含官方端点表 27 条）、openrouter/anthropic/openai/gemini/deepseek 迁入。
3. **T3 解析器**：三层地址解析、优先级、兜底与 `is_fallback`。
4. **T4 参数层**：`inference.py` 改为查表 + `param_style` 分发。
5. **T5 配置**：Rust 键升级 + 迁移 + commands + 单测。
6. **T6 UI**：模型清单与每模型字段。
7. **T7 验收**：路由矩阵测试（官方端点表逐条断言）+ 真实请求 + 文档。

## 7. 后续增强（本轮不做）

协议自愈：捕获 `ModelProtocolUnsupported` 时按 transport 优先级重试一次，命中后写用户覆盖层并在 UI 提示"已自动纠正协议"。收益明显但要防误判与额外扣费，等目录表稳定后再评估。


## 8. 实施进展（后端 T1–T4，2026-10-20）

已落地：

- `sidecar/tlb_agent/core/model_catalog.py`：`ModelSpec` / `ReasoningSpec` /
  `GATEWAY_TRANSPORT_ROOTS` + `resolve_model_spec()`；`fnmatch` 匹配、先命中先返回。
- `provider_adapters.py`：只做 `Transport → (client, protocol, reasoning_transport)` 映射与
  网关地址改写，协议事实全部来自目录表；新增 `google` 传输。
- `inference.py`：`get_reasoning_capabilities` 改为查表（签名不变），
  `resolve_inference_options` 按 `param_style` 分发，删除逐 provider 的 `if/elif`。
- `llm.py`：gemini 客户端支持 `base_url` + `api_version` + `additional_headers`。

验证证据：

- `sidecar/tests/test_model_catalog.py`（新增）：以官方端点表 30 个模型为夹具断言
  transport 与最终 URL；覆盖 minimax 家族分歧、Zen 地址兼容、兜底标记、用户覆盖优先级。
- `pytest sidecar/tests`：1433 passed / 2 failed，两个失败在 `tools/`（视觉消息文案、
  后台进程清理），已在 HEAD 干净副本上复现，属既有问题。
- 真实请求：走应用自身 `_build_chat_model("opencode","gemini-4-argon-contributor",…)`
  返回 `pong`（客户端 `ChatGoogleGenerativeAI`、`…/inference/go/google`、`v1beta`、
  `x-opencode-session` 已注入）。

未做（下一轮 T5–T6）：Rust 侧 `llm_profiles` 键升级为 `provider→model→profile` 与迁移、
设置页改为按模型的清单。


## 8. 实施结果（2026-10-20）

| 任务 | 状态 | 证据 |
|---|---|---|
| T1 google 传输可行性 | 完成 | 真实请求 200 + 正文 `pong`；`x-opencode-session` 为硬性要求（缺失 400 MissingSessionID） |
| T2 目录表 + opencode 全表 | 完成 | `core/model_catalog.py`，官方端点表 29 个模型逐条收录 |
| T3 解析器 + 三层地址 | 完成 | `provider_adapters.py` 只保留 Transport→client 映射；`is_fallback` 标记 |
| T4 参数表驱动 | 完成 | `inference.py` 按 `param_style` 分发，逐 provider 分支删除 |
| T5 配置键升级 | 完成 | `llm_profiles: provider → model → profile`，untagged 兼容旧格式，迁移幂等（单测） |
| T6 设置页模型清单 | 完成 | 「已保存的模型」一行一个模型，含各自地址与参数 |
| T7 验收 | 完成 | 路由矩阵测试 + 真实请求 + 全量回归 |

实测结论（修正 §5 的风险项）：

1. google 端点的鉴权头不敏感（`x-goog-api-key`、`Bearer`、两者并存均 200），真正的硬约束是 `x-opencode-session`。
2. `ChatGoogleGenerativeAI(base_url=…, api_version="v1beta")` 按 `base_url + /{api_version}/models/{model}:generateContent` 拼接，配合 `additional_headers` 可注入会话头，端到端可用。
3. openrouter / 自定义聚合商的协议分布仍无公开端点表，表内未收录者走 provider 兜底并标 `is_fallback`。

遗留：REQ-MC-4 的 UI 侧「未收录模型（按 chat 兜底）」提示尚未接入设置页；协议自愈（§7）未开工。
