// Python sidecar（智能层）HTTP/SSE 客户端收口。
//
// sidecar 通过端口握手暴露 HTTP/SSE 接口（/chat、/ingest、/auth/.../decision）。
// 此前各组件各自 getSidecarPort + 裸 fetch(http://localhost:port/...) + 手写
// SSE 解析循环，样板重复。本模块统一端口解析、URL 拼装与 SSE 解析；
// 调用方仍保留各自的事件分发与错误文案（连接失败 vs 流中断需区分提示）。

import { api } from "./tauri";
import type { ReasoningEffort } from "./tauri";

export interface LlmCapabilities {
  provider: string;
  model: string;
  supported: boolean;
  efforts: ReasoningEffort[];
  default_effort: ReasoningEffort;
  can_disable: boolean;
  mandatory: boolean;
  stream_visibility: "full" | "summary" | "none" | "unknown";
  budget_min?: number | null;
  budget_max?: number | null;
  /** 上下文窗口（tokens）与来源：界面用它给历史消息补分母，避免旧对话永远显示「未知」。 */
  context_window_tokens?: number | null;
  context_window_source?: "manual" | "local" | "probe" | "catalog" | "builtin" | "default" | null;
}

export interface InferenceConfigEvent {
  provider: string;
  model: string;
  requested_effort: ReasoningEffort;
  effective_effort: ReasoningEffort;
  max_output_tokens?: number | null;
  temperature?: number | null;
  stream_visibility: LlmCapabilities["stream_visibility"];
  warnings: string[];
}

/** sidecar 未就绪：reason 区分"取不到端口"与"端口为空（未启动）"，由调用方映射各自文案。 */
export class SidecarNotReadyError extends Error {
  constructor(public readonly reason: "no_port" | "not_started") {
    super(reason);
    this.name = "SidecarNotReadyError";
  }
}

/** 解析 sidecar 端口；取不到或为空时抛 {@link SidecarNotReadyError}。 */
export async function resolveSidecarPort(): Promise<number> {
  let port: number | null;
  try {
    port = await api.getSidecarPort();
  } catch {
    throw new SidecarNotReadyError("no_port");
  }
  if (!port) throw new SidecarNotReadyError("not_started");
  return port;
}

export function sidecarUrl(port: number, path: string): string {
  return `http://localhost:${port}${path}`;
}

/** 向 sidecar POST JSON。fetch 自身失败（连接错误）以 reject 抛出，由调用方区分提示。 */
export function postSidecar(
  port: number,
  path: string,
  body: unknown,
  options: { signal?: AbortSignal } = {},
): Promise<Response> {
  return fetch(sidecarUrl(port, path), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal: options.signal,
  });
}

/** 向 sidecar 发起 JSON 请求并解析响应。非 2xx 会抛出带 detail 的错误。 */
export async function requestSidecarJson<T>(
  port: number,
  path: string,
  options: { method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE"; body?: unknown } = {},
): Promise<T> {
  const response = await fetch(sidecarUrl(port, path), {
    method: options.method ?? "GET",
    headers: options.body === undefined ? undefined : { "Content-Type": "application/json" },
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const payload = await response.json();
      if (typeof payload?.detail === "string") detail = payload.detail;
      else if (Array.isArray(payload?.detail)) detail = JSON.stringify(payload.detail);
    } catch {
      // Keep the HTTP status fallback.
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export function getLlmCapabilities(
  port: number,
  provider?: string,
  model?: string,
  options?: { contextWindowTokens?: number | null; baseUrl?: string | null },
): Promise<LlmCapabilities> {
  const params = new URLSearchParams();
  if (provider) params.set("provider", provider);
  if (model) params.set("model", model);
  // 手动设置的窗口与「这个模型自己的地址」必须一起带上：少了它们，sidecar 只能
  // 回落到默认 128K，界面就把用户填的值盖掉了。
  if (options?.contextWindowTokens) {
    params.set("context_window_tokens", String(options.contextWindowTokens));
  }
  if (options?.baseUrl) params.set("base_url", options.baseUrl);
  const query = params.size ? `?${params.toString()}` : "";
  return requestSidecarJson<LlmCapabilities>(port, `/llm/capabilities${query}`);
}

/** 一条已解析的 SSE 事件（`data: ` 后的 JSON），调用方按 type 自行分发。 */
export type SseEvent = Record<string, unknown> & { type: string };

/**
 * 把响应体按 SSE（`data: {json}\n`）逐条解析为事件。
 * 与原各组件手写循环行为一致：流式 decode、按 \n 切分、保留未完整行、仅取 `data: ` 行。
 */
export async function* parseSse(response: Response): AsyncGenerator<SseEvent> {
  const reader = response.body!.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const lines = buf.split("\n");
    buf = lines.pop() ?? "";
    for (const line of lines) {
      if (!line.startsWith("data: ")) continue;
      yield JSON.parse(line.slice(6)) as SseEvent;
    }
  }
}

/** 工具授权决策回传；失败静默（agent 端超时即视为拒绝）。 */
export async function postAuthDecision(
  port: number,
  requestId: string,
  approved: boolean,
  choice?: "once" | "session" | "always" | "deny",
): Promise<void> {
  await postSidecar(port, `/auth/${requestId}/decision`, { approved, choice });
}
