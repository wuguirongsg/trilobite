import { invoke } from "@tauri-apps/api/core";

export interface VoiceResultRef {
  result_id: string;
  revision: number;
  kind: "markdown";
  thread_id: string;
  turn_id: string;
  title: string;
  summary: string;
  created_at: number;
  status: "saved" | "deleted";
}
export interface VoiceResult extends VoiceResultRef { markdown: string }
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
export const openVoiceResult = (selection: ResultSelection) => invoke<boolean>("open_voice_result_window", { selection });
export const resultRequest = <T,>(operation: "read" | "thread" | "delete", payload: unknown) =>
  invoke<T>("voice_result_request", { operation, payload });

export function mergeResultRefs(previous: readonly VoiceResultRef[], result: VoiceResultRef): VoiceResultRef[] {
  return [...previous.filter((item) => item.result_id !== result.result_id), result];
}
