# 自定义网关 Claude Prompt Cache 排查

状态：VERIFY；实现缺口已确认，真实网关请求/账单对照尚未执行，未改产品实现或 features。

## 用户反馈

TeamoRouter 账单的 claude-sonnet-5 多次请求（包含约 59k–68k 输入）Cache 读取和写入均为 0，来源显示 OpenAI Python。

## 源码证据

- `sidecar/tlb_agent/core/provider_adapters.py:74-112`：普通自定义 provider 回落至 openai_compatible/chat，不依据 Claude 模型名切换 Messages。
- `sidecar/tlb_agent/core/llm.py:270-374`：自定义 base_url 传给 OpenAI 兼容客户端；原生 Anthropic 分支只为 opencode 设置 base_url，普通 anthropic 分支未传入自定义地址。
- `sidecar/tlb_agent/agents/research_agent.py:2570`：system 为普通字符串 SystemMessage；当前 sidecar/tlb_agent 未搜索到 cache_control 缓存启用标记。
- `sidecar/tlb_agent/core/context_usage.py:66-77`：用量投影只提取 input/output/total，未单独展示 cache read/write。这不能解释第三方网关账单的零缓存，但属于可观测性缺口。

## 官方资料

- https://teamorouter.com/docs/api-integration ：Claude 优先走 /v1/messages；OpenAI 兼容格式不自动开启缓存，需显式 cache_control；usage 中 cache_creation_input_tokens/cache_read_input_tokens 分别对应写/读。
- https://platform.claude.com/docs/en/build-with-claude/prompt-caching ：启用可使用顶层 cache_control 或内容块断点；命中要求前缀一致，并受最小长度和 TTL 约束。顶层新能力是否被该网关透传尚未验证，应以其明确支持的内容块方式作为初始方案。

## 结论和后续（planned）

项目对自定义网关 Claude 的协议/缓存适配不足，高度符合本次现象；未捕获用户实际请求与原始 usage，不能宣称排除网关路由或账单统计问题，也不推广到全部第三方模型。

后续最小增量：让网关传输协议可独立选择并传入 Anthropic base_url；给稳定 system/tools 与增长历史设置受支持的缓存断点；透传和展示缓存用量；用相同长前缀连续两次请求对照首次写入/随后读取，核对原始 usage 与账单。稳定前缀和动态上下文排序另做回归。不能用本地响应缓存替代供应商 Prompt Cache。


## 后续修复（implemented / experimental）

用户授权同步审计并修复 OpenRouter、OpenCode 等网关。已实施：

- `provider_adapters.py`：通过真实 URL hostname 识别 custom/openai 配置下的 TeamoRouter、OpenRouter、OpenCode；不会因未知网关使用 Claude 模型名而猜测其支持 Messages。TeamoRouter 的原始 `claude-*` 模型改走 Anthropic Messages；未知 custom 保留 OpenAI 兼容协议。
- `llm.py`：普通 Anthropic 配置正确传入自定义地址并剥除尾部 `/v1`；OpenRouter/OpenCode 未传地址时使用各自默认地址。OpenCode 保留 legacy Zen，并接受新版 `/inference/go/v1` 根路径，按模型选择 `/anthropic/v1` 或 `/openai/v1`，维持会话头。未将现有 Zen 默认地址强迁移到新版。
- `prompt_cache.py`：原生 Messages 在工具末尾、system 末尾及最后两条历史消息设置默认五分钟 ephemeral 断点（最多四个），避开 thinking；OpenRouter 通过 Chat 接口在 system 和末两条消息上设置断点。仅 Claude 及其文档明确列出的 Alibaba 显式缓存模型开启 OpenRouter 显式缓存；自动缓存模型不盲加 Anthropic 参数。调用者已有 cache_control 时尊重原策略，不额外叠加；只修改请求副本。
- OpenRouter 根据显式/ContextVar 会话 id 发送 x-session-id（最多256字符）；OpenRouter/OpenCode Chat 请求启用 stream usage。
- 保留 OpenRouter cache_write_tokens 与 DeepSeek prompt_cache_hit_tokens；不把 cache miss 伪装为 cache write。用量事件 current/final run_total 增加已报告的 cache_read_tokens/cache_write_tokens，保持 SDK 输入总量不重复累加。缺失用量不伪造为零；Anthropic TTL 分桶优先，service tier 计数不重复。
- 原生 Anthropic 流首尾用量兼容：以请求内局部状态把 message_start 的输入/缓存计数补到 message_delta，后者实际报告的值优先；只在最终 delta 交付用量一次，避免 SDK 版本/兼容网关报文差异导致丢失或双计。同步/异步流在结束时关闭底层 HTTP stream。

### 验证

- 新增 `sidecar/tests/test_gateway_prompt_cache.py`，34 项：含真实 SDK + httpx.MockTransport 验证 HTTP URL/请求体/会话头/stream_options；同步/异步 Messages、流首尾分报/完整尾报、真实 Agent 流聚合、工具回放、不修改原历史、人工缓存策略优先、thinking/未知网关边界、OpenCode 新地址和 DeepSeek/TTL/tier 计数。
- 最终定向 126 passed，包含 provider adapters、OpenCode headers、context usage、reasoning stream、DeepSeek、local defaults、conversation overrides、model pools。
- 扩展全量 1210 passed / 7 failed / 12 skipped（67.30s；执行时新增缓存测试为29项，后续补齐至34项并通过最终定向）。7项分别是 Z3 async job、logic 三项、native browser UA、shell 后代清理、vision read_image 提示。
- 从 HEAD git archive 解出隔离基线（未修改当前工作区），原7项失败全部复现（7 failed / 3 passed），故不归因于缓存修复。日志 `/tmp/trilobite-cache-pytest.log` 与 `/tmp/trilobite-cache-baseline-pytest.log` 为本次临时产物。
- git diff --check 通过；未改 UI、凭据读取边界、features 或无关在途文件。

### 资料与限制

- OpenRouter https://openrouter.ai/docs/guides/best-practices/prompt-caching （显式/自动缓存、session stickiness、cache_write_tokens、Alibaba支持模型）。
- OpenCode https://opencode.ai/docs/go/ （新版 Go 模型/协议地址）；https://github.com/anomalyco/opencode/blob/dev/packages/opencode/src/provider/transform.ts （其原生客户端的缓存标记策略对照）。
- 本轮未发送真实付费请求，没有验证网关上游兑现或账单节省。重启 sidecar 后，用相同长前缀连续请求，核对首次写入与后续读取；最小长度、TTL、前缀变化、工具集合变化、上游路由仍会影响命中。未知网关若支持 Messages，可用现有 Anthropic provider + 自定义 base URL；不凭模型名称强切未知接口。
- 新缓存计数已进入后端用量事件；本增量未增加前端缓存数字展示。
