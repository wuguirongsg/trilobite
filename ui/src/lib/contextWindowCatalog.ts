const BUILTIN_CONTEXT_WINDOWS: Record<string, number> = {
  "aliyun:qwen3.8-flash": 1_000_000,
};

/** Mirrors the sidecar's official, model-ID-specific fallback catalog. */
export function resolveBuiltinContextWindow(provider?: string, model?: string): number | undefined {
  if (!provider || !model) return undefined;
  return BUILTIN_CONTEXT_WINDOWS[`${provider.trim().toLowerCase()}:${model.trim().toLowerCase()}`];
}
