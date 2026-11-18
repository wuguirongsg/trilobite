import { invoke } from "@tauri-apps/api/core";

export interface VoiceResultRef {
  result_id: string;
  revision: number;
  kind: "markdown" | "presentation" | "url";
  renderer?: "excalidraw";
  thread_id: string;
  turn_id: string;
  title: string;
  summary: string;
  created_at: number;
  status: "saved" | "deleted";
}
export interface VoiceResult extends VoiceResultRef { markdown: string; payload?: { package_id?: string; url?: string } }
export interface ResultSelection {
  result_id: string;
  revision: number;
  automatic?: boolean;
  request_id?: string;
  session_id?: string;
  turn_revision?: number;
  window_id?: string;
}
export const resultKey = (result: Pick<VoiceResultRef, "result_id" | "revision">) => `${result.result_id}:${result.revision}`;
export function externalResultUrl(result: VoiceResult): string | null {
  const value = result.payload?.url || result.markdown;
  try {
    const url = new URL(value);
    return value.length <= 4000 && ["http:", "https:"].includes(url.protocol) && !url.username && !url.password ? url.href : null;
  } catch { return null; }
}
export const openVoiceResult = (selection: ResultSelection) => invoke<boolean>("open_voice_result_window", { selection });
export const resultRequest = <T,>(operation: "read" | "thread" | "delete" | "open_link" | "presentation_lease" | "presentation_poll" | "presentation_report" | "presentation_close", payload: unknown) =>
  invoke<T>("voice_result_request", { operation, payload });

export function mergeResultRefs(previous: readonly VoiceResultRef[], result: VoiceResultRef): VoiceResultRef[] {
  return [...previous.filter((item) => item.result_id !== result.result_id), result];
}
