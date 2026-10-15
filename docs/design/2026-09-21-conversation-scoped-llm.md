# 对话级模型绑定（Conversation-Scoped LLM）

- 日期：2026-09-21
- 需求：REQ-29
- 状态：设计定稿（待用户批准）
- 相关代码：`src-tauri/src/commands/conv_history.rs`、`src-tauri/src/commands/config.rs`、`src-tauri/src/sidecar.rs`、`sidecar/tlb_agent/core/llm.py`、`sidecar/tlb_agent/agents/research_agent.py`、`ui/src/components/AppTitleBar.tsx`

## 1. 目标

同一进程内，**不同对话使用不同模型**（含不同供应商），且对话进行中可切换、下一轮生效。

三条规则：

1. 当前对话用哪个模型由该对话自身决定，而非全局设置。
2. 模型可切换：A 对话用 Model A，B 对话用 Model B。
3. A 对话执行中可切到 Model B 继续。

## 2. 现状（已核实的事实）

| 事实 | 证据 |
|---|---|
| 每个对话回合已带 `session_id`（= convId） | `sidecar/tlb_agent/core/models.py:61` |
| 模型是进程级读死的 | `core/llm.py:276 get_llm()` 只读 `AgentSettings.tlb_llm_*` |
| 模型实例逐次构建、无缓存 | `get_llm` 直接 `return _build_chat_model(...)` |
| `bind_llm_session` 只做 OpenCode 路由头，不参与选模型 | `core/llm.py:34` |
| 会话索引可扩展可选字段 | `conv_history.rs:63 ConvMetaEntry` 已有 `projectBinding`/`note`/`status` 先例 |
| 全局 profile 为 `HashMap<provider, LlmProfile>` | `commands/config.rs:96`、`app_control.rs:182` |
| Key 已在 spawn 时按 provider 读入 | `commands/sidecar.rs:77 keychain::load_all_keys()` |
| 环境变量注入点在 spawn | `src-tauri/src/sidecar.rs:455-457` |

**结论**：模型选择应挂在"每个请求"的上下文上（`session_id` 已贯穿到调用点），而不是进程环境变量。**无需重启 sidecar。**

## 3. 方案

### 3.1 数据模型：会话内联 override 快照

`ConvMetaEntry` 新增可选字段：

```rust
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct ConversationLlmOverride {
    pub provider: String,
    pub model: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub base_url: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reasoning_effort: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub max_output_tokens: Option<u32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub temperature: Option<f32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub context_window_tokens: Option<u32>,
    pub updated_at: i64,
}
```

`ConvMetaEntry` 加：

```rust
#[serde(rename = "llmOverride", skip_serializing_if = "Option::is_none")]
pub llm_override: Option<ConversationLlmOverride>,
```

**为什么内联快照而不只存 profileKey**：`llm_profiles` 是 `HashMap<provider, LlmProfile>`，**同一 provider 只能保存一份配置**；同 provider 多端点（如不同 base_url）会被互相覆盖。内联快照语义确定、可回退、不依赖其他 map 的顺序。代价：设置页改 profile 后旧对话**不自动跟随**——这是**刻意设计**：对话绑定的就是当时那个模型。

**向后兼容**：`Option` + `skip_serializing_if`，老 `_index.json` 无该字段时反序列化为 `None`，行为等同全局默认。

### 3.2 生效时机：下一轮生效

- `set_conv_llm` 只写会话索引，**不动正在运行的回合**。
- `run_chat` 在下一条消息进入时解析 override 并绑定到 per-request ContextVar。
- 正在运行的回合内 `get_llm()` 仍读旧值 → 天然满足"下一轮生效"，无需中断、无需锁。

### 3.3 请求层解析

Python 侧（`core/llm.py`）：

```python
_llm_override: ContextVar[dict | None] = ContextVar("llm_override", default=None)

def bind_llm_override(override: dict | None) -> Token:
    return _llm_override.set(override)

def resolve_api_key(provider: str) -> str | None:
    keys = _load_llm_keys()           # 解析 TLB_LLM_KEYS JSON
    return keys.get(provider)
```

`get_llm()` 内：

```python
ov = _llm_override.get()
if ov:
    provider = ov["provider"]; model = ov["model"]
    base_url = ov.get("base_url") or None
    api_key  = resolve_api_key(provider)
    if provider not in _LOCAL_PROVIDERS and not api_key:
        raise LLMConfigError(f"provider {provider} 未配置 API Key")
    return _build_chat_model(provider, model, api_key, base_url, inference, purpose, session_id=session_id)
# 未命中 → 原路径（settings 全局）
```

