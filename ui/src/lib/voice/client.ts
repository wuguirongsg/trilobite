import { invoke } from "@tauri-apps/api/core";
import { sidecarUrl } from "../sidecar";

export interface LocalVoiceConfig {
  engine_python: string;
  models_root: string;
  num_threads: number;
  request_timeout_seconds: number;
}

export interface VoiceConfig {
  enabled: boolean;
  narration_enabled: boolean;
  credential_revision: number;
  asr_provider: "doubao" | "local";
  tts_provider: "doubao" | "local";
  doubao: { asr_resource_id: string; tts_resource_id: string; speaker: string };
  local: LocalVoiceConfig;
}

export interface LocalModelInfo {
  key: string;
  display_name: string;
  ready: boolean;
  total_bytes: number;
  missing: string[];
}

export interface LocalVoiceModels {
  models_root: string;
  engine_python: string;
  engine_ready: boolean;
  models: Record<string, LocalModelInfo>;
  download: {
    running: boolean;
    phase: string;
    model: string;
    file: string;
    downloaded: number;
    total: number;
    error: string;
  };
  engine_install: {
    running: boolean;
    phase: string;
    message: string;
    error: string;
  };
}
/** 豆包音色候选（REQ-313）。group 决定下拉分组：已实测 / 中文 / 外语。 */
export interface VoiceSpeaker {
  voice_type: string;
  name: string;
  /** 中文语种标签，旧 sidecar 只有这个；新版同时给 languages 码。 */
  language: string;
  /** 语种码（zh / en_us / ja …）：界面按 locale 翻译，试听按它挑台词。 */
  languages?: string[];
  group: "verified" | "zh" | "foreign";
  verified: boolean;
}
export interface VoiceSpeakerCatalog {
  speakers: VoiceSpeaker[];
  default: string;
}
export interface VoiceContext {
  token: string;
  window_id: "main" | "companion-control";
  config: VoiceConfig;
  allowed: boolean;
  key_saved: boolean;
  sidecar_port: number | null;
  /** Host window state; unlike document.hidden this remains true when another app covers it. */
  window_visible?: boolean;
}
export interface VoiceStatus {
  config: VoiceConfig;
  enabled: boolean;
  narration_enabled: boolean;
  allowed: boolean;
  key_loaded: boolean;
  asr: "unverified" | "verified" | "failed";
  tts: "unverified" | "verified" | "failed";
  busy: boolean;
}
export const getVoiceContext = () => invoke<VoiceContext>("get_voice_context");
export const setVoiceConfig = (config: VoiceConfig) => invoke<void>("set_voice_config", { config });
export const claimVoice = () => invoke<void>("claim_voice");
export const applyVoiceConfig = () => invoke<number>("apply_voice_config");
export interface VoiceConnection extends VoiceContext { port: number; session_id?: string }
export async function voiceConnection(): Promise<VoiceConnection> {
  const context = await getVoiceContext();
  if (!context.sidecar_port) throw new Error("语音服务未启动，请稍后重试");
  return { ...context, port: context.sidecar_port };
}
export class VoiceServiceError extends Error {
  constructor(message: string, readonly speechText?: string) { super(message); }
}
export async function voiceFetch(connection: VoiceConnection, path: string, body?: unknown, signal?: AbortSignal) {
  const response = await fetch(sidecarUrl(connection.port, `/voice${path}`), {
    method: body === undefined ? "GET" : "POST",
    headers: { Authorization: `Bearer ${connection.token}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body), signal,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    const detail = error?.detail;
    // 请求校验失败时 FastAPI 的 detail 是数组，取 detail.message 会得到 undefined，
    // 于是所有 4xx 都被说成「服务未就绪」，真实原因被完全掩盖。
    const message = typeof detail === "string"
      ? detail
      : typeof detail?.message === "string"
        ? detail.message
        : Array.isArray(detail) && detail.length > 0
          ? `请求被拒绝（HTTP ${response.status}）：${
              detail.map((item: { msg?: string }) => item?.msg).filter(Boolean).join("；") || "参数不合要求"}`
          : `语音服务未就绪，请检查设置与网络（HTTP ${response.status}）`;
    throw new VoiceServiceError(message, detail?.speech_text);
  }
  return response;
}
export async function voiceStatus(): Promise<VoiceStatus> {
  return (await voiceFetch(await voiceConnection(), "/status")).json();
}
export async function voiceModels(): Promise<LocalVoiceModels> {
  return (await voiceFetch(await voiceConnection(), "/models")).json();
}
/** 音色候选清单。拉不到时由调用方降级为纯文本框，所以这里不吞异常。 */
export async function voiceSpeakers(): Promise<VoiceSpeakerCatalog> {
  return (await voiceFetch(await voiceConnection(), "/speakers")).json();
}
export async function voiceDownloadModels(): Promise<void> {
  await voiceFetch(await voiceConnection(), "/models/download", {});
}
export async function voiceInstallEngine(): Promise<void> {
  await voiceFetch(await voiceConnection(), "/models/engine", {});
}
/** 回传一次语音授权决定（REQ-204）。已超时或已取消的请求由后端返回 409。 */
export async function voiceDecideAuth(
  connection: VoiceConnection, requestId: string, authId: string, approved: boolean,
): Promise<void> {
  await voiceFetch(connection, "/auth/decision", {
    ...requestIdentity(connection, requestId), auth_id: authId, approved,
  });
}
export function requestIdentity(connection: VoiceConnection, requestId: string) {
  return { request_id: requestId, window_id: connection.window_id };
}
export function voiceConfigPending(config: VoiceConfig, runtime: VoiceStatus): boolean {
  return config.credential_revision !== runtime.config.credential_revision
    || config.asr_provider !== runtime.config.asr_provider || config.tts_provider !== runtime.config.tts_provider
    || config.doubao.asr_resource_id !== runtime.config.doubao.asr_resource_id
    || config.doubao.tts_resource_id !== runtime.config.doubao.tts_resource_id || config.doubao.speaker !== runtime.config.doubao.speaker;
}

export function mergeTranscript(draft: string, transcript: string, replace: boolean): string {
  if (replace || !draft.trim()) return transcript;
  return `${draft.replace(/\s+$/, "")}\n${transcript}`;
}
