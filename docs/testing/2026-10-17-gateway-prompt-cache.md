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