`run_chat` 在 `bind_llm_session(req.session_id)`（`research_agent.py:2082`）旁解析该对话的 override 并 `bind_llm_override(...)`。override 来源：随请求下发（`ChatRequest.llm_override` 可选字段）或 Host API 按 convId 查询。**倾向随请求下发**——前端已持有会话元数据，且避免每回合多一次 IPC。

### 3.4 凭据下发

`sidecar.rs` spawn 时新增：

```rust
.env("TLB_LLM_KEYS", serde_json::to_string(&keychain::load_all_keys()).unwrap_or_default())
```

**边界不变**：复用既有 `load_all_keys()`（`sidecar.rs:77` 已在用），不新增 Keychain 读取路径。同时把已有 `api_key_providers`（哪些 provider 存了 key，非密文）注入供 UI catalog 判定置灰。

**命名约束**：注入前经 `is_llm_key` 过滤（排除 `search_*` / `voice_*`），而 Keychain 的条目名就是 UI `PROVIDERS` 的 `id`。名单必须与 UI 目录保持同步，否则该 Provider 的 Key 进不了 `TLB_LLM_KEYS`，对话级跨 Provider 切换会拿不到 Key——曾出现此 bug：无 Key 的 `custom` 被 Python 当成本地运行时，把字面量 `local` 当 Bearer 发给远端网关，收到 401 `invalid_bearer_token`（见 REQ-87）。同步性由 `sidecar.rs` 的 `llm_key_filter_covers_ui_provider_catalog` 测试守住。

### 3.5 UI

`AppTitleBar.tsx` 当前顶部徽标（`ui/src/components/AppTitleBar.tsx:612-623` 与 `:971`）改为下拉：

- 数据源：`get_llm_catalog`（各 provider 的 profile + 历史模型 + `api_key_configured`）。
- 当前项：来自当前对话的 `llmOverride`，无则回落 `get_active_llm`。
- 未配置 key 的 provider **置灰不可选**。
- 选择后调 `set_conv_llm(convId, override)`；正在跑回合时提示"下一轮生效"。

## 4. 备选方案与否决理由

| 方案 | 否决理由 |
|---|---|
| 每次切换重启 sidecar | 会杀掉其他会话、有秒级中断，与"不同对话并行不同模型"矛盾 |
| 只存 profileKey | `llm_profiles` 按 provider 唯一，同 provider 多端点互相覆盖 |
| 请求路径实时查 Host 取 key | 每回合多一次 IPC，key 在请求路径裸露；spawn 注入是既有模式 |
| 扩展 `llm_model_history` 承载配置 | 该结构只存 model id，不含 base_url/生成参数 |

## 5. 改动文件清单

| # | 文件 | 改动 |
|---|---|---|
| 1 | `src-tauri/src/commands/conv_history.rs` | 新增 `ConversationLlmOverride`；`ConvMetaEntry.llm_override`；`set_conv_llm`；`ensure_entry` 初始化 |
| 2 | `src-tauri/src/commands/config.rs` | 新增 `get_llm_catalog` |
| 3 | `src-tauri/src/sidecar.rs` | 注入 `TLB_LLM_KEYS` |
| 4 | `src-tauri/src/lib.rs` | 注册 `set_conv_llm` / `get_llm_catalog` |
| 5 | `sidecar/tlb_agent/core/llm.py` | `_llm_override` ContextVar + `bind_llm_override` + `resolve_api_key`；`get_llm` 优先 override |
| 6 | `sidecar/tlb_agent/core/settings.py` | `tlb_llm_keys` 字段 |
| 7 | `sidecar/tlb_agent/core/models.py` | `ChatRequest.llm_override` 可选字段 |
| 8 | `sidecar/tlb_agent/agents/research_agent.py` | `run_chat` 绑定 override；`resolve_context_window` 用 override |
| 9 | `ui/src/lib/tauri.ts` | `setConvLlm` / `getLlmCatalog` 封装 |
| 10 | `ui/src/components/AppTitleBar.tsx` | 徽标改下拉 |
| 11 | 测试 | Rust 索引序列化往返；Python override 优先级；前端下拉交互 |

## 6. 验收与回退

- 验收见 REQ-29 的 AC1–AC12。
- 回退：所有改动均可通过 git revert；老索引无新字段时不受影响。
- 验证命令：`cargo check -p tlb-tauri`、`pytest sidecar/tests`、`cd ui && npx tsc --noEmit && pnpm build`。

## 7. 监督边界声明

不修改：凭据/Keychain 读取边界、generation 指针与回退实现、评测基线与晋升规则、监督器自身、外部不可逆副作用授权边界。
