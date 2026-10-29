import { invoke } from "@tauri-apps/api/core";
import { sidecarUrl } from "../sidecar";

export interface VoiceConfig {
  enabled: boolean;
  narration_enabled: boolean;
  credential_revision: number;
  asr_provider: "doubao";
  tts_provider: "doubao";
  doubao: { asr_resource_id: string; tts_resource_id: string; speaker: string };
}
export interface VoiceContext {
  token: string;
  window_id: "main" | "companion-control";
  config: VoiceConfig;
  allowed: boolean;
  key_saved: boolean;
  sidecar_port: number | null;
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
    throw new VoiceServiceError(error?.detail?.message ?? "语音服务未就绪，请检查设置与网络", error?.detail?.speech_text);
  }
  return response;
}
export async function voiceStatus(): Promise<VoiceStatus> {
  return (await voiceFetch(await voiceConnection(), "/status")).json();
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
