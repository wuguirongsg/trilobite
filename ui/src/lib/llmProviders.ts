/**
 * 本地 / 自托管 provider 的凭据口径。
 *
 * 与 Host 侧 `is_local_llm_provider`（src-tauri/src/commands/sidecar.rs）保持同一份清单：
 * 这些 provider 不需要 API Key，Host 启动 sidecar 时不会读取 Keychain，
 * 也不会把 provider 写进 `api_key_providers`，因此 `has_api_key` 对它们恒为 false。
 * 改这里要同步改 Host 那份，反之亦然。
 */
const LOCAL_LLM_PROVIDERS = new Set(["ollama", "llamacpp", "lmstudio", "vllm", "sglang"]);

/** 该 provider 是否需要「已保存 API Key」才能发消息。 */
export function providerRequiresApiKey(providerId: string | null | undefined): boolean {
  if (!providerId) return true;
  return !LOCAL_LLM_PROVIDERS.has(providerId);
}
