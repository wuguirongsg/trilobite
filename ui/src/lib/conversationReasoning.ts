import type {
  ActiveLlm,
  ConversationLlmOverride,
  ReasoningEffort,
} from "./tauri";
import type { LlmCapabilities } from "./sidecar";

/**
 * 会话级推理档位的唯一解析口径。
 *
 * 优先读当前会话 llmOverride；明确解除绑定（inherit global）时回落全局 active。
 * 展示、手动发送、待发补发和应用动作提交必须共用这一个口径，否则会出现
 * 「界面显示的是一个档位、真正发出去的是另一个档位」的错配。
 */
export function resolveConversationReasoningEffort(
  override: ConversationLlmOverride | null,
  active: Pick<ActiveLlm, "reasoning_effort"> | null,
  capabilities: Pick<LlmCapabilities, "supported" | "efforts"> | null,
): ReasoningEffort {
  const fallback = override?.reasoningEffort ?? active?.reasoning_effort ?? "provider_default";
  if (!capabilities?.supported) return fallback;
  const efforts = capabilities.efforts ?? [];
  if (efforts.includes(fallback)) return fallback;
  return efforts.includes("provider_default") ? "provider_default" : efforts[0] ?? "provider_default";
}

/** 切换模型时尽量保留会话已选档位；新模型不支持时回到 provider_default。 */
export function preserveReasoningEffort(
  previous: ReasoningEffort | undefined,
  capabilities: Pick<LlmCapabilities, "supported" | "efforts"> | null,
  profileDefault?: ReasoningEffort,
): ReasoningEffort | undefined {
  const candidate = previous ?? profileDefault;
  if (!capabilities?.supported) return candidate;
  const efforts = capabilities.efforts ?? [];
  if (candidate && efforts.includes(candidate)) return candidate;
  return efforts.includes("provider_default") ? "provider_default" : efforts[0];
}

/**
 * 把会话模型覆盖解析成真正随请求发送的推理参数。
 *
 * 档位归会话；输出 token / 温度 / 上下文窗口归模型 profile。会话绑定存在时
 * 用会话的 profile 参数，否则回落全局 active，避免界面显示和请求不一致。
 */
export function conversationInference(
  override: ConversationLlmOverride | null,
  active: Pick<
    ActiveLlm,
    | "reasoning_effort"
    | "max_output_tokens"
    | "temperature"
    | "context_window_tokens"
  > | null,
  capabilities: Pick<LlmCapabilities, "supported" | "efforts"> | null,
) {
  return {
    reasoning_effort: resolveConversationReasoningEffort(override, active, capabilities),
    max_output_tokens: override?.maxOutputTokens ?? active?.max_output_tokens ?? null,
    temperature: override?.temperature ?? active?.temperature ?? null,
    context_window_tokens:
      override?.contextWindowTokens ?? active?.context_window_tokens ?? null,
  };
}
